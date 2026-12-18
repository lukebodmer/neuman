"""Write `constraints.txt` from the Python environment the tests run in.

The deb ships wheels from PyPI; the suite runs against the flake's `serverEnv`.
Generating the pins from that environment, rather than resolving afresh, is
what makes those the same set: an Ubuntu appliance then runs the dependency
versions CI proved, and the deb is not a second resolution that happens to
share a major number (D107).

Run inside the dev shell::

    nix develop -c python3 deploy/ubuntu/constraints.py > deploy/ubuntu/constraints.txt

`psycopg[binary]` is the extra the wheel install takes. Nix builds the C module
against libpq and has no `psycopg-binary` distribution, so it is pinned to the
`psycopg` version by hand.
"""

from __future__ import annotations

import re
from importlib import metadata
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[2]

# The packages whose runtime dependencies these are. Reading them from the
# pyprojects rather than restating the list here is what keeps this file in
# step with the wheels: cryptography joined the server and client in 0.5.2 and
# a hand-kept list missed it, so the Ubuntu package could not resolve.
PROJECTS = (
    ROOT / "contracts" / "pyproject.toml",
    ROOT / "neuman-server" / "pyproject.toml",
    ROOT / "neuman-admin" / "pyproject.toml",
    ROOT / "neuman-client" / "pyproject.toml",
)

_REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")

# Distributions PyPI supplies as a separate wheel for the same dependency.
ALIASED = {"psycopg": ("psycopg-binary",)}


def _key(name: str) -> str:
    return name.lower().replace("_", "-")


def _extras(requirement: str) -> frozenset[str]:
    head = requirement.split(";", 1)[0]
    match = re.search(r"\[([^\]]+)\]", head)
    if match is None:
        return frozenset()
    return frozenset(part.strip() for part in match.group(1).split(",") if part.strip())


def _requirements(dist: metadata.Distribution, extras: frozenset[str]) -> list[str]:
    names: list[str] = []
    for requirement in dist.requires or []:
        # An extra is an install path unless the project asked for it. Its
        # marker names test or format tooling that happens to be in the dev
        # shell, so following it blindly would pin pytest into the deb; a
        # requested extra such as psycopg's `pool` still brings its package.
        marker = requirement.split(";", 1)[1] if ";" in requirement else ""
        if "extra" in marker:
            wanted = re.search(r"extra\s*==\s*['\"]([^'\"]+)['\"]", marker)
            if wanted is None or wanted.group(1) not in extras:
                continue
        # `attrs>=22.2.0`, `anyio (<5,>=3.0)`, `psycopg[binary]`: the name is
        # the leading identifier and everything after it is a constraint or an
        # extra. A requirement whose marker excludes this environment names
        # nothing installed, so the walk drops it.
        match = _REQUIREMENT.match(requirement)
        if match:
            names.append(match.group(0))
    return names


def _direct() -> dict[str, frozenset[str]]:
    """Every declared runtime dependency of the packages the debs ship."""

    local: set[str] = set()
    wanted: dict[str, frozenset[str]] = {}
    for path in PROJECTS:
        project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
        local.add(_key(project["name"]))
        for requirement in project.get("dependencies", []):
            match = _REQUIREMENT.match(requirement)
            if match:
                key = _key(match.group(0))
                wanted[key] = wanted.get(key, frozenset()) | _extras(requirement)
    # The repository's own packages travel as wheels built above, not from
    # PyPI; pinning them in the constraints file would ask for a distribution
    # that does not exist there.
    return {name: extras for name, extras in wanted.items() if name not in local}


def main() -> int:
    versions: dict[str, str] = {}
    pending = _direct()
    while pending:
        key, extras = pending.popitem()
        if key in versions:
            continue
        try:
            dist = metadata.distribution(key)
        except metadata.PackageNotFoundError:
            continue
        versions[key] = dist.version
        for name in _requirements(dist, extras):
            pending.setdefault(_key(name), frozenset())

    for name, aliases in ALIASED.items():
        for alias in aliases:
            versions[_key(alias)] = versions[_key(name)]

    for name in sorted(versions):
        print(f"{name}=={versions[name]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
