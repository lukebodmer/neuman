"""Installed extensions on the client: verify, install, list, read their data.

An extension is a signed directory the person installs on their own machine
(D150). This module is the client's half of the contract: it checks the
signature against a key the machine's own configuration trusts, copies the
bundle under the state directory, and never accepts a bundle from the server.

The trust list is `<state>/extension-keys.json`; a deployment may also pin a
key through `NEUMAN_CLIENT_EXTENSION_KEY` (base64 of the raw Ed25519 key), the
same shape the macOS bundle's Sparkle key takes (D141). An untrusted key raises
`UntrustedKey` carrying the fingerprint, which the UI shows on its trust card
and echoes back as consent.

Extension data lives in `<state>/extensions-data/<id>/`, outside the extension
directory on purpose: the digest covers the whole bundle, so a report written
inside it would make the extension stop verifying on the next start.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import io
import json
import logging
import os
import re
import shutil
import tarfile
import tempfile
import tomllib
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

__all__ = [
    "CATALOG_DIR_ENV",
    "Extension",
    "ExtensionError",
    "ExtensionWorkspace",
    "UntrustedKey",
    "add_trusted_key",
    "catalog_extensions",
    "data_dir",
    "extensions_dir",
    "install_archive",
    "install_from_dir",
    "install_from_url",
    "list_installed",
    "load_extension",
    "read_data",
    "read_trusted_keys",
    "remove_installed",
    "trusted_keys",
]

_log = logging.getLogger("neuman_client.extensions")

_SIG_DOMAIN = "neuman-extension-v1"
_ID = re.compile(r"^[a-z][a-z0-9_]*$")
_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")
_MAX_ARCHIVE_BYTES = 32 * 1024 * 1024
_MAX_FILES = 512
_MAX_DATA_FILE = 256 * 1024
_MAX_DATA_FILES = 50

PINNED_KEY_ENV = "NEUMAN_CLIENT_EXTENSION_KEY"
CATALOG_DIR_ENV = "NEUMAN_CLIENT_EXTENSION_CATALOG_DIR"


class ExtensionError(RuntimeError):
    """An extension is malformed, unverifiable, or cannot be installed."""


class UntrustedKey(ExtensionError):
    """The bundle is signed, but by a key this machine has not trusted."""

    def __init__(self, *, fingerprint: str, public_key: str, publisher: str) -> None:
        super().__init__(
            f"the bundle is signed by an untrusted key (fingerprint {fingerprint})"
        )
        self.fingerprint = fingerprint
        self.public_key = public_key
        self.publisher = publisher


@dataclass(frozen=True, slots=True)
class ExtensionWorkspace:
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


def extensions_dir(state: Path) -> Path:
    return state / "extensions"


def data_dir(state: Path, extension_id: str) -> Path:
    """Where an extension's tools write data and its workspace renderer reads it."""

    return state / "extensions-data" / extension_id


def _keys_path(state: Path) -> Path:
    return state / "extension-keys.json"


def fingerprint(public_key: str) -> str:
    try:
        raw = base64.b64decode(public_key, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ExtensionError(f"the signing key is not base64: {exc}") from exc
    if len(raw) != 32:
        raise ExtensionError(f"an Ed25519 public key is 32 bytes, got {len(raw)}")
    return hashlib.sha256(raw).hexdigest()


def sign_payload(extension_id: str, version: str, digest: str) -> bytes:
    return f"{_SIG_DOMAIN}\nsig\n{extension_id}\n{version}\n{digest}\n".encode()


def bundle_digest(root: str | Path) -> str:
    base = Path(root)
    if not base.is_dir():
        raise ExtensionError(f"extension directory not found: {base}")
    entries: list[tuple[str, str]] = []
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        if path.is_symlink():
            raise ExtensionError(f"{path}: symlinks are not allowed in a bundle")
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


def read_manifest(root: Path) -> dict[str, Any]:
    path = root / "extension.toml"
    try:
        document = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ExtensionError(f"{path}: cannot read extension manifest: {exc}") from exc
    section = document.get("extension")
    if not isinstance(section, dict):
        raise ExtensionError(f"{path}: no [extension] table")
    for key in ("id", "version", "title", "summary", "description", "publisher", "license"):
        if not isinstance(section.get(key), str) or not section[key]:
            raise ExtensionError(f"{path}: [extension] needs a non-empty `{key}`")
    if not _ID.fullmatch(section["id"]):
        raise ExtensionError(f"{path}: extension id {section['id']!r} is not a bare name")
    if not _VERSION.fullmatch(section["version"]):
        raise ExtensionError(f"{path}: version {section['version']!r} is not x.y.z")
    for key in ("homepage", "source"):
        value = section.get(key)
        if value is not None and (
            not isinstance(value, str) or not value.startswith("https://")
        ):
            raise ExtensionError(f"{path}: `{key}` must be an https:// URL")
    workspace = document.get("workspace")
    if workspace is not None:
        if not isinstance(workspace, dict):
            raise ExtensionError(f"{path}: [workspace] must be a table")
        for key in ("id", "title", "renderer", "toolkit"):
            if not isinstance(workspace.get(key), str) or not workspace[key]:
                raise ExtensionError(f"{path}: [workspace] needs a non-empty `{key}`")
    return document


def verify_bundle(root: str | Path) -> tuple[str, str, str]:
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
    workspace_doc = document.get("workspace")
    workspace = (
        ExtensionWorkspace(
            id=str(workspace_doc["id"]),
            title=str(workspace_doc["title"]),
            renderer=str(workspace_doc["renderer"]),
            toolkit=str(workspace_doc["toolkit"]),
        )
        if isinstance(workspace_doc, dict)
        else None
    )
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


def _read_keys_file(path: Path) -> dict[str, str]:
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


def read_trusted_keys(state: Path) -> dict[str, str]:
    return _read_keys_file(_keys_path(state))


def trusted_keys(state: Path) -> dict[str, str]:
    trusted = read_trusted_keys(state)
    pinned = os.environ.get(PINNED_KEY_ENV, "")
    if pinned:
        trusted[fingerprint(pinned)] = pinned
    return trusted


def add_trusted_key(state: Path, public_key: str) -> str:
    key_fingerprint = fingerprint(public_key)
    path = _keys_path(state)
    keys = read_trusted_keys(state)
    if key_fingerprint in keys:
        return key_fingerprint
    keys[key_fingerprint] = public_key
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    )
    try:
        with handle:
            json.dump(
                {"keys": {fp: {"public_key": key} for fp, key in sorted(keys.items())}},
                handle,
                indent=2,
                sort_keys=True,
            )
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(handle.name, path)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise
    return key_fingerprint


def list_installed(state: Path) -> list[Extension]:
    """Every valid installed extension; a broken one is skipped and logged."""

    root = extensions_dir(state)
    if not root.is_dir():
        return []
    installed: list[Extension] = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        try:
            installed.append(load_extension(child, expected_id=child.name))
        except ExtensionError as exc:
            _log.warning("extension %s skipped: %s", child.name, exc)
    return installed


def catalog_extensions(directory: str | Path | None) -> list[Extension]:
    """Signed bundles shipped with this client's release, by id (D153)."""

    if not directory:
        return []
    base = Path(directory)
    if not base.is_dir():
        return []
    found: list[Extension] = []
    for child in sorted(base.iterdir()):
        if not child.is_dir() or child.name.startswith("."):
            continue
        try:
            found.append(load_extension(child, expected_id=child.name))
        except ExtensionError as exc:
            _log.warning("catalog extension %s skipped: %s", child.name, exc)
    return found


def _copy_bundle(source: Path, destination: Path) -> None:
    """Copy a verified bundle without following links or keeping stray files."""

    destination.mkdir(parents=True, exist_ok=False)
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if path.is_symlink():
            raise ExtensionError(f"{path}: symlinks are not allowed in a bundle")
        if path.is_dir():
            (destination / relative).mkdir(parents=True, exist_ok=True)
            continue
        if not path.is_file():
            continue
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)


def install_from_dir(state: Path, source: str | Path, *, trust: str | None = None) -> Extension:
    """Install a verified bundle from a local directory, as the person."""

    root = Path(source)
    extension = load_extension(root)
    keys = trusted_keys(state)
    newly_trusted = extension.fingerprint not in keys
    if newly_trusted:
        if trust != extension.fingerprint:
            raise UntrustedKey(
                fingerprint=extension.fingerprint,
                public_key=extension.public_key,
                publisher=extension.publisher,
            )
    elif trust is not None and trust != extension.fingerprint:
        raise ExtensionError("the named fingerprint is not the key that signed this bundle")

    target_dir = extensions_dir(state)
    target_dir.mkdir(mode=0o750, parents=True, exist_ok=True)
    target = target_dir / extension.id
    temporary = target_dir / f".install-{extension.id}-{os.getpid()}"
    if temporary.exists():
        shutil.rmtree(temporary, ignore_errors=True)
    try:
        _copy_bundle(root, temporary)
        # Copying is not trusted until re-verified: a file could have changed
        # between the first read and the copy.
        copied = load_extension(temporary, expected_id=extension.id)
        if copied.digest != extension.digest:
            raise ExtensionError("the bundle changed while being installed")
        backup: Path | None = None
        if target.exists():
            backup = target_dir / f".old-{extension.id}-{os.getpid()}"
            if backup.exists():
                shutil.rmtree(backup, ignore_errors=True)
            os.rename(target, backup)
        try:
            os.rename(temporary, target)
        except BaseException:
            if backup is not None and backup.exists() and not target.exists():
                os.rename(backup, target)
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary, ignore_errors=True)

    if newly_trusted:
        add_trusted_key(state, extension.public_key)
    data_dir(state, extension.id).mkdir(mode=0o750, parents=True, exist_ok=True)
    return load_extension(target, expected_id=extension.id)


def _safe_extract(archive: bytes) -> tempfile.TemporaryDirectory[str]:
    """Extract a tar.gz into a temporary directory, refusing every escape."""

    temporary = tempfile.TemporaryDirectory(prefix="neuman-extension-")
    root = Path(temporary.name)
    try:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tar:
            members = tar.getmembers()
            if len(members) > _MAX_FILES:
                raise ExtensionError("the archive has too many files")
            total = 0
            for member in members:
                name = member.name
                if not name or name.startswith("/") or "\\" in name:
                    raise ExtensionError(f"unsafe path in archive: {name!r}")
                parts = Path(name).parts
                if any(part in ("", ".", "..") for part in parts):
                    raise ExtensionError(f"unsafe path in archive: {name!r}")
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ExtensionError(f"unsupported entry in archive: {name!r}")
                total += member.size
                if total > _MAX_ARCHIVE_BYTES:
                    raise ExtensionError("the archive is larger than the size limit")
            tar.extractall(root, filter="data")
    except (tarfile.TarError, OSError) as exc:
        temporary.cleanup()
        raise ExtensionError(f"cannot read the extension archive: {exc}") from exc
    return temporary


def install_archive(state: Path, archive: bytes, *, trust: str | None = None) -> Extension:
    """Install a downloaded .tar.gz bundle."""

    if len(archive) > _MAX_ARCHIVE_BYTES:
        raise ExtensionError("the archive is larger than the size limit")
    temporary = _safe_extract(archive)
    try:
        root = Path(temporary.name)
        entries = [p for p in root.iterdir() if not p.name.startswith(".")]
        if len(entries) == 1 and entries[0].is_dir():
            root = entries[0]
        return install_from_dir(state, root, trust=trust)
    finally:
        temporary.cleanup()


def install_from_url(state: Path, url: str, *, trust: str | None = None) -> Extension:
    """Fetch a bundle directly from the publisher on the person's own network.

    The server only relays the address; it never carries the bytes (D150). The
    signature checked in `install_archive` is what decides whether the download
    is the publisher's, so a substituted address fails verification.
    """

    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ExtensionError("an extension source must be an https:// URL")
    request = urllib.request.Request(url, headers={"User-Agent": "neuman-client"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = response.read(_MAX_ARCHIVE_BYTES + 1)
    except OSError as exc:
        raise ExtensionError(f"cannot download {url}: {exc}") from exc
    if len(data) > _MAX_ARCHIVE_BYTES:
        raise ExtensionError("the downloaded archive is larger than the size limit")
    return install_archive(state, data, trust=trust)


def remove_installed(state: Path, extension_id: str) -> None:
    """Remove an installed extension and its data directory."""

    if not _ID.fullmatch(extension_id):
        raise ExtensionError(f"{extension_id!r} is not an extension id")
    root = extensions_dir(state) / extension_id
    if not root.is_dir():
        raise ExtensionError(f"no extension `{extension_id}` is installed")
    shutil.rmtree(root)
    shutil.rmtree(data_dir(state, extension_id), ignore_errors=True)


def read_data(state: Path, extension_id: str) -> list[dict[str, str]]:
    """Text reports an extension's tools wrote, newest first, bounded."""

    if not _ID.fullmatch(extension_id):
        return []
    root = data_dir(state, extension_id)
    if not root.is_dir():
        return []
    files: list[Path] = []
    for path in sorted(root.iterdir()):
        if path.is_symlink() or not path.is_file() or path.name.startswith("."):
            continue
        files.append(path)
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    shown: list[dict[str, str]] = []
    for path in files[:_MAX_DATA_FILES]:
        try:
            data = path.read_bytes()[:_MAX_DATA_FILE]
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        suffix = path.suffix.lower()
        media = (
            "text/markdown"
            if suffix == ".md"
            else "application/json"
            if suffix == ".json"
            else "text/plain"
        )
        shown.append({"name": path.name, "media_type": media, "text": text})
    return shown
