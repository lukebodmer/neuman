#!/usr/bin/env python3
"""Sign, pack and inspect Neuman extension bundles (D150).

This is publisher tooling, not part of the server or the client. It needs
`cryptography` (the same dependency both halves use to verify signatures).

    python3 extensions/tool.py generate-key neuman-extension.key
    python3 extensions/tool.py sign extensions/security --key neuman-extension.key
    python3 extensions/tool.py pack extensions/security --out security-0.1.0.tar.gz
    python3 extensions/tool.py fingerprint neuman-extension.key

A private key is a base64 Ed25519 key on one line, written 0600. Keep it out
of the repository, like the Sparkle signing key (D141): the public half is
what a deployment pins (`NEUMAN_EXTENSION_PUBLIC_KEY` on the server,
`NEUMAN_CLIENT_EXTENSION_KEY` on a client), or what a person trusts by
fingerprint on the install card.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import tarfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
)

_SIG_DOMAIN = "neuman-extension-v1"


def _manifest(root: Path) -> tuple[str, str]:
    import tomllib

    document = tomllib.loads((root / "extension.toml").read_text(encoding="utf-8"))
    section = document["extension"]
    return str(section["id"]), str(section["version"])


def _digest(root: Path) -> str:
    entries = []
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        if relative == "extension.sig":
            continue
        entries.append((relative, hashlib.sha256(path.read_bytes()).hexdigest()))
    entries.sort()
    digest = hashlib.sha256()
    digest.update(f"{_SIG_DOMAIN}\nfiles\n".encode())
    for relative, file_digest in entries:
        digest.update(
            relative.encode("utf-8") + b"\0" + file_digest.encode("ascii") + b"\n"
        )
    return digest.hexdigest()


def _payload(extension_id: str, version: str, digest: str) -> bytes:
    return f"{_SIG_DOMAIN}\nsig\n{extension_id}\n{version}\n{digest}\n".encode()


def _load_private(path: Path) -> Ed25519PrivateKey:
    raw = base64.b64decode(path.read_text(encoding="utf-8").strip(), validate=True)
    return Ed25519PrivateKey.from_private_bytes(raw)


def _public_b64(key: Ed25519PrivateKey) -> str:
    raw = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def _fingerprint(public_b64: str) -> str:
    return hashlib.sha256(base64.b64decode(public_b64)).hexdigest()


def generate_key(path: Path) -> int:
    if path.exists():
        print(
            f"{path} already exists; refusing to overwrite a signing key",
            file=sys.stderr,
        )
        return 1
    key = Ed25519PrivateKey.generate()
    raw = key.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(base64.b64encode(raw).decode("ascii") + "\n")
    public = _public_b64(key)
    print(f"wrote {path} (0600)")
    print(f"public key: {public}")
    print(f"fingerprint: {_fingerprint(public)}")
    return 0


def sign(root: Path, key_path: Path) -> int:
    extension_id, version = _manifest(root)
    digest = _digest(root)
    key = _load_private(key_path)
    signature = key.sign(_payload(extension_id, version, digest))
    record = {
        "algorithm": "ed25519",
        "public_key": _public_b64(key),
        "signature": base64.b64encode(signature).decode("ascii"),
    }
    (root / "extension.sig").write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        f"signed {extension_id} {version} with fingerprint {_fingerprint(record['public_key'])}"
    )
    return 0


def pack(root: Path, output: Path) -> int:
    if not (root / "extension.sig").is_file():
        print("the bundle is not signed; run `sign` first", file=sys.stderr)
        return 1
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, "w:gz") as archive:
        for path in sorted(root.rglob("*")):
            if path.is_symlink():
                print(f"{path}: symlinks are not packed", file=sys.stderr)
                return 1
            archive.add(
                path, arcname=path.relative_to(root).as_posix(), recursive=False
            )
    print(f"wrote {output}")
    return 0


def fingerprint(key_path: Path) -> int:
    try:
        key = _load_private(key_path)
    except ValueError:
        # Also accept a public key where the caller has only that.
        public = key_path.read_text(encoding="utf-8").strip()
        print(_fingerprint(public))
        return 0
    print(_fingerprint(_public_b64(key)))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="extension-tool", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    generate = sub.add_parser("generate-key", help="make an Ed25519 signing key")
    generate.add_argument("path", type=Path)
    signing = sub.add_parser("sign", help="write extension.sig for a bundle directory")
    signing.add_argument("bundle", type=Path)
    signing.add_argument("--key", required=True, type=Path)
    packing = sub.add_parser("pack", help="tar.gz a signed bundle")
    packing.add_argument("bundle", type=Path)
    packing.add_argument("--out", required=True, type=Path)
    printing = sub.add_parser(
        "fingerprint", help="the key fingerprint a trust card shows"
    )
    printing.add_argument("path", type=Path)
    args = parser.parse_args(argv)
    if args.command == "generate-key":
        return generate_key(args.path)
    if args.command == "sign":
        return sign(args.bundle, args.key)
    if args.command == "pack":
        return pack(args.bundle, args.out)
    return fingerprint(args.path)


if __name__ == "__main__":
    raise SystemExit(main())
