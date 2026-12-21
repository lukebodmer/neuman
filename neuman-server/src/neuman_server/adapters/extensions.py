"""Extension bundles: reading, hashing, verifying and trusting them (D150).

An extension is a signed directory: `extension.toml`, zero or more toolkits in
`toolkits/`, tool manifests in `tools/<name>/manifest.toml`, programs in
`bin/`, and whatever docs or recipes it carries. Every regular file except the
top-level `extension.sig` is hashed into one digest, and the digest, id and
version are signed with Ed25519. The signature says who wrote the bundle; a key
the machine's own configuration trusts decides whether that publisher is
trusted at all.

The server reads only the manifests and toolkits. It never runs an extension's
program: those run on the client, as the person, under the same gate and
approval as every other tool (D3, D150). Nor does the server ever hand a client
a bundle: a client installs from the publisher's own address or a local file and
verifies it against its own trust list.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import os
import shutil
import tarfile
import tempfile
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

__all__ = [
    "MAX_ARCHIVE_BYTES",
    "Extension",
    "ExtensionError",
    "ExtensionWorkspace",
    "UntrustedKey",
    "add_trusted_key",
    "bundle_digest",
    "cleanup_installs",
    "extract_bundle",
    "fingerprint",
    "load_extension",
    "make_writable",
    "read_manifest",
    "read_trusted_keys",
    "remove_tree",
    "sign_payload",
    "verify_bundle",
    "write_bundle",
]

# The domain separates this signature from every other use of Ed25519 in the
# project; a signature over an extension digest cannot be replayed as one over
# a release archive, and the message itself names the id and version so an
# attacker cannot move a signature from one extension to another.
_SIG_DOMAIN = "neuman-extension-v1"

_MAX_FILES = 512
_MAX_FILE_BYTES = 8 * 1024 * 1024
_MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_BYTES = _MAX_TOTAL_BYTES


class ExtensionError(RuntimeError):
    """An extension bundle is malformed, unverifiable, or cannot be installed."""


class UntrustedKey(ExtensionError):
    """The bundle is signed, but by a key this machine has not trusted (D150).

    Carries the key and its fingerprint so the caller can show the trust card
    and let the person decide; installing again with the fingerprint is the
    consent.
    """

    def __init__(self, *, fingerprint: str, public_key: str, publisher: str) -> None:
        super().__init__(
            f"the bundle is signed by an untrusted key (fingerprint {fingerprint})"
        )
        self.fingerprint = fingerprint
        self.public_key = public_key
        self.publisher = publisher


@dataclass(frozen=True, slots=True)
class ExtensionWorkspace:
    """A workspace the client draws for this extension (D151, D157)."""

    id: str
    title: str
    renderer: str
    toolkit: str

    def to_json(self) -> dict[str, str]:
        return {
            "id": self.id,
            "title": self.title,
            "renderer": self.renderer,
            "toolkit": self.toolkit,
        }


@dataclass(frozen=True, slots=True)
class Extension:
    """One verified, installed extension."""

    id: str
    version: str
    title: str
    summary: str
    description: str
    publisher: str
    license: str
    homepage: str | None
    source: str | None
    workspace: ExtensionWorkspace | None
    path: Path
    digest: str
    public_key: str
    fingerprint: str

    def to_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "version": self.version,
            "title": self.title,
            "summary": self.summary,
            "description": self.description,
            "publisher": self.publisher,
            "license": self.license,
            "homepage": self.homepage,
            "source": self.source,
            "workspace": (self.workspace.to_json() if self.workspace is not None else None),
            "digest": self.digest,
            "fingerprint": self.fingerprint,
        }


def fingerprint(public_key: str) -> str:
    """The identity a trust card shows: SHA-256 of the raw Ed25519 key bytes."""

    try:
        raw = base64.b64decode(public_key, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ExtensionError(f"the signing key is not base64: {exc}") from exc
    if len(raw) != 32:
        raise ExtensionError(f"an Ed25519 public key is 32 bytes, got {len(raw)}")
    return hashlib.sha256(raw).hexdigest()


def sign_payload(extension_id: str, version: str, digest: str) -> bytes:
    """What `extension.sig` signs. Kept beside `verify_bundle` so the two agree."""

    return f"{_SIG_DOMAIN}\nsig\n{extension_id}\n{version}\n{digest}\n".encode()


def bundle_digest(root: str | Path) -> str:
    """The digest of every file in the bundle except its top-level `extension.sig`."""

    base = Path(root)
    if not base.is_dir():
        raise ExtensionError(f"extension directory not found: {base}")
    entries: list[tuple[str, str]] = []
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(base).as_posix()
        if relative == "extension.sig":
            continue
        entries.append((relative, hashlib.sha256(path.read_bytes()).hexdigest()))
    entries.sort()
    digest = hashlib.sha256()
    digest.update(f"{_SIG_DOMAIN}\nfiles\n".encode())
    for relative, file_digest in entries:
        digest.update(relative.encode("utf-8") + b"\0" + file_digest.encode("ascii") + b"\n")
    return digest.hexdigest()


def read_manifest(root: str | Path) -> dict[str, Any]:
    """Decode `extension.toml` and validate it against the shared contract."""

    path = Path(root) / "extension.toml"
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ExtensionError(f"{path}: cannot read extension manifest: {exc}") from exc

    try:
        from neuman_contracts import extension as contract
    except ImportError:  # pragma: no cover - contracts always present in prod
        contract = None
    if contract is not None:
        from jsonschema import ValidationError

        try:
            contract.validate(document)
        except ValidationError as exc:
            raise ExtensionError(
                f"{path}: extension manifest violates its schema: {exc.message}"
            ) from exc

    section = document.get("extension")
    if not isinstance(section, dict):
        raise ExtensionError(f"{path}: no [extension] table")
    workspace = document.get("workspace")
    if workspace is not None and not isinstance(workspace, dict):
        raise ExtensionError(f"{path}: [workspace] must be a table")
    return document


def _manifest_workspace(document: dict[str, Any]) -> ExtensionWorkspace | None:
    workspace = document.get("workspace")
    if not isinstance(workspace, dict):
        return None
    return ExtensionWorkspace(
        id=str(workspace["id"]),
        title=str(workspace["title"]),
        renderer=str(workspace["renderer"]),
        toolkit=str(workspace["toolkit"]),
    )


def verify_bundle(root: str | Path) -> tuple[str, str, str]:
    """Check `extension.sig` over the bundle. Returns (public_key, fingerprint, digest).

    This proves the files are the ones the signer signed; it does not decide
    whether the signer is trusted. Trust is the machine's own list (D150).
    """

    base = Path(root)
    document = read_manifest(base)
    section = document["extension"]
    sig_path = base / "extension.sig"
    try:
        record = json.loads(sig_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ExtensionError(f"{sig_path}: cannot read signature: {exc}") from exc
    if not isinstance(record, dict) or record.get("algorithm") != "ed25519":
        raise ExtensionError(f"{sig_path}: not an ed25519 signature")

    public_key = record.get("public_key")
    signature = record.get("signature")
    if not isinstance(public_key, str) or not isinstance(signature, str):
        raise ExtensionError(f"{sig_path}: public_key and signature must be strings")
    try:
        key_bytes = base64.b64decode(public_key, validate=True)
        signature_bytes = base64.b64decode(signature, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ExtensionError(f"{sig_path}: malformed base64: {exc}") from exc
    if len(key_bytes) != 32:
        raise ExtensionError(f"{sig_path}: Ed25519 public keys are 32 bytes")
    if len(signature_bytes) != 64:
        raise ExtensionError(f"{sig_path}: Ed25519 signatures are 64 bytes")

    digest = bundle_digest(base)
    payload = sign_payload(str(section["id"]), str(section["version"]), digest)
    try:
        Ed25519PublicKey.from_public_bytes(key_bytes).verify(signature_bytes, payload)
    except InvalidSignature as exc:
        raise ExtensionError(f"{sig_path}: the signature does not match the bundle") from exc

    return public_key, fingerprint(public_key), digest


def load_extension(root: str | Path, *, expected_id: str | None = None) -> Extension:
    """Read, verify and describe one extension directory.

    `expected_id` is the directory name when loading from a store: an extension
    whose id does not name its directory would give two installations different
    ideas of what the name refers to (D3).
    """

    base = Path(root)
    document = read_manifest(base)
    section = document["extension"]
    extension_id = str(section["id"])
    if expected_id is not None and extension_id != expected_id:
        raise ExtensionError(
            f"{base}: extension id {extension_id!r} does not match its directory "
            f"{expected_id!r}"
        )
    public_key, key_fingerprint, digest = verify_bundle(base)
    workspace = _manifest_workspace(document)
    if (
        workspace is not None
        and not (base / "toolkits" / f"{workspace.toolkit}.toml").is_file()
    ):
        raise ExtensionError(
            f"{base}: workspace names toolkit {workspace.toolkit!r}, "
            "which the extension does not ship"
        )
    return Extension(
        id=extension_id,
        version=str(section["version"]),
        title=str(section["title"]),
        summary=str(section["summary"]),
        description=str(section["description"]),
        publisher=str(section["publisher"]),
        license=str(section["license"]),
        homepage=section.get("homepage"),
        source=section.get("source"),
        workspace=workspace,
        path=base,
        digest=digest,
        public_key=public_key,
        fingerprint=key_fingerprint,
    )


# -- the local trust list ------------------------------------------------------
#
# One JSON file under the state directory, readable and writable only by the
# account that owns the appliance (0600). It holds publisher keys by
# fingerprint; the pinned key from the deployment is checked in addition and is
# not written here.


def read_trusted_keys(path: Path) -> dict[str, str]:
    """fingerprint -> base64 public key. A missing file is an empty list."""

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise ExtensionError(f"{path}: cannot read trusted keys: {exc}") from exc
    keys = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(keys, dict):
        raise ExtensionError(f"{path}: trusted keys file must hold a `keys` object")
    trusted: dict[str, str] = {}
    for value in keys.values():
        if not isinstance(value, dict) or not isinstance(value.get("public_key"), str):
            raise ExtensionError(f"{path}: each trusted key needs a public_key")
        key = value["public_key"]
        trusted[fingerprint(key)] = key
    return trusted


def add_trusted_key(path: Path, public_key: str) -> str:
    """Record one key in the local trust list, returning its fingerprint."""

    key_fingerprint = fingerprint(public_key)
    keys = read_trusted_keys(path)
    if key_fingerprint in keys:
        return key_fingerprint
    keys[key_fingerprint] = public_key
    document = {
        "keys": {fp: {"public_key": key} for fp, key in sorted(keys.items())},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    )
    try:
        with handle:
            json.dump(document, handle, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(handle.name, path)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise
    return key_fingerprint


def write_bundle(root: str | Path, files: dict[str, bytes]) -> None:
    """Write a validated file map into `root`, refusing unsafe paths.

    The admin socket carries a bundle as base64 file contents; this is where
    they become a directory. A path that escapes the directory or a bundle too
    large to be a tool set is refused before a byte is written.
    """

    base = Path(root)
    if len(files) > _MAX_FILES:
        raise ExtensionError(f"a bundle has at most {_MAX_FILES} files")
    total = 0
    for relative, content in files.items():
        if not relative or relative.startswith("/") or "\\" in relative:
            raise ExtensionError(f"unsafe path in bundle: {relative!r}")
        parts = Path(relative).parts
        if any(part in ("", ".", "..") for part in parts):
            raise ExtensionError(f"unsafe path in bundle: {relative!r}")
        if len(content) > _MAX_FILE_BYTES:
            raise ExtensionError(f"{relative}: file is larger than {_MAX_FILE_BYTES} bytes")
        total += len(content)
        if total > _MAX_TOTAL_BYTES:
            raise ExtensionError("the bundle is larger than the size limit")
    base.mkdir(parents=True, exist_ok=True)
    for relative, content in files.items():
        destination = base / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)


def extract_bundle(destination: str | Path, archive: bytes) -> Path:
    """Extract a `.tar.gz` extension bundle into `destination`, returning its root.

    The admin page uploads the archive directly. The same limits and refusals
    as `write_bundle` apply before extraction: no escape, links, devices or
    oversized member, and a tarball with one wrapping directory is unwrapped like
    the client's installer so a publisher's archive layout does not matter.
    """

    if len(archive) > MAX_ARCHIVE_BYTES:
        raise ExtensionError("the archive is larger than the size limit")
    base = Path(destination)
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            members = tar.getmembers()
            if len(members) > _MAX_FILES:
                raise ExtensionError(f"a bundle has at most {_MAX_FILES} files")
            total = 0
            for member in members:
                name = member.name
                if not name or name.startswith("/") or "\\" in name:
                    raise ExtensionError(f"unsafe path in bundle: {name!r}")
                parts = Path(name).parts
                if any(part in ("", ".", "..") for part in parts):
                    raise ExtensionError(f"unsafe path in bundle: {name!r}")
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ExtensionError(f"unsupported entry in bundle: {name!r}")
                if member.isfile() and member.size > _MAX_FILE_BYTES:
                    raise ExtensionError(f"{name}: file is larger than {_MAX_FILE_BYTES} bytes")
                total += member.size
                if total > _MAX_TOTAL_BYTES:
                    raise ExtensionError("the bundle is larger than the size limit")
            base.mkdir(parents=True, exist_ok=True)
            tar.extractall(base, filter="data")
    except (tarfile.TarError, OSError) as exc:
        raise ExtensionError(f"cannot read the extension archive: {exc}") from exc
    entries = [path for path in base.iterdir() if not path.name.startswith(".")]
    root = (
        entries[0]
        if len(entries) == 1 and entries[0].is_dir() and not entries[0].is_symlink()
        else base
    )
    make_writable(root)
    return root


def make_writable(root: str | Path) -> None:
    """Give the owner write permission across a bundle copy.

    A catalog bundle comes from the Nix store with read-only directories (0555)
    and files (0444). Renaming a directory rewrites its `..` entry, which needs
    write permission on the directory itself, and removing an installed copy
    needs write on every directory; copying the store's modes verbatim makes
    both fail with EACCES. Executable bits stay as they are.
    """

    base = Path(root)
    for directory, _, files in os.walk(base):
        current = Path(directory)
        current.chmod(current.stat().st_mode | 0o700)
        for name in files:
            path = current / name
            if path.is_symlink():
                continue
            path.chmod(path.stat().st_mode | 0o600)


def remove_tree(path: str | Path) -> None:
    """Remove a bundle tree even when its directories were copied read-only."""

    base = Path(path)
    if base.is_symlink() or not base.is_dir():
        base.unlink(missing_ok=True)
        return
    if not base.exists():
        return
    for directory, _, _ in os.walk(base):
        try:
            current = Path(directory)
            current.chmod(current.stat().st_mode | 0o700)
        except OSError:
            pass
    shutil.rmtree(base, ignore_errors=True)


def cleanup_installs(extensions_dir: str | Path) -> None:
    """Clear temporary install directories left by an interrupted attempt."""

    base = Path(extensions_dir)
    if not base.is_dir():
        return
    for child in base.iterdir():
        if child.name.startswith(".install-"):
            remove_tree(child)


def replace_install(new_root: Path, target: Path) -> None:
    """Move a validated bundle into place, replacing an older installation."""

    make_writable(new_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    backup: Path | None = None
    if target.exists():
        backup = target.parent / f".{target.name}.old-{os.getpid()}"
        if backup.exists():
            remove_tree(backup)
        os.rename(target, backup)
    try:
        os.rename(new_root, target)
    except BaseException:
        if backup is not None and backup.exists() and not target.exists():
            os.rename(backup, target)
        raise
    if backup is not None:
        remove_tree(backup)
