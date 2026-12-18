"""The client's command line, at the points where it fails.

`test_ui.py` runs the UI server; `test_daemon.py` runs the daemon. What is left
is what happens when the two cannot start at all — and the one that bites is a
port somebody else already holds, because the module installs a client as a user
service and a person debugging it will run a second copy by hand. A traceback of
store paths answers "why did nothing happen" with silence.
"""

from __future__ import annotations

import asyncio
import http.server
import json
import os
import socket
import subprocess
import threading
from pathlib import Path

import pytest

from neuman_client import cli, doctor
from neuman_client.daemon import RPC_VERSION
from neuman_client.doctor import Check
from neuman_client.platform import service_status_hint


def _web_root(tmp_path: Path) -> Path:
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<title>Neuman</title>", encoding="utf-8")
    return web


def _manifests(tmp_path: Path) -> Path:
    manifests = tmp_path / "manifests"
    tool = manifests / "fs_read"
    tool.mkdir(parents=True)
    (tool / "manifest.toml").write_text(
        '[tool]\nname = "fs_read"\nexec = "fs_read"\nwait_ms = 30000\n',
        encoding="utf-8",
    )
    return manifests


def test_a_busy_ui_port_is_a_message_not_a_traceback(tmp_path, capsys):
    """The failure a second copy hits, and the only sensible answer to it.

    Nothing is wrong when this happens: the service the module installs is
    already serving the UI. So the message has to name the service, because
    "address already in use" from a command the user just typed reads as a bug
    in the command.
    """

    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    holder.listen(1)
    port = holder.getsockname()[1]

    try:
        code = cli.main(
            [
                # A global option, so it comes before the subcommand.
                "--state-dir",
                str(tmp_path / "state"),
                "run",
                "--server",
                "http://127.0.0.1:1",
                "--manifests",
                str(_manifests(tmp_path)),
                "--bin",
                str(tmp_path / "bin"),
                "--web-root",
                str(_web_root(tmp_path)),
                "--ui-port",
                str(port),
            ]
        )
    finally:
        holder.close()

    assert code == 1
    err = capsys.readouterr().err
    assert "address already in use" in err, err
    assert service_status_hint() in err, err
    assert "Traceback" not in err, err


def test_ui_url_is_written_only_after_the_ui_binds(tmp_path, monkeypatch):
    """The browser reads this file to decide where to open; a stale URL is a dead page.

    The file used to be written before the port was bound and left behind when
    the client stopped, so a restart's browser could open a URL nothing answered
    and never complete the token bootstrap (N183). The client now removes the
    stale file and writes the new one after the bind.
    """

    state = tmp_path / "state"
    state.mkdir()
    (state / "ui-url").write_text("http://127.0.0.1:1/?token=stale", encoding="utf-8")

    seen: list[str] = []

    class _Stop(Exception):
        pass

    class _Daemon:
        def __init__(self, **_kwargs) -> None:
            from neuman_client import __version__
            from neuman_client.link import Link

            # The UI server reads the daemon's own link state; this fake has no
            # socket, so its link says nothing rather than something untrue.
            self.link = Link(client_release=__version__, client_rpc=1)

        def retry(self) -> None:
            pass

        def reload_extensions(self) -> None:
            pass

        async def watch_build(self, _restart, **_kwargs) -> None:
            # Only a package installed under the process makes this finish.
            await asyncio.Event().wait()

        async def run(self) -> None:
            # The UI is bound and the file is written before the daemon starts,
            # so by now it must name the bound UI rather than the stale URL.
            seen.append((state / "ui-url").read_text(encoding="utf-8").strip())
            raise _Stop

    monkeypatch.setattr(cli, "ClientDaemon", _Daemon)

    with pytest.raises(_Stop):
        cli.main(
            [
                "--state-dir",
                str(state),
                "run",
                "--server",
                "http://127.0.0.1:1",
                "--manifests",
                str(_manifests(tmp_path)),
                "--bin",
                str(tmp_path / "bin"),
                "--web-root",
                str(_web_root(tmp_path)),
                "--ui-port",
                "0",
            ]
        )

    assert seen, "the daemon never ran"
    url = seen[0]
    assert url != "http://127.0.0.1:1/?token=stale"
    assert url.startswith("http://127.0.0.1:")
    assert "?token=" in url


def test_a_client_with_no_address_serves_the_login_card(tmp_path, monkeypatch):
    """A `.pkg` install starts without an appliance; the UI is where it gets one (D114)."""

    state = tmp_path / "state"
    state.mkdir()
    seen: list[tuple[str, ...]] = []

    class _Stop(Exception):
        pass

    class _Daemon:
        def __init__(self, **kwargs) -> None:
            from neuman_client import __version__
            from neuman_client.link import Link

            self.link = Link(client_release=__version__, client_rpc=1)

        def retry(self) -> None:
            pass

        def reload_extensions(self) -> None:
            pass

        async def watch_build(self, _restart, **_kwargs) -> None:
            await asyncio.Event().wait()

        async def run(self) -> None:
            seen.append(("ran",))
            raise _Stop

    monkeypatch.setattr(cli, "ClientDaemon", _Daemon)

    with pytest.raises(_Stop):
        cli.main(
            [
                "--state-dir",
                str(state),
                "run",
                "--manifests",
                str(_manifests(tmp_path)),
                "--bin",
                str(tmp_path / "bin"),
                "--web-root",
                str(_web_root(tmp_path)),
                "--ui-port",
                "0",
            ]
        )

    assert seen == [("ran",)], "the daemon should wait for a login, not exit"
    assert (state / "ui-url").read_text(encoding="utf-8").startswith("http://127.0.0.1:")


def test_a_headless_client_with_no_address_is_a_sentence(tmp_path, capsys):
    """No window means no login card, so a headless install still needs one."""

    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "run",
            "--no-ui",
            "--manifests",
            str(_manifests(tmp_path)),
            "--bin",
            str(tmp_path / "bin"),
        ]
    )

    assert code == 2
    assert "no --server" in capsys.readouterr().err


def test_a_headless_client_with_no_session_says_what_to_run(tmp_path, capsys):
    """A headless client has no login card, so waiting for one is a dead unit."""

    code = cli.main(
        [
            "--state-dir",
            str(tmp_path / "state"),
            "run",
            "--no-ui",
            "--server",
            "https://neuman.example.com",
            "--manifests",
            str(_manifests(tmp_path)),
            "--bin",
            str(tmp_path / "bin"),
        ]
    )

    assert code == 2
    error = capsys.readouterr().err
    assert "no stored session" in error and "neuman-client login" in error, error


def test_plain_http_is_loopback_only():
    """The rule that makes the cookie's `Secure` attribute mean something.

    A browser refuses to send a `Secure` cookie over http; a daemon has no such
    notion and would send it, and the password before it. So the client decides:
    loopback is not a network, and anything else is https or nothing.
    """

    assert cli._secure_scheme("https://core.example:8443") is None
    assert cli._secure_scheme("http://127.0.0.1:8443") is None
    assert cli._secure_scheme("http://localhost:8443") is None
    assert cli._secure_scheme("http://[::1]:8443") is None

    for unsafe in ("http://core.example:8443", "core.example:8443", "http://10.0.0.5"):
        reason = cli._secure_scheme(unsafe)
        assert reason and "https" in reason, (unsafe, reason)


def test_login_refuses_to_send_a_password_in_clear(tmp_path, capsys):
    code = cli.main(
        [
            "--state-dir",
            str(tmp_path),
            "login",
            "--server",
            "http://core.example:8443",
            "--user",
            "alice",
        ]
    )

    assert code == 2
    err = capsys.readouterr().err
    assert "not https" in err, err
    assert not (tmp_path / "session.json").exists(), "nothing was stored"


def _healthy(monkeypatch, tmp_path, *, server: bool = True):
    """Everything except the subject of a test, so the checklist is not the test."""

    monkeypatch.setattr(
        doctor,
        "_ui",
        lambda _state: {
            "url": "http://127.0.0.1:8642/?token=SECRET-TOKEN",
            "host": "127.0.0.1",
            "port": 8642,
            "local": {
                "state": "connected",
                "machine": "nemo",
                "client_rpc": RPC_VERSION,
                "appliance_release": "0.2.0",
                "accepted": [RPC_VERSION],
            },
        },
    )
    if server:
        monkeypatch.setattr(
            doctor,
            "_server_check",
            lambda _state, _server: Check("server", doctor.OK, "https://core.example:8443"),
        )
    monkeypatch.setattr(
        doctor, "_me", lambda _state, _server, _cookie: (200, {"account": "lj"}, "")
    )
    monkeypatch.setattr(
        doctor, "_browse_check", lambda _socket: Check("browse", doctor.OK, "chromium")
    )
    monkeypatch.setattr(doctor, "install_channel", lambda: "nix")


def test_doctor_reports_the_host_without_printing_the_cookie(tmp_path, capsys, monkeypatch):
    """The report a support conversation starts with, minus the secret."""

    (tmp_path / "session.json").write_text(
        json.dumps({"server": "https://core.example:8443", "cookie": "SECRET"}),
        encoding="utf-8",
    )
    _healthy(monkeypatch, tmp_path)

    code = cli.main(["--state-dir", str(tmp_path), "doctor"])

    out = capsys.readouterr().out
    assert code == 0, out
    assert "present (lj)" in out, out
    assert "connected as lj@nemo" in out, out
    assert "SECRET" not in out, "doctor printed the session cookie"


def test_doctor_fails_on_a_profile_the_browser_cannot_open(tmp_path, capsys, monkeypatch):
    """The acceptance check has to fail for the pair, not for each fact (N184).

    A host whose browser and profile were reported side by side as two healthy
    lines, where the browser could never open the profile, is what sent an
    install to a chat instead of to an error message.
    """

    (tmp_path / "session.json").write_text(
        json.dumps({"server": "https://core.example:8443", "cookie": "SECRET"}),
        encoding="utf-8",
    )
    _healthy(monkeypatch, tmp_path)
    monkeypatch.setattr(
        doctor,
        "_browse_check",
        lambda _socket: Check(
            "browse",
            doctor.TODO,
            "the browser cannot open Neuman's profile",
            detail="the profile is snap-confined",
            fix="move the profile",
        ),
    )

    code = cli.main(["--state-dir", str(tmp_path), "doctor"])

    out = capsys.readouterr().out
    assert code == 1, out
    assert "snap-confined" in out, out


def test_doctor_names_the_update_when_the_appliance_is_newer(tmp_path, capsys, monkeypatch):
    """The acceptance check names the command, not the version to look up (D111)."""

    (tmp_path / "session.json").write_text(
        json.dumps({"server": "https://core.example:8443", "cookie": "SECRET"}),
        encoding="utf-8",
    )
    _healthy(monkeypatch, tmp_path, server=False)
    monkeypatch.setattr(doctor, "_dns", lambda _host, _port: (True, ""))
    monkeypatch.setattr(doctor, "_tcp", lambda _host, _port: (True, ""))
    monkeypatch.setattr(
        doctor,
        "_versions",
        lambda _state, _server, verify: (
            200,
            {
                "product": "neuman",
                "release": "0.2.0",
                # One shape ahead of this client. The fixture states a *newer*
                # appliance, so it moves with the client's own shape — a number
                # pinned here would stop testing the refusal the day the client
                # caught up with the fixture.
                "rpc_versions": [RPC_VERSION + 1],
                "minimum_client": {"release": "0.2.0", "rpc": RPC_VERSION + 1},
            },
            "",
        ),
    )
    monkeypatch.setattr(doctor, "update_command", lambda: "sudo apt update && apt install")
    monkeypatch.setattr(doctor, "update_url", lambda: "")

    code = cli.main(["--state-dir", str(tmp_path), "doctor"])

    out = capsys.readouterr().out
    assert code == 1, out
    assert "appliance is newer than this client" in out, out
    assert "apt install" in out, out


def test_doctor_json_is_the_same_checks(tmp_path, capsys, monkeypatch):
    (tmp_path / "session.json").write_text(
        json.dumps({"server": "https://core.example:8443", "cookie": "SECRET"}),
        encoding="utf-8",
    )
    _healthy(monkeypatch, tmp_path)

    code = cli.main(["--state-dir", str(tmp_path), "doctor", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert code == 0
    assert payload["role"] == "client"
    assert any(check["id"] == "client" for check in payload["checks"])
    assert "SECRET" not in json.dumps(payload)


def test_login_names_the_account_on_the_core(tmp_path, capsys):
    """The local account is not the login name, so there is no default.

    A workstation account and an appliance account need not be spelled the same
    (D67); asking for the name is what keeps the client from guessing the wrong
    one and storing a session for it.
    """

    with pytest.raises(SystemExit) as caught:
        cli.main(
            [
                "--state-dir",
                str(tmp_path),
                "login",
                "--server",
                "https://core.example:8443",
            ]
        )

    assert caught.value.code == 2
    assert "--user" in capsys.readouterr().err
    assert not (tmp_path / "session.json").exists()


# -- finishing a packaged install -------------------------------------------


def test_a_packaged_login_starts_the_user_units(monkeypatch, tmp_path):
    """A .deb install ends at the login, not with two commands after it.

    postinst is root and cannot enable a person's user units; the login runs as
    the person, so it is the only place the package can finish by itself (D139).
    """

    (tmp_path / "neuman-client.service").write_text("", encoding="utf-8")
    monkeypatch.setattr(cli, "USER_UNITS", tmp_path)
    monkeypatch.setattr(cli, "install_channel", lambda: "deb-repo")
    seen = []

    def fake_run(argv, **_kwargs):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(cli.subprocess, "run", fake_run)

    assert cli._enable_user_units() is True
    assert ["systemctl", "--user", "enable", "--now", "neuman-client.service"] in seen


def test_a_nix_login_does_not_touch_systemd(monkeypatch, tmp_path):
    """home-manager owns those units; a stray enable symlink would fight it."""

    (tmp_path / "neuman-client.service").write_text("", encoding="utf-8")
    monkeypatch.setattr(cli, "USER_UNITS", tmp_path)
    monkeypatch.setattr(cli, "install_channel", lambda: "nix")

    def refuse(*_args, **_kwargs):
        raise AssertionError("a Nix install must not run systemctl")

    monkeypatch.setattr(cli.subprocess, "run", refuse)

    assert cli._enable_user_units() is None


# -- the browser unit's readiness check --------------------------------------


def _ui_server(status: int) -> http.server.ThreadingHTTPServer:
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(status)
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_wait_for_ui_returns_on_the_token_bootstrap(tmp_path):
    """A 303, not merely a file: the browser unit's readiness condition (N183)."""

    server = _ui_server(303)
    try:
        url = f"http://127.0.0.1:{server.server_port}/?token=SECRET"
        (tmp_path / "ui-url").write_text(url, encoding="utf-8")

        assert cli.main(["--state-dir", str(tmp_path), "wait-for-ui", "--timeout", "3"]) == 0
    finally:
        server.shutdown()


def test_wait_for_ui_times_out_without_printing_the_token(tmp_path, capsys):
    """The URL carries the per-install token; a failure must not log it."""

    server = _ui_server(200)
    try:
        url = f"http://127.0.0.1:{server.server_port}/?token=SECRET"
        (tmp_path / "ui-url").write_text(url, encoding="utf-8")
        code = cli.main(
            [
                "--state-dir",
                str(tmp_path),
                "wait-for-ui",
                "--timeout",
                "0.5",
                "--interval",
                "0.1",
            ]
        )
    finally:
        server.shutdown()

    assert code == 1
    error = capsys.readouterr().err
    assert "SECRET" not in error
    assert str(server.server_port) in error


def test_wait_for_ui_says_when_there_is_no_url_yet(tmp_path, capsys):
    code = cli.main(
        ["--state-dir", str(tmp_path), "wait-for-ui", "--timeout", "0.3", "--interval", "0.1"]
    )

    assert code == 1
    assert "no ui-url" in capsys.readouterr().err


def test_a_headless_client_is_running_not_missing(tmp_path, capsys, monkeypatch):
    """D118: an executor with no window is a complete client, not a failure."""

    (tmp_path / "session.json").write_text(
        json.dumps({"server": "https://core.example:8443", "cookie": "SECRET"}),
        encoding="utf-8",
    )
    (tmp_path / "client.json").write_text(
        json.dumps({"pid": os.getpid(), "ui": False, "machine": "dgx"}),
        encoding="utf-8",
    )
    _healthy(monkeypatch, tmp_path)

    code = cli.main(["--state-dir", str(tmp_path), "doctor"])

    out = capsys.readouterr().out
    assert code == 0, out
    assert "running headless" in out, out
    assert "headless; this client serves no UI" in out, out
    assert "not serving its UI" not in out, out


def test_open_ui_says_there_is_no_window_on_a_headless_client(tmp_path):
    (tmp_path / "client.json").write_text(
        json.dumps({"pid": os.getpid(), "ui": False}), encoding="utf-8"
    )

    ok, message = doctor.open_ui(tmp_path, timeout=1)

    assert not ok
    assert "headless" in message


def test_open_ui_opens_the_token_url_not_a_bare_port(tmp_path, monkeypatch):
    """The repair for a tab in the wrong profile: the token must travel."""

    server = _ui_server(303)
    try:
        url = f"http://127.0.0.1:{server.server_port}/?token=SECRET"
        (tmp_path / "ui-url").write_text(url, encoding="utf-8")
        opened: list[str] = []
        monkeypatch.setattr(doctor, "open_url", lambda value: opened.append(value) or True)

        ok, message = doctor.open_ui(tmp_path, timeout=2)

        assert ok, message
        assert opened == [url]
        assert "127.0.0.1" in message
    finally:
        server.shutdown()


def test_browse_check_refuses_a_profile_the_browser_cannot_open(tmp_path, monkeypatch):
    """N184: the browser and the profile are one check, not two healthy lines."""

    monkeypatch.setattr(doctor, "find_chromium", lambda: "/snap/bin/chromium")
    monkeypatch.setattr(
        doctor, "browser_profile_dir", lambda _browser=None: tmp_path / "browser"
    )
    monkeypatch.setattr(
        doctor, "browser_profile_refusal", lambda _browser, _profile: "snap-confined"
    )

    check = doctor._browse_check(tmp_path / "browse.sock")

    assert check.status == doctor.TODO
    assert "snap-confined" in check.detail


def test_doctor_sends_a_newer_client_to_the_appliance_admin(tmp_path, capsys, monkeypatch):
    """A client ahead of the appliance cannot fix itself; say whose move it is."""

    (tmp_path / "session.json").write_text(
        json.dumps({"server": "https://core.example:8443", "cookie": "SECRET"}),
        encoding="utf-8",
    )
    _healthy(monkeypatch, tmp_path, server=False)
    monkeypatch.setattr(doctor, "_dns", lambda _host, _port: (True, ""))
    monkeypatch.setattr(doctor, "_tcp", lambda _host, _port: (True, ""))
    monkeypatch.setattr(
        doctor,
        "_versions",
        lambda _state, _server, verify: (
            200,
            {
                "product": "neuman",
                "release": "0.1.0",
                "rpc_versions": [RPC_VERSION - 1],
                "minimum_client": {"release": "0.1.0", "rpc": RPC_VERSION - 1},
            },
            "",
        ),
    )

    code = cli.main(["--state-dir", str(tmp_path), "doctor"])

    out = capsys.readouterr().out
    assert code == 1, out
    assert "this client is newer than the appliance" in out, out
    assert "ask whoever administers" in out, out


def test_doctor_refuses_a_remote_address_over_plain_http(tmp_path):
    """The password crosses first; a doctor must not call this reachable."""

    check = doctor._server_check(tmp_path, "http://core.example:8443")

    assert check.status == doctor.ERROR
    assert "not safe to send a password" in check.summary


def test_doctor_tests_the_token_bootstrap_and_the_local_route(tmp_path):
    """N183: static files are not evidence; the 303 and `/api/local` are."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path.startswith("/api/local"):
                body = json.dumps({"state": "connected", "machine": "nemo"}).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(303)
            self.send_header("location", "/")
            self.end_headers()

        def log_message(self, *_args: object) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{server.server_port}/?token=TOKEN"
        (tmp_path / "ui-url").write_text(url, encoding="utf-8")
        (tmp_path / "ui-token").write_text("TOKEN", encoding="utf-8")

        state = doctor._ui(tmp_path)

        assert state["local"]["state"] == "connected", state
        # The URL carries the token because that is what a browser opens; the
        # doctor's *output* never includes it (the checks only name the host).
        assert "TOKEN" not in doctor.render(doctor.checks(tmp_path))
    finally:
        server.shutdown()
