"""Client extensions: verification, install, trust, tool host and local API (D150)."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import shutil
import tarfile
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from neuman_client import extensions as store
from neuman_client.extensions import (
    ExtensionError,
    UntrustedKey,
    bundle_digest,
    install_archive,
    install_from_dir,
    list_installed,
    load_extension,
    read_data,
    read_manifest,
    remove_installed,
    sign_payload,
)
from neuman_client.session import Session
from neuman_client.tools import MissingProgram, ToolHost
from neuman_client.ui import UiServer

REPO = Path(__file__).resolve().parents[2]
SECURITY = REPO / "extensions" / "security"
TOKEN = "a" * 32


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


def _signed_bundle(tmp_path: Path) -> tuple[Path, str]:
    root = tmp_path / "security"
    shutil.copytree(SECURITY, root)
    _make_writable(root)
    key, public = _key()
    document = read_manifest(root)
    section = document["extension"]
    payload = sign_payload(str(section["id"]), str(section["version"]), bundle_digest(root))
    (root / "extension.sig").write_text(
        json.dumps(
            {
                "algorithm": "ed25519",
                "public_key": public,
                "signature": base64.b64encode(key.sign(payload)).decode("ascii"),
            }
        ),
        encoding="utf-8",
    )
    return root, store.fingerprint(public)


def _archive(root: Path) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path in sorted(root.rglob("*")):
            archive.add(path, arcname=path.relative_to(root).as_posix(), recursive=False)
    return buffer.getvalue()


def test_installing_needs_the_person_to_trust_the_key(tmp_path):
    root, key_fp = _signed_bundle(tmp_path)
    state = tmp_path / "state"

    with pytest.raises(UntrustedKey) as refused:
        install_from_dir(state, root)
    assert refused.value.fingerprint == key_fp
    assert list_installed(state) == []

    installed = install_from_dir(state, root, trust=key_fp)
    assert installed.id == "security"
    assert installed.fingerprint == key_fp
    assert [item.id for item in list_installed(state)] == ["security"]
    assert store.read_trusted_keys(state) == {key_fp: installed.public_key}
    assert (state / "extensions" / "security" / "extension.sig").is_file()


def test_a_pinned_key_installs_without_the_fingerprint(tmp_path, monkeypatch):
    root, _key_fp = _signed_bundle(tmp_path)
    record = json.loads((root / "extension.sig").read_text())
    monkeypatch.setenv(store.PINNED_KEY_ENV, record["public_key"])
    installed = install_from_dir(tmp_path / "state", root)
    assert installed.id == "security"


def test_a_tampered_bundle_is_refused(tmp_path):
    root, _key_fp = _signed_bundle(tmp_path)
    path = root / "bin" / "net_scan"
    path.write_text(path.read_text() + "\nprint('x')\n", encoding="utf-8")
    with pytest.raises(ExtensionError, match="signature does not match"):
        load_extension(root)


def test_an_archive_installs_and_a_traversal_is_refused(tmp_path):
    root, key_fp = _signed_bundle(tmp_path)
    installed = install_archive(tmp_path / "state", _archive(root), trust=key_fp)
    assert installed.id == "security"

    bad = io.BytesIO()
    with tarfile.open(fileobj=bad, mode="w:gz") as archive:
        info = tarfile.TarInfo("../escape")
        info.size = 1
        archive.addfile(info, io.BytesIO(b"x"))
    with pytest.raises(ExtensionError, match="unsafe path"):
        install_archive(tmp_path / "state2", bad.getvalue())


def test_remove_removes_the_bundle_and_its_data(tmp_path):
    root, key_fp = _signed_bundle(tmp_path)
    state = tmp_path / "state"
    install_from_dir(state, root, trust=key_fp)
    data = store.data_dir(state, "security")
    data.mkdir(parents=True, exist_ok=True)
    (data / "net-scan.md").write_text("# scan\n", encoding="utf-8")

    remove_installed(state, "security")
    assert list_installed(state) == []
    assert not data.exists()


def test_the_tool_host_loads_extension_tools_and_their_data_directory(tmp_path, monkeypatch):
    root, key_fp = _signed_bundle(tmp_path)
    state = tmp_path / "state"
    install_from_dir(state, root, trust=key_fp)

    host = ToolHost(
        manifests_dir=REPO / "tools",
        bin_dir=REPO / "tools" / "bin",
        extensions_dir=state / "extensions",
    )

    assert "net_scan" in host.names() and "vuln_scan" in host.names()
    assert (
        host.tool_digests()["net_scan"]
        == hashlib.sha256(
            (root / "tools" / "net_scan" / "manifest.toml").read_bytes()
        ).hexdigest()
    )
    command = host.command("net_scan", {"targets": ["127.0.0.1"]}, dispatch_id="d1")
    assert command is not None
    assert command.argv[0].endswith("/extensions/security/bin/net_scan")
    assert command.env is not None
    assert command.env["NEUMAN_EXTENSION_DATA_DIR"] == str(
        state / "extensions-data" / "security"
    )

    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    monkeypatch.setenv("PATH", str(empty_bin))
    with pytest.raises(MissingProgram, match="Nmap"):
        host.host_for("net_scan")


def test_panel_data_reads_only_text_and_newest_first(tmp_path):
    state = tmp_path / "state"
    data = store.data_dir(state, "security")
    data.mkdir(parents=True, exist_ok=True)
    (data / "old.md").write_text("# old\n", encoding="utf-8")
    (data / "new.md").write_text("# new\n", encoding="utf-8")
    (data / ".hidden").write_text("secret", encoding="utf-8")
    (data / "binary.bin").write_bytes(b"\xff\xfe")

    files = read_data(state, "security")
    names = [entry["name"] for entry in files]
    assert names[0] == "new.md"
    assert set(names) >= {"new.md", "old.md"}
    assert ".hidden" not in names and "binary.bin" not in names


# -- the local API ------------------------------------------------------------


def _get(ui: UiServer, path: str, *, cookie: str | None = None) -> tuple[int, bytes]:
    request = Request(f"http://127.0.0.1:{ui.port}{path}")
    if cookie:
        request.add_header("Cookie", cookie)
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()


async def test_the_local_api_lists_installed_extensions_and_their_reports(tmp_path):
    root, key_fp = _signed_bundle(tmp_path)
    state = tmp_path / "state"
    install_from_dir(state, root, trust=key_fp)
    data = store.data_dir(state, "security")
    data.mkdir(parents=True, exist_ok=True)
    (data / "net-scan.md").write_text("# Network scan\n", encoding="utf-8")

    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<h1>neuman</h1>", encoding="utf-8")
    server = UiServer(
        web_root=web,
        server_url="",
        session=Session(tmp_path / "session.json"),
        token=TOKEN,
        port=0,
        extensions_dir=store.extensions_dir(state),
    )
    await server.start()
    try:
        cookie = f"neuman_client={TOKEN}"
        status, body = await asyncio.to_thread(
            _get, server, "/api/local/extensions", cookie=cookie
        )
        assert status == 200
        installed = json.loads(body)["installed"]
        assert [item["id"] for item in installed] == ["security"]
        assert installed[0]["workspace"]["title"] == "Security"

        status, body = await asyncio.to_thread(
            _get, server, "/api/local/extensions/security/data", cookie=cookie
        )
        assert status == 200
        files = json.loads(body)["files"]
        assert files[0]["name"] == "net-scan.md"
        assert files[0]["media_type"] == "text/markdown"

        status, _body = await asyncio.to_thread(
            _get, server, "/api/local/extensions/nope/data", cookie=cookie
        )
        assert status == 404
    finally:
        await server.stop()


def _post(ui: UiServer, path: str, body: dict, *, cookie: str) -> tuple[int, bytes]:
    request = Request(
        f"http://127.0.0.1:{ui.port}{path}",
        data=json.dumps(body).encode("utf-8"),
        method="POST",
    )
    request.add_header("Cookie", cookie)
    request.add_header("Content-Type", "application/json")
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()


async def test_the_client_catalog_installs_from_one_button_without_a_url(tmp_path):
    """The release's bundle is offered by the client itself (D153).

    An extension installed on the server still has to exist on the computer
    that runs its tools. The client ships the same read-only catalog, reports
    it as `available`, and installs a copy when the person presses Install; no
    terminal command or source URL is involved.
    """

    root, key_fp = _signed_bundle(tmp_path)
    catalog = tmp_path / "catalog"
    catalog.mkdir()
    shutil.copytree(root, catalog / "security")
    state = tmp_path / "state"
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<h1>neuman</h1>", encoding="utf-8")
    changed = []
    server = UiServer(
        web_root=web,
        server_url="",
        session=Session(tmp_path / "session.json"),
        token=TOKEN,
        port=0,
        extensions_dir=store.extensions_dir(state),
        extension_catalog_dir=catalog,
        extensions_changed=lambda: changed.append(True),
    )
    await server.start()
    try:
        cookie = f"neuman_client={TOKEN}"
        status, body = await asyncio.to_thread(
            _get, server, "/api/local/extensions", cookie=cookie
        )
        assert status == 200
        listed = json.loads(body)
        assert listed["installed"] == []
        assert [item["id"] for item in listed["available"]] == ["security"]

        status, body = await asyncio.to_thread(
            _post,
            server,
            "/api/local/extensions/install",
            {"catalog": "security"},
            cookie=cookie,
        )
        assert status == 200, body.decode("utf-8")
        assert json.loads(body)["extension"]["id"] == "security"
        assert changed == [True]
        assert key_fp in store.read_trusted_keys(state)

        status, body = await asyncio.to_thread(
            _get, server, "/api/local/extensions", cookie=cookie
        )
        listed = json.loads(body)
        assert [item["id"] for item in listed["installed"]] == ["security"]
        assert listed["available"] == []

        status, _body = await asyncio.to_thread(
            _post,
            server,
            "/api/local/extensions/install",
            {"catalog": "nope"},
            cookie=cookie,
        )
        assert status == 404
    finally:
        await server.stop()


async def test_the_local_api_installs_an_archive_after_trust(tmp_path):
    """Install from file is the same trust flow as a source URL (D150, D157)."""

    root, key_fp = _signed_bundle(tmp_path)
    state = tmp_path / "state"
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<h1>neuman</h1>", encoding="utf-8")
    changed = []
    server = UiServer(
        web_root=web,
        server_url="",
        session=Session(tmp_path / "session.json"),
        token=TOKEN,
        port=0,
        extensions_dir=store.extensions_dir(state),
        extensions_changed=lambda: changed.append(True),
    )
    await server.start()
    try:
        cookie = f"neuman_client={TOKEN}"
        archive = base64.b64encode(_archive(root)).decode("ascii")
        status, body = await asyncio.to_thread(
            _post, server, "/api/local/extensions/install", {"archive": archive}, cookie=cookie
        )
        assert status == 409, body.decode("utf-8")
        refused = json.loads(body)
        assert refused["error"] == "untrusted_key"
        assert refused["fingerprint"] == key_fp

        status, body = await asyncio.to_thread(
            _post,
            server,
            "/api/local/extensions/install",
            {"archive": archive, "trust": key_fp},
            cookie=cookie,
        )
        assert status == 200, body.decode("utf-8")
        assert json.loads(body)["extension"]["id"] == "security"
        assert changed == [True]
    finally:
        await server.stop()


def test_the_page_has_the_workspaces_and_no_extension_code_slot():
    """D151, D157: workspaces are the client's; extensions never ship JS."""

    index = (REPO / "neuman-client" / "web" / "src" / "index.html").read_text()
    extensions = (REPO / "neuman-client" / "web" / "src" / "extensions.js").read_text()
    security = (REPO / "neuman-client" / "web" / "src" / "security.js").read_text()

    for marker in (
        'id="chat-link"',
        'id="tasks-link"',
        'id="admin-link"',
        'id="extensions-link"',
        'id="admin-list"',
        'id="admin-view"',
        'id="extensions-list"',
        'id="extensions-view"',
        'src="workspaces.js"',
        'src="extensions.js"',
        'src="security.js"',
        'src="admin.js"',
    ):
        assert marker in index, f"the workspace shell is missing {marker}"
    assert 'id="panel-view"' not in index, "the old extension panel view is still in the page"
    assert 'id="security-view"' not in index, "Security must be an extension workspace now"
    assert 'id="admin-view"' in index and 'id="admin-list"' in index
    assert "extensionsInstallCatalog" in extensions
    assert "{ catalog: extensionId }" in extensions
    # The workspaces render text only; no extension content goes through
    # innerHTML and nothing creates a script element.
    for script in (extensions, security):
        assert "innerHTML" not in script
        assert 'createElement("script")' not in script

    styles = (REPO / "neuman-client" / "web" / "src" / "neuman.css").read_text()
    rail_rule = next(
        (line for line in styles.splitlines() if "#extensions-link" in line and "{" in line),
        None,
    )
    assert rail_rule and "#tasks-link" in rail_rule and "#admin-link" in rail_rule, (
        "the Extensions rail entry does not share the Tasks and Manage Neuman row style"
    )
    assert "#chat-link" in rail_rule and ".workspace-extension-link" in rail_rule


def test_workspaces_are_the_top_level_ui_unit():
    """Chat, Tasks, Security and Extensions share one rail frame (D157)."""

    shell = (REPO / "neuman-client" / "web" / "src" / "neuman.js").read_text()
    workspaces = (REPO / "neuman-client" / "web" / "src" / "workspaces.js").read_text()
    styles = (REPO / "neuman-client" / "web" / "src" / "workspaces.css").read_text()

    for piece in (
        "const WORKSPACES",
        "function workspaceActivate(",
        "function workspaceSwitch(",
        "function workspaceSyncExtensions(",
        "workspaceRenderers",
        "chat-link",
        "tasks-link",
        "extensions-link",
        "admin-link",
    ):
        assert piece in workspaces, f"the workspace shell is missing {piece}"
    for label in ("Chat", "Tasks", "Extensions", "Manage Neuman"):
        assert f'label: "{label}"' in workspaces
    assert (
        "workspaceSyncExtensions([])"
        in (REPO / "neuman-client" / "web" / "src" / "extensions.js").read_text()
    )
    assert "!entry.installed || !entry.offered" in workspaces
    assert (
        "extensionManageDialog"
        in (REPO / "neuman-client" / "web" / "src" / "admin.js").read_text()
    )
    assert "#sessions .row" not in styles  # the shell does not clone the chat row
    assert "body:not(.workspace-chat)" in styles
    assert "extensionsFilter(event.target.value)" in shell
    assert "workspaceFilter(event.target.value)" in shell
    assert "extensionsNew();" in shell
    assert "workspaceNew()" in shell


def test_extensions_workspace_is_one_library_of_cards():
    """One install button flips to Uninstall; installed cards are tinted (D157)."""

    script = (REPO / "neuman-client" / "web" / "src" / "extensions.js").read_text()
    styles = (REPO / "neuman-client" / "web" / "src" / "extensions.css").read_text()

    for piece in (
        "function extensionsShow(",
        "function extensionsEntries(",
        "function extensionCard(",
        "function extensionsPaint(",
        "icon(extensionIconName(entry.id))",
        "function extensionLogo(",
        "Toolkits",
        "Workspaces",
        "Uninstall",
        "Available",
        "Installed",
        "ext-card.installed",
    ):
        assert piece in script or piece in styles, (
            f"the Extensions workspace is missing {piece}"
        )
    assert (REPO / "neuman-client" / "web" / "src" / "logos" / "blender.png").is_file()
    assert (REPO / "neuman-client" / "web" / "src" / "logos" / "slicer.png").is_file()
    assert "function panelOpen(" not in script
    assert "function extDashboard(" not in script
    assert "function extDetail(" not in script
    assert ".ext-card.installed" in styles
    assert "color-mix(in srgb, var(--accent) 14%, var(--panel))" in styles
    assert ".ext-pill.installed" in styles
    assert "#extensions-view" in styles
    assert "extState.status" in script


def test_the_security_workspace_draws_a_network_health_view():
    """Known scan reports become a dashboard; raw JSON/Markdown stays folded away."""

    script = (REPO / "neuman-client" / "web" / "src" / "security.js").read_text()
    styles = (REPO / "neuman-client" / "web" / "src" / "security.css").read_text()

    assert "workspaceRenderers.reports" in script
    assert "function secDashboard(" in script
    assert 'entry.data.tool === "net_scan"' in script
    assert 'entry.data.tool === "vuln_scan"' in script
    for heading in ("Needs attention", "Devices", "Attack surface", "Scan coverage"):
        assert heading in script, f"the dashboard is missing its {heading} section"
    assert "Raw report files" in script
    assert "renderMarkdown(" in script
    assert "innerHTML" not in script
    for rule in (
        ".workspace-extension-view.wide",
        ".ext-stats",
        ".ext-findings",
        ".ext-dash-grid",
    ):
        assert rule in styles, f"the dashboard has no {rule} rule"


def test_net_scan_runs_nmap_and_writes_the_panel_report(tmp_path):
    import os
    import subprocess
    import sys

    fake = tmp_path / "nmap"
    fake.write_text(
        f"#!{sys.executable}\n"
        "print('''<?xml version=\"1.0\"?><nmaprun><host>"
        '<status state="up"/><address addr="192.0.2.10" addrtype="ipv4"/>'
        '<hostnames><hostname name="host.example"/></hostnames>'
        '<ports><port protocol="tcp" portid="22"><state state="open"/>'
        '<service name="ssh" product="OpenSSH"/></port></ports>'
        "</host></nmaprun>''')\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    data = tmp_path / "data"
    env = {
        **os.environ,
        "PATH": f"{tmp_path}:{os.environ.get('PATH', '')}",
        "NEUMAN_EXTENSION_DATA_DIR": str(data),
    }
    completed = subprocess.run(
        [
            sys.executable,
            str(SECURITY / "bin" / "net_scan"),
            json.dumps({"targets": ["192.0.2.10"], "ports": "22"}),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert completed.returncode == 0, completed.stderr
    result = json.loads(completed.stdout)
    assert result["hosts"][0]["ports"][0]["port"] == 22
    assert (data / "net-scan.json").is_file()
    assert "192.0.2.10" in (data / "net-scan.md").read_text(encoding="utf-8")

    refused = subprocess.run(
        [
            sys.executable,
            str(SECURITY / "bin" / "net_scan"),
            json.dumps({"targets": ["-oN", "x"]}),
        ],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert refused.returncode == 2
    assert "refusing target" in refused.stderr
