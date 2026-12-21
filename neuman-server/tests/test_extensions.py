"""Extensions: signed bundles, their toolkits, and the admin routes (D150)."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import shutil
import tarfile
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from surface import build_surface
from test_http_surface import as_peer, authenticate

from neuman_server.adapters.extensions import (
    ExtensionError,
    add_trusted_key,
    bundle_digest,
    cleanup_installs,
    extract_bundle,
    fingerprint,
    load_extension,
    read_manifest,
    read_trusted_keys,
    sign_payload,
    write_bundle,
)
from neuman_server.adapters.registry import load_registry

ROOT = Path(__file__).resolve().parents[2]
SECURITY = ROOT / "extensions" / "security"


def _make_writable(root: Path) -> None:
    """Copies from the Nix store inherit its read-only modes; tests edit them."""

    root.chmod(0o755)
    for path in root.rglob("*"):
        if path.is_dir():
            path.chmod(0o755)
        elif path.stat().st_mode & 0o111:
            path.chmod(0o755)
        else:
            path.chmod(0o644)


def _key() -> tuple[Ed25519PrivateKey, str]:
    key = Ed25519PrivateKey.generate()
    public = base64.b64encode(
        key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    return key, public


def _sign(root: Path, key: Ed25519PrivateKey) -> tuple[str, str]:
    document = read_manifest(root)
    section = document["extension"]
    digest = bundle_digest(root)
    payload = sign_payload(str(section["id"]), str(section["version"]), digest)
    public = base64.b64encode(
        key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    ).decode("ascii")
    record = {
        "algorithm": "ed25519",
        "public_key": public,
        "signature": base64.b64encode(key.sign(payload)).decode("ascii"),
    }
    (root / "extension.sig").write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return digest, fingerprint(public)


def _bundle(tmp_path: Path) -> tuple[Path, Ed25519PrivateKey, str]:
    root = tmp_path / "security"
    shutil.copytree(SECURITY, root)
    _make_writable(root)
    key, public = _key()
    _sign(root, key)
    return root, key, fingerprint(public)


def _files(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): base64.b64encode(path.read_bytes()).decode("ascii")
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _archive(root: Path, *, wrap: str | None = None) -> str:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(root.rglob("*")):
            name = path.relative_to(root).as_posix()
            archive.add(path, arcname=f"{wrap}/{name}" if wrap else name, recursive=False)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


# -- the bundle ---------------------------------------------------------------


def test_a_signed_extension_loads_and_describes_itself(tmp_path):
    root, _, _fp = _bundle(tmp_path)
    extension = load_extension(root, expected_id="security")
    assert extension.id == "security"
    assert extension.version == "0.1.0"
    assert extension.workspace is not None and extension.workspace.toolkit == "security_net"
    assert extension.workspace.renderer == "reports"
    assert extension.digest == bundle_digest(root)
    assert extension.license == "Apache-2.0"


def test_the_release_catalog_ships_blender_slicer_and_security():
    for name in ("blender", "slicer", "security"):
        extension = load_extension(ROOT / "extensions" / name, expected_id=name)
        assert extension.id == name
        assert extension.publisher == "neuman"


def test_tampering_with_a_file_fails_the_signature(tmp_path):
    root, _, _fp = _bundle(tmp_path)
    manifest = root / "tools" / "net_scan" / "manifest.toml"
    manifest.write_text(manifest.read_text() + "\n# changed\n", encoding="utf-8")
    with pytest.raises(ExtensionError, match="signature does not match"):
        load_extension(root)


def test_an_unsigned_bundle_is_refused(tmp_path):
    root = tmp_path / "security"
    shutil.copytree(SECURITY, root)
    _make_writable(root)
    (root / "extension.sig").unlink(missing_ok=True)
    with pytest.raises(ExtensionError, match="cannot read signature"):
        load_extension(root)


def test_the_id_must_match_the_installed_directory(tmp_path):
    root, _, _fp = _bundle(tmp_path)
    with pytest.raises(ExtensionError, match="does not match its directory"):
        load_extension(root, expected_id="other")


def test_a_trusted_is_recorded_by_fingerprint(tmp_path):
    path = tmp_path / "extension-keys.json"
    _, public = _key()
    key_fp = add_trusted_key(path, public)
    assert read_trusted_keys(path) == {key_fp: public}
    assert add_trusted_key(path, public) == key_fp


def test_write_bundle_refuses_a_path_that_escapes(tmp_path):
    with pytest.raises(ExtensionError, match="unsafe path"):
        write_bundle(tmp_path / "bundle", {"../escape": b"x"})
    with pytest.raises(ExtensionError, match="unsafe path"):
        write_bundle(tmp_path / "bundle", {"/etc/passwd": b"x"})


# -- the registry -------------------------------------------------------------


def test_the_registry_loads_an_extension_and_its_toolkits(tmp_path):
    root, _, _fp = _bundle(tmp_path)
    extensions = tmp_path / "extensions"
    extensions.mkdir()
    shutil.copytree(root, extensions / "security")

    registry = load_registry(ROOT / "tools", extensions)

    assert [extension.id for extension in registry.extensions()] == ["security"]
    assert registry.extension_of_tool("net_scan") == "security"
    assert registry.extension_of_toolkit("security_net") == "security"
    assert registry.toolkit("security_net").tools == ("net_scan",)
    assert registry.toolkit("security_web").tools == ("vuln_scan",)
    assert (
        registry.manifest_digest("net_scan")
        == hashlib.sha256(
            (root / "tools" / "net_scan" / "manifest.toml").read_bytes()
        ).hexdigest()
    )

    installed = registry.installed(lambda: [])
    assert installed.get("net_scan") is None
    assert installed.withheld("net_scan") == "security_net"

    enabled = registry.installed(lambda: ["security_net"])
    assert enabled.get("net_scan") is not None
    assert enabled.withheld("net_scan") is None
    assert enabled.get("vuln_scan") is None  # security_web is still off


def test_a_broken_extension_is_skipped_and_the_built_ins_stay(tmp_path):
    root, _, _fp = _bundle(tmp_path)
    (root / "tools" / "net_scan" / "manifest.toml").write_text("broken", encoding="utf-8")
    extensions = tmp_path / "extensions"
    extensions.mkdir()
    shutil.copytree(root, extensions / "security")

    registry = load_registry(ROOT / "tools", extensions)

    assert registry.extensions() == ()
    assert registry.toolkit("security_net") is None
    assert registry.get("fs_read") is not None
    assert registry.get("net_scan") is None


# -- through the app ----------------------------------------------------------


@pytest.fixture
def surface(monkeypatch, tmp_path):
    surface = build_surface(monkeypatch, tmp_path)
    settings = replace(
        surface.services.settings,
        registry_dir=ROOT / "tools",
        state_dir=tmp_path / "state",
    )
    surface.services.settings = settings
    surface.services.registry = load_registry(
        settings.registry_dir, settings.extensions_dir
    ).installed(lambda: (surface.services.baseline or {}).get("toolkits") or ())
    surface.services.baseline.setdefault("toolkits", [])
    return surface


@pytest.fixture
def client(surface):
    with surface.client() as running:
        yield running


@pytest.fixture
def operator(monkeypatch, surface, client):
    surface.accounts.groups["neuman-admin"].add("alice")
    as_peer(monkeypatch, client, 1001, "alice")
    return client


def test_installing_an_extension_needs_the_operator_to_trust_its_key(
    tmp_path, surface, operator
):
    root, _, key_fp = _bundle(tmp_path)
    body = {"files": _files(root)}

    refused = operator.post("/admin/extensions", json=body)
    assert refused.status_code == 409
    assert refused.json()["error"] == "untrusted_key"
    assert refused.json()["fingerprint"] == key_fp
    assert surface.services.registry.catalog.extension("security") is None

    accepted = operator.post("/admin/extensions", json={**body, "trust": key_fp})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["extension"]["id"] == "security"
    assert accepted.json()["extension"]["toolkits"] == ["security_net", "security_web"]
    assert surface.services.registry.catalog.extension("security") is not None
    assert surface.audit.rows[-1].action == "extension.installed"


def test_the_admin_page_installs_an_uploaded_archive_and_trusts_its_key(
    tmp_path, surface, operator
):
    root, _, key_fp = _bundle(tmp_path)
    archive = _archive(root, wrap="security-0.1.0")

    refused = operator.post("/admin/extensions", json={"archive": archive})
    assert refused.status_code == 409
    body = refused.json()
    assert body["error"] == "untrusted_key"
    assert body["fingerprint"] == key_fp
    assert body["extension"]["title"] == "Security"
    assert body["extension"]["version"] == "0.1.0"

    accepted = operator.post("/admin/extensions", json={"archive": archive, "trust": key_fp})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["extension"]["id"] == "security"
    assert accepted.json()["extension"]["toolkits"] == ["security_net", "security_web"]
    assert surface.services.registry.catalog.extension("security") is not None


def test_an_archive_upload_is_not_combined_with_a_file_map(tmp_path, surface, operator):
    root, _, key_fp = _bundle(tmp_path)
    body = {"files": _files(root), "archive": _archive(root), "trust": key_fp}
    response = operator.post("/admin/extensions", json=body)
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"


def test_extracting_an_archive_refuses_a_traversal(tmp_path):
    bad = io.BytesIO()
    with tarfile.open(fileobj=bad, mode="w:gz") as archive:
        info = tarfile.TarInfo("../escape")
        info.size = 1
        archive.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(ExtensionError, match="unsafe path"):
        extract_bundle(tmp_path / "out", bad.getvalue())
    assert not (tmp_path / "escape").exists()


def _read_only(root: Path) -> None:
    """Make a copied bundle mimic a Nix store path (0555 dirs, 0444 files)."""

    for path in sorted(root.rglob("*"), reverse=True):
        mode = path.stat().st_mode & 0o777
        path.chmod(0o555 if path.is_dir() else (mode & 0o111) | 0o444)


def _catalog_of(tmp_path: Path, root: Path) -> Path:
    catalog = tmp_path / "catalog"
    catalog.mkdir(exist_ok=True)
    shutil.copytree(root, catalog / root.name)
    _read_only(catalog / root.name)
    return catalog


def test_the_release_catalog_is_offered_and_installs_in_one_step(tmp_path, surface, operator):
    root, _, key_fp = _bundle(tmp_path)
    catalog = _catalog_of(tmp_path, root)
    surface.services.settings = replace(
        surface.services.settings, extension_catalog_dir=catalog
    )

    listed = operator.get("/admin/extensions").json()
    assert listed["extensions"] == []
    assert [item["id"] for item in listed["available"]] == ["security"]
    offered = listed["available"][0]
    assert offered["title"] == "Security"
    assert offered["toolkits"] == ["security_net", "security_web"]
    assert offered["tools"] == ["net_scan", "vuln_scan"]
    assert offered["fingerprint"] == key_fp
    assert surface.services.registry.catalog.extension("security") is None

    installed = operator.post("/admin/extensions", json={"catalog": "security"})
    assert installed.status_code == 200, installed.text
    assert installed.json()["extension"]["id"] == "security"
    assert installed.json()["extension"]["toolkits"] == ["security_net", "security_web"]
    assert surface.services.registry.catalog.extension("security") is not None
    assert key_fp in read_trusted_keys(surface.services.settings.extension_keys_path)

    after = operator.get("/admin/extensions").json()
    assert [item["id"] for item in after["extensions"]] == ["security"]
    assert after["available"] == []
    assert surface.audit.rows[-1].action == "extension.installed"


def test_a_read_only_catalog_install_is_replaceable_and_removable(tmp_path, surface, operator):
    root, _, _fingerprint = _bundle(tmp_path)
    catalog = _catalog_of(tmp_path, root)
    surface.services.settings = replace(
        surface.services.settings, extension_catalog_dir=catalog
    )
    installed = operator.post("/admin/extensions", json={"catalog": "security"})
    assert installed.status_code == 200, installed.text
    installed_root = surface.services.settings.extensions_dir / "security"
    assert (installed_root / "extension.toml").stat().st_mode & 0o200
    assert (
        operator.put("/admin/toolkits/security_net", json={"enabled": True}).status_code == 200
    )
    assert operator.delete("/admin/extensions/security").status_code == 409
    assert (
        operator.put("/admin/toolkits/security_net", json={"enabled": False}).status_code == 200
    )
    removed = operator.delete("/admin/extensions/security")
    assert removed.status_code == 200, removed.text
    assert not installed_root.exists()


def test_a_read_only_leftover_install_is_cleaned_up(tmp_path):
    leftover = tmp_path / ".install-old"
    (leftover / "nested").mkdir(parents=True)
    (leftover / "nested" / "file").write_text("x", encoding="utf-8")
    _read_only(leftover)
    cleanup_installs(tmp_path)
    assert not leftover.exists()


def test_an_unknown_or_broken_catalog_entry_is_not_offered(tmp_path, surface, operator):
    root, _, _fp = _bundle(tmp_path)
    catalog = _catalog_of(tmp_path, root)
    _make_writable(catalog / "security")
    (catalog / "security" / "toolkits" / "security_web.toml").write_text(
        "broken = true\n", encoding="utf-8"
    )
    surface.services.settings = replace(
        surface.services.settings, extension_catalog_dir=catalog
    )

    listed = operator.get("/admin/extensions").json()
    assert listed["available"] == []
    refused = operator.post("/admin/extensions", json={"catalog": "security"})
    assert refused.status_code == 404
    assert refused.json()["error"] == "unknown_extension"
    refused_id = operator.post("/admin/extensions", json={"catalog": "../etc"})
    assert refused_id.status_code == 400
    assert refused_id.json()["error"] == "invalid_request"


def test_enabling_the_toolkit_makes_its_tool_available(tmp_path, surface, operator):
    root, _, key_fp = _bundle(tmp_path)
    body = {"files": _files(root), "trust": key_fp}
    assert operator.post("/admin/extensions", json=body).status_code == 200

    response = operator.put("/admin/toolkits/security_net", json={"enabled": True})
    assert response.status_code == 200, response.text
    assert surface.services.baseline["toolkits"] == ["security_net"]
    assert surface.services.registry.get("net_scan") is not None
    assert surface.services.registry.get("vuln_scan") is None


def test_an_account_is_offered_only_enabled_and_granted_extensions(
    tmp_path, surface, client, operator
):
    root, _, key_fp = _bundle(tmp_path)
    body = {"files": _files(root), "trust": key_fp}
    assert operator.post("/admin/extensions", json=body).status_code == 200
    assert (
        operator.put("/admin/toolkits/security_net", json={"enabled": True}).status_code == 200
    )

    surface.services.baseline["defaults"]["tools"].append("net_scan")
    surface.store_baseline()
    authenticate(surface, client)

    offered = client.get("/api/extensions").json()["extensions"]
    assert [item["id"] for item in offered] == ["security"]
    assert offered[0]["toolkits"] == ["security_net"]
    assert offered[0]["workspace"]["title"] == "Security"
    assert offered[0]["workspace"]["renderer"] == "reports"

    tools = client.get("/api/tools").json()
    net = {item["id"]: item for item in tools["toolkits"]}["security_net"]
    assert net["extension"] == "security"


def test_removing_an_enabled_extension_is_refused_until_its_toolkit_is_off(
    tmp_path, surface, operator
):
    root, _, key_fp = _bundle(tmp_path)
    body = {"files": _files(root), "trust": key_fp}
    assert operator.post("/admin/extensions", json=body).status_code == 200
    assert (
        operator.put("/admin/toolkits/security_net", json={"enabled": True}).status_code == 200
    )

    refused = operator.delete("/admin/extensions/security")
    assert refused.status_code == 409
    assert refused.json()["error"] == "toolkit_enabled"

    assert (
        operator.put("/admin/toolkits/security_net", json={"enabled": False}).status_code == 200
    )
    removed = operator.delete("/admin/extensions/security")
    assert removed.status_code == 200
    assert surface.services.registry.catalog.extension("security") is None
    assert surface.audit.rows[-1].action == "extension.removed"


def test_only_an_operator_installs_an_extension(tmp_path, surface, client, monkeypatch):
    root, _, key_fp = _bundle(tmp_path)
    as_peer(monkeypatch, client, 1001, "bob")
    response = client.post("/admin/extensions", json={"files": _files(root), "trust": key_fp})
    assert response.status_code == 403
    assert surface.services.registry.catalog.extension("security") is None


def test_untrusted_console_and_admin_share_the_same_route_shape():
    """A guard against a route existing only on one surface (D9)."""

    from neuman_server.composition.adminapi import admin_routes

    paths = {route.path for route in admin_routes()}
    assert "/admin/extensions" in paths
    assert "/admin/extensions/{extension}" in paths


def test_an_extension_tool_outside_a_toolkit_is_refused(tmp_path):
    """Otherwise it would load as built in and be present with every toolkit off."""

    root, key, _ = _bundle(tmp_path)
    (root / "toolkits" / "security_web.toml").unlink()
    _sign(root, key)
    extensions = tmp_path / "extensions"
    extensions.mkdir()
    shutil.copytree(root, extensions / "security")

    registry = load_registry(ROOT / "tools", extensions)

    assert registry.extensions() == ()
    assert registry.get("vuln_scan") is None
