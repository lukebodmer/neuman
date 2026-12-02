"""The machine-readable release: version, compatibility, asset hashes.

The website should not have to scrape a release page or hard-code a version.
This writes `release.json`, attached to the release, and a stable URL is all the
site needs: `releases/latest/download/release.json`. The same file is what a
person can read to answer "what version is this and what does it speak".

The compatibility facts are read from the code rather than passed in, so a
release cannot claim a schema or an RPC shape the build does not carry (D135).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "neuman-server/src/neuman_server/foundation/db/migrations"
CLIENTS = ROOT / "neuman-server/src/neuman_server/adapters/clients.py"

# Generated beside the artifacts, and not artifacts themselves.
_SKIP = {"SHA256SUMS", "release.json"}


def schema_version() -> int:
    """The newest migration number — what a restore and an upgrade compare."""

    versions = []
    for path in MIGRATIONS.glob("*.sql"):
        prefix = path.name.split("_", 1)[0]
        if prefix.isdigit():
            versions.append(int(prefix))
    if not versions:
        raise SystemExit(f"no migrations in {MIGRATIONS}")
    return max(versions)


def constant(name: str) -> str:
    text = CLIENTS.read_text(encoding="utf-8")
    match = re.search(rf"^{name}\s*=\s*(.+)$", text, re.MULTILINE)
    if match is None:
        raise SystemExit(f"{CLIENTS}: no {name}")
    return match.group(1).strip().strip('"')


def asset(path: Path) -> dict[str, object]:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {"name": path.name, "sha256": digest, "size": path.stat().st_size}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version", required=True, help="the product version, e.g. 0.2.0"
    )
    parser.add_argument("--tag", required=True, help="the git tag, e.g. v0.2.0")
    parser.add_argument(
        "--assets", required=True, type=Path, help="directory of artifacts"
    )
    parser.add_argument(
        "--out", required=True, type=Path, help="where to write release.json"
    )
    args = parser.parse_args()

    if args.tag != f"v{args.version}":
        raise SystemExit(f"tag {args.tag} does not name version {args.version}")

    files = sorted(
        path
        for path in args.assets.iterdir()
        if path.is_file() and path.name not in _SKIP and not path.name.startswith(".")
    )
    if not files:
        raise SystemExit(f"no artifacts in {args.assets}")

    repository = os.environ.get("GITHUB_REPOSITORY", "")
    manifest = {
        "version": args.version,
        "tag": args.tag,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "schema": schema_version(),
        "rpc": int(constant("RPC_VERSION")),
        "min_client": constant("MIN_CLIENT_RELEASE"),
        "notes": (
            f"https://github.com/{repository}/releases/tag/{args.tag}"
            if repository
            else None
        ),
        "assets": [asset(path) for path in files],
    }
    args.out.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.out} with {len(files)} assets")
    return 0


if __name__ == "__main__":
    sys.exit(main())
