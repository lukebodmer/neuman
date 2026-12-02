"""Every package carries the one release version.

A release is one number for the whole appliance (D135). This checks that the
root `VERSION`, the Python packages, the Nix derivations and the modules a user
reads all say the same thing — because the failure this prevents is a release
whose deb says 0.2.0, whose `/versions` says 0.1.1, and whose macOS package is
named after a third value. The website and the client's floor both compare
those numbers, so a disagreement is a user-visible bug, not a cosmetic one.

It is a check rather than a generator: the release commit edits the files, and
this refuses a tree that half-edited them. No dependencies beyond the standard
library, so it runs in CI before anything is built.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VERSION_FILE = ROOT / "VERSION"

_VERSION = re.compile(r'^[ \t]*version[ \t]*=[ \t]*"([^"]+)"', re.MULTILINE)
_DUNDER = re.compile(r'^__version__[ \t]*=[ \t]*"([^"]+)"', re.MULTILINE)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def expected() -> str:
    """The release version, and the only place it is written by hand."""

    value = _read(VERSION_FILE).strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        raise SystemExit(
            f"VERSION is {value!r}; a release is MAJOR.MINOR.PATCH "
            "(a prerelease is a draft release, not a suffix, D135)"
        )
    return value


def checks() -> list[tuple[Path, str]]:
    """Every value that must equal `VERSION`, with what it describes."""

    return [
        (ROOT / "contracts/pyproject.toml", "the contracts package"),
        (ROOT / "neuman-server/pyproject.toml", "the server package"),
        (ROOT / "neuman-admin/pyproject.toml", "the admin package"),
        (ROOT / "neuman-client/pyproject.toml", "the client package"),
        (ROOT / "neuman-server/src/neuman_server/__init__.py", "the server release"),
        (ROOT / "neuman-admin/src/neuman_admin/__init__.py", "the admin release"),
        (ROOT / "neuman-client/src/neuman_client/__init__.py", "the client release"),
        (ROOT / "neuman-client/default.nix", "the Nix client derivation"),
        (ROOT / "neuman-client/web/default.nix", "the Nix web derivation"),
        (ROOT / "tools/default.nix", "the Nix tools derivation"),
        (ROOT / "flake.nix", "the flake's server/contracts/admin derivations"),
    ]


def main() -> int:
    version = expected()
    problems: list[str] = []

    for path, what in checks():
        text = _read(path)
        # `flake.nix` holds three product derivations and no other version; the
        # other files hold exactly one. Checking every occurrence catches a
        # half-finished bump in the flake without hard-coding line numbers.
        found = (
            _DUNDER.findall(text) if path.suffix == ".py" else _VERSION.findall(text)
        )
        if not found:
            problems.append(f"{path.relative_to(ROOT)}: no version found for {what}")
            continue
        for value in found:
            if value != version:
                problems.append(
                    f"{path.relative_to(ROOT)}: {what} is {value}, VERSION is {version}"
                )

    for path in (ROOT / "deploy/ubuntu").glob("nfpm*.yaml"):
        if "@VERSION@" not in _read(path):
            problems.append(f"{path.relative_to(ROOT)}: no @VERSION@ placeholder")

    if problems:
        print(f"release version is {version}, but:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print(
            "\nUpdate every value, or run this before committing a release (D135).",
            file=sys.stderr,
        )
        return 1

    print(f"release version {version}: every package agrees")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
