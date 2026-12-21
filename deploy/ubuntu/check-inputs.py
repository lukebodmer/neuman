#!/usr/bin/env python3
"""Fail before packaging if a source path the Ubuntu builds copy is missing.

The Ubuntu packages stage files directly from the checkout, and CI's
`ubuntu-package` job is the only place that runs them; a green Nix check can
still leave a package path stale (N233). Both builds call this first, and the
server suite runs it too. It checks the tree-derived invariants (each manifest's
executable, each extension's signed bundle and programs) and literal `$ROOT/...`
paths named by the two build scripts.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import tomllib

_SCRIPTS = ("deploy/ubuntu/build.sh", "deploy/ubuntu/build-client.sh")
_ROOT_PATH = re.compile(r'"\$ROOT"/([^"\'\s]+)|\$ROOT/([^"\'\s]+)')


def _manifest(path: Path) -> dict:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise SystemExit(f"{path}: {error}") from error


def _problems(root: Path) -> list[str]:
    problems: list[str] = []

    tools = root / "tools"
    manifests = sorted(tools.glob("*/manifest.toml"))
    if not manifests:
        problems.append("tools: no manifests found")
    for manifest in manifests:
        tool = _manifest(manifest).get("tool", {})
        if tool.get("kind") == "server-native":
            continue
        exec_name = tool.get("exec")
        if not isinstance(exec_name, str) or not exec_name:
            # Daemon tools (`job_output`, `job_kill`) have no executable.
            continue
        name = tool.get("name") or manifest.parent.name
        if not (tools / "bin" / f"{name}.py").is_file():
            problems.append(
                f"{manifest}: names {exec_name!r}, but tools/bin/{name}.py is missing"
            )

    if not (tools / "lib").is_dir():
        problems.append("tools/lib: missing")

    extensions = root / "extensions"
    if not extensions.is_dir():
        problems.append("extensions: missing")
        return problems
    for extension in sorted(extensions.iterdir()):
        if not (extension / "extension.toml").is_file():
            continue
        if not (extension / "extension.sig").is_file():
            problems.append(f"{extension}: extension.sig is missing")
        for manifest in sorted(extension.glob("tools/*/manifest.toml")):
            tool = _manifest(manifest).get("tool", {})
            exec_name = tool.get("exec")
            if (
                isinstance(exec_name, str)
                and exec_name
                and not (extension / "bin" / exec_name).is_file()
            ):
                problems.append(f"{manifest}: bin/{exec_name} is missing")
        for manifest in sorted(extension.glob("toolkits/*.toml")):
            toolkit = _manifest(manifest).get("toolkit", {})
            host = (toolkit.get("host") or {}).get("exec")
            if (
                isinstance(host, str)
                and host
                and not (extension / "bin" / host).is_file()
            ):
                problems.append(f"{manifest}: host bin/{host} is missing")

    for rel in (
        "contracts/pyproject.toml",
        "neuman-server/pyproject.toml",
        "neuman-admin/pyproject.toml",
        "neuman-client/pyproject.toml",
        "neuman-client/web/src/index.html",
        "nix/module/gpu-sample.py",
        "deploy/release/manifest.py",
    ):
        if not (root / rel).exists():
            problems.append(f"{rel}: missing")

    for rel in _SCRIPTS:
        script = root / rel
        if not script.is_file():
            problems.append(f"{rel}: missing")
            continue
        text = script.read_text(encoding="utf-8")
        for match in _ROOT_PATH.finditer(text):
            target = (match.group(1) or match.group(2)).rstrip("/;,)")
            if "$" in target:
                continue
            if any(char in target for char in "*?["):
                if not list(root.glob(target)):
                    problems.append(f"{rel}: $ROOT/{target} matches nothing")
            elif not (root / target).exists():
                problems.append(f"{rel}: $ROOT/{target} is missing")

    return problems


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    root = Path(args[0] if args else Path(__file__).resolve().parents[2]).resolve()
    problems = _problems(root)
    if problems:
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1
    print(f"packaging inputs present under {root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
