#!/usr/bin/env python3
"""Build a runnable client payload from a Python interpreter and this tree.

Two layouts, one shape:

* `venv` — a private virtual environment for a checkout, used by the Mac
  checklist before the signed package exists. The interpreter is `out/venv/bin/python3`.
* `target` — the relocatable layout a `.pkg` installs. The caller has already
  put a bundled interpreter under `out/python`; the payload names it relatively
  so the tree can be staged in a package root and still work after it moves to
  `/Applications` (D75).

Both layouts put the modules in `out/lib`, the tool executables in `out/tools`,
the manifests in `out/registry` and the static UI in `out/web`. The wrappers are
POSIX shell that resolves its own root, so a stage directory and the installed
path are the same bytes.

It deliberately does not use Nix. The macOS artifact must not require Nix,
Python or a terminal on the customer's machine.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

# One interpreter, one list. `python` and `blender` are installed under names
# that cannot shadow the real programs on a PATH a tool's child inherits
# (`tools/default.nix` has the same two renames).
_RENAMED = {
    "python": "neuman-python",
    "blender": "neuman-blender-tool",
}

_PACKAGE_HOST = "blender_host"
_PACKAGE_HOST_EXEC = "neuman-blender-host"

_RUNPY = (
    "import runpy,sys; "
    "lib,script,*rest=sys.argv[1:]; "
    "sys.path.insert(0,lib); "
    "sys.argv=[script,*rest]; "
    "runpy.run_path(script,run_name='__main__')"
)


def _version(python: Path) -> tuple[int, int]:
    output = subprocess.check_output(
        [str(python), "-c", "import sys; print(sys.version_info[0], sys.version_info[1])"],
        text=True,
    )
    major, minor = output.split()
    return int(major), int(minor)


def _manifest_exec(manifest: Path) -> str | None:
    data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    tool = data.get("tool", {})
    if tool.get("kind") == "server-native":
        return None
    value = tool.get("exec")
    return value if isinstance(value, str) and value else None


def _pinned(repo: Path, name: str) -> str:
    """The version the rest of the release is tested against.

    The Ubuntu package and this one install the same client, so they take the
    pin from the same file rather than resolving twice. A macOS-only dependency
    would need its own pin; the client's PyPI dependencies are already there
    (D109).
    """

    constraints = repo / "deploy" / "ubuntu" / "constraints.txt"
    try:
        for line in constraints.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(f"{name}=="):
                return line
    except OSError:
        pass
    raise SystemExit(
        f"{constraints} does not pin {name}; the payload must not resolve its own version"
    )


def _wrapper(lines: list[str]) -> list[str]:
    """A POSIX wrapper that finds its own root before running anything.

    The root is computed, not embedded: a `.pkg` is staged under a package root
    and installed elsewhere, and an absolute build path in a shebang would name
    a directory that no longer exists (D75).
    """

    return [
        "#!/bin/sh",
        "set -e",
        'here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)',
        'root=$(CDPATH= cd -- "$here/.." && pwd)',
        *lines,
        "",
    ]


def _write_executable(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    path.chmod(0o755)


def _tool_wrapper(path: Path, python_rel: str, script: str) -> None:
    _write_executable(
        path,
        _wrapper(
            [
                f'exec "$root/{python_rel}" -c {shlex.quote(_RUNPY)} '
                f'"$root/lib" "$root/lib/{script}" "$@"'
            ]
        ),
    )


def _client_wrapper(path: Path, python_rel: str, module: str) -> None:
    _write_executable(
        path,
        _wrapper(
            [
                'export NEUMAN_CLIENT_MANIFESTS="$root/registry"',
                'export NEUMAN_CLIENT_BIN="$root/tools"',
                'export NEUMAN_CLIENT_WEB="$root/web"',
                'export NEUMAN_CLIENT_EXTENSION_CATALOG_DIR="$root/extensions"',
                # The package's build id, when it installed one. The pkg build
                # writes it; a checkout has none, and `doctor` says so rather
                # than inventing one (D111).
                'if [ -r "$root/build-id" ]; then',
                '  NEUMAN_CLIENT_BUILD_ID_FILE="$root/build-id"',
                "  export NEUMAN_CLIENT_BUILD_ID_FILE",
                '  if [ -z "${NEUMAN_CLIENT_BUILD_ID:-}" ]; then',
                '    NEUMAN_CLIENT_BUILD_ID=$(cat "$root/build-id")',
                "    export NEUMAN_CLIENT_BUILD_ID",
                "  fi",
                "fi",
                'PYTHONPATH="$root/lib${PYTHONPATH:+:$PYTHONPATH}"',
                "export PYTHONPATH",
                f'exec "$root/{python_rel}" -m {module} "$@"',
            ],
        ),
    )


def _install_python(out: Path, python: Path, layout: str) -> Path:
    """The interpreter the wrappers name, relative to `out`."""

    if layout == "venv":
        venv = out / "venv"
        subprocess.run([str(python), "-m", "venv", str(venv)], check=True)
        return venv / "bin" / "python3"

    # Lexical, not resolved: a bundled interpreter's `bin/python3` is usually a
    # symlink to a real file inside the same tree, and resolving it out of the
    # payload would refuse the layout that exists to be relocatable. The
    # *directory* is resolved, because macOS's `/var` is a symlink to
    # `/private/var` and a staging path under `$TMPDIR` arrives spelled both
    # ways; resolving only the parent keeps the final symlink intact.
    root = out.resolve()
    candidate = python if python.is_absolute() else root / python
    candidate = candidate.parent.resolve() / candidate.name
    try:
        relative = candidate.relative_to(root)
    except ValueError as error:
        raise SystemExit(
            f"{candidate} is not under {root}; a bundled interpreter has to live in "
            "the payload so the wrapper can name it relatively"
        ) from error
    if not candidate.is_file():
        raise SystemExit(f"{candidate} is not a file")
    return out / relative


def _install_packages(repo: Path, out: Path, pip_python: Path) -> None:
    """The client's dependencies, into `out/lib`.

    The client itself is copied rather than installed, because it is the tree
    under test and a wheel would be a second copy that could disagree.
    """

    lib = out / "lib"
    lib.mkdir(parents=True, exist_ok=True)
    source = repo / "neuman-client" / "src" / "neuman_client"
    shutil.copytree(
        source,
        lib / "neuman_client",
        dirs_exist_ok=True,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )

    pins = [_pinned(repo, name) for name in ("websockets", "cryptography", "cffi", "pycparser")]
    subprocess.run(
        [
            str(pip_python),
            "-m",
            "pip",
            "install",
            "--quiet",
            "--disable-pip-version-check",
            "--no-compile",
            "--target",
            str(lib),
            *pins,
        ],
        check=True,
    )


def _install_extensions(repo: Path, catalog: Path) -> None:
    """The signed bundles shipped with this release (D153)."""

    catalog.mkdir(parents=True, exist_ok=True)
    for child in sorted((repo / "extensions").iterdir()):
        if child.is_dir():
            shutil.copytree(child, catalog / child.name, dirs_exist_ok=True)


def _install_registry(repo: Path, registry: Path) -> None:
    registry.mkdir(parents=True, exist_ok=True)
    for manifest in sorted((repo / "tools").glob("*/manifest.toml")):
        name = manifest.parent.name
        target = registry / name
        target.mkdir()
        shutil.copy2(manifest, target / "manifest.toml")

    toolkits = registry / "toolkits"
    toolkits.mkdir()
    for toolkit in sorted((repo / "tools" / "toolkits").glob("*.toml")):
        shutil.copy2(toolkit, toolkits / toolkit.name)


def _install_tools(repo: Path, out: Path, python_rel: str, git: str) -> None:
    lib = out / "lib"
    tools = out / "tools"
    tools.mkdir(parents=True, exist_ok=True)

    for source in sorted((repo / "tools" / "lib").glob("*.py")):
        shutil.copy2(source, lib / source.name)

    manifests = {
        manifest.parent.name: manifest for manifest in (repo / "tools").glob("*/manifest.toml")
    }
    for name, manifest in sorted(manifests.items()):
        exec_name = _manifest_exec(manifest)
        if exec_name is None:
            continue
        source = repo / "tools" / "bin" / f"{name}.py"
        if not source.is_file():
            raise SystemExit(f"manifest {name!r} names {exec_name!r}, but {source} is missing")
        installed = lib / f"{name}.py"
        if name == "git":
            installed.write_text(
                source.read_text(encoding="utf-8").replace("@git@", git),
                encoding="utf-8",
            )
        else:
            shutil.copy2(source, installed)
        _tool_wrapper(tools / _RENAMED.get(name, exec_name), python_rel, installed.name)

    # The package host is named by the package file, never by a manifest, so it
    # has no `exec` in the loop above (D101).
    host = repo / "tools" / "bin" / f"{_PACKAGE_HOST}.py"
    if host.is_file():
        shutil.copy2(host, lib / host.name)
        _tool_wrapper(tools / _PACKAGE_HOST_EXEC, python_rel, host.name)

    web = out / "web"
    shutil.copytree(repo / "neuman-client" / "web" / "src", web)

    _client_wrapper(out / "bin" / "neuman-client", python_rel, "neuman_client")
    _client_wrapper(out / "bin" / "neuman-browser", python_rel, "neuman_client.browser.cli")


def build(
    repo: Path,
    out: Path,
    python: Path,
    *,
    layout: str,
    force: bool,
    git: str,
    pip_python: Path,
) -> None:
    if layout == "venv":
        if out.exists():
            if not force:
                raise SystemExit(f"{out} exists; pass --force to replace it")
            shutil.rmtree(out)
        out.mkdir(parents=True)
    else:
        # The bundled interpreter is already here and is the reason the target
        # layout exists; replacing the whole tree would delete it. Clear only
        # what this script generates, so a rebuild over an existing payload is
        # safe.
        out.mkdir(parents=True, exist_ok=True)
        for name in ("bin", "extensions", "lib", "registry", "tools", "web"):
            generated = out / name
            if generated.exists():
                shutil.rmtree(generated)

    python_path = _install_python(out, python, layout)
    python_rel = python_path.relative_to(out).as_posix()
    # A venv's pip is the venv's own; a target tree has the caller's pip so the
    # build can run on a machine whose bundled interpreter has none.
    _install_packages(repo, out, python_path if layout == "venv" else pip_python)
    _install_registry(repo, out / "registry")
    _install_extensions(repo, out / "extensions")
    _install_tools(repo, out, python_rel, git)

    print(f"payload: {out}")
    print(f"try:     {out / 'bin' / 'neuman-client'} doctor")


def main(argv: list[str] | None = None) -> int:
    repo = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=repo)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument(
        "--layout",
        choices=("venv", "target"),
        default="venv",
        help="venv for a checkout; target for a bundled interpreter already under --out",
    )
    parser.add_argument(
        "--pip-python",
        type=Path,
        default=None,
        help="the interpreter whose pip installs the client's dependencies (default: --python)",
    )
    parser.add_argument("--git", default=None, help="the real git the git tool execs")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)

    major, minor = _version(args.python)
    if (major, minor) < (3, 12):
        parser.error(f"{args.python} is Python {major}.{minor}; 3.12 or later is required")

    git = args.git or shutil.which("git")
    if git is None:
        raise SystemExit(
            "git is required for the git tool; install the Xcode command line tools"
        )
    # Not resolved: a venv's `bin/python3` is a symlink to its base interpreter,
    # and resolving it would lose the `pyvenv.cfg` that makes `-m pip` find the
    # venv's own site-packages.
    pip_python = args.pip_python or args.python

    build(
        args.repo.resolve(),
        args.out.resolve(),
        args.python,
        layout=args.layout,
        force=args.force,
        git=os.fspath(Path(git).resolve()),
        pip_python=pip_python,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
