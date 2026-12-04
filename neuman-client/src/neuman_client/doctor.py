"""What this computer can and cannot do, as a checklist rather than a dump.

`neuman-client doctor` used to print facts. A support conversation could read
them, but a person could not tell which fact was the failure. This module turns
the same facts into checks with a status, the sentence that explains it, and
the command that fixes it:

    ok       verified now
    todo     not set up yet; `fix` names the command
    warn     working, but fragile or incomplete
    error    broken now
    info     a valid choice, or a fact that is not a problem
    cannot   this process cannot see it; `fix` names what can

The vocabulary is shared with `neuman-admin doctor` (D136) so the two ends of
one connection describe themselves the same way. The checks are deliberately
cheap: nothing here opens a second dispatch socket, and no secret is printed.
The session cookie, the UI token and the certificate are used, never shown.

**The link is the one fact the core cannot answer.** A client the core refused
and a client that never started are both "no client" from the server's side, so
the answer comes from `GET /api/local`, served by the client's own UI process
(D111). When that process is down, this says so and the rest of the checks are
still useful.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlsplit

from . import __version__
from .build import installed_build_id, running_build_id
from .link import install_channel, update_command, update_url
from .platform import (
    browse_socket,
    browser_is_confined,
    browser_profile_dir,
    browser_profile_refusal,
    find_chromium,
    open_url,
    service_status_hint,
    tcc_status,
)
from .session import COOKIE, Session
from .trust import CA_FILE

__all__ = [
    "CANNOT",
    "ERROR",
    "INFO",
    "OK",
    "TODO",
    "WARN",
    "Check",
    "checks",
    "failed",
    "open_ui",
    "render",
    "to_json",
]

OK = "ok"
TODO = "todo"
WARN = "warn"
ERROR = "error"
INFO = "info"
CANNOT = "cannot"

_FAILING = {TODO, ERROR}
# The order a reader scans: the things that stop work come first.
_ORDER = {ERROR: 0, TODO: 1, WARN: 2, CANNOT: 3, OK: 4, INFO: 5}


@dataclass(slots=True)
class Check:
    """One line of the checklist, and the command that changes it."""

    id: str
    status: str
    summary: str
    detail: str = ""
    fix: str = ""

    def to_json(self) -> dict[str, str]:
        return {
            "id": self.id,
            "status": self.status,
            "summary": self.summary,
            "detail": self.detail,
            "fix": self.fix,
        }


def failed(checks: list[Check], *, strict: bool = False) -> bool:
    """Whether the checklist should exit non-zero.

    A warning is not a failure unless `strict` asks for it: a missing backup on
    a server is worth saying, and an appliance with no backup still works.
    `todo` and `error` are the two that stop the thing the person asked for.
    """

    for check in checks:
        if check.status in _FAILING or (strict and check.status == WARN):
            return True
    return False


# -- server probing -----------------------------------------------------------


def _certificate_context(state: Path) -> ssl.SSLContext:
    """The context this client should verify with.

    `SSL_CERT_FILE` is how the packaged launcher names a bundle. The fallback
    is the `ca.pem` the login card writes after a person presses Trust (D115),
    so `doctor` checks the same store the login does rather than the OpenSSL
    default that made a trusted appliance look untrusted.
    """

    context = ssl.create_default_context()
    if os.environ.get("SSL_CERT_FILE"):
        return context
    bundle = state / CA_FILE
    if bundle.is_file():
        try:
            return ssl.create_default_context(cafile=str(bundle))
        except (OSError, ssl.SSLError):
            return context
    return context


def _request(
    server: str,
    path: str,
    *,
    context: ssl.SSLContext | None = None,
    cookie: str | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, Any] | None, str]:
    """A small GET, with the body parsed when it is JSON.

    Returns `(status, payload, error)`. A connection that never answered is
    status 0 with the reason; an HTTP error is its status with the body, so the
    caller can say "401" rather than "not reachable".
    """

    parts = urlsplit(server)
    host = parts.hostname
    if not host:
        return 0, None, "the address has no host"
    port = parts.port or (443 if parts.scheme == "https" else 80)
    target = f"{parts.path.rstrip('/')}/{path.lstrip('/')}" if parts.path else path
    headers = {"Accept": "application/json"}
    if cookie:
        headers["Cookie"] = f"{COOKIE}={cookie}"

    try:
        if parts.scheme == "https":
            connection: http.client.HTTPConnection = http.client.HTTPSConnection(
                host, port, timeout=timeout, context=context or ssl.create_default_context()
            )
        else:
            connection = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            connection.request("GET", target, headers=headers)
            response = connection.getresponse()
            body = response.read()
            status = response.status
        finally:
            connection.close()
    except ssl.SSLCertVerificationError as error:
        return 0, None, f"certificate not trusted: {error.verify_message or error}"
    except (OSError, ssl.SSLError, http.client.HTTPException) as error:
        return 0, None, str(error) or error.__class__.__name__

    try:
        payload = json.loads(body) if body else None
    except ValueError:
        payload = None
    return status, payload if isinstance(payload, dict) else None, ""


def _unverified_context() -> ssl.SSLContext:
    """The display-only context: fetch the version, trust nothing it says."""

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def _versions(
    state: Path, server: str, *, verify: bool
) -> tuple[int, dict[str, Any] | None, str]:
    context = _certificate_context(state) if verify else _unverified_context()
    return _request(server, "/versions", context=context)


def _me(state: Path, server: str, cookie: str) -> tuple[int, dict[str, Any] | None, str]:
    return _request(server, "/api/me", context=_certificate_context(state), cookie=cookie)


def _dns(host: str, port: int) -> tuple[bool, str]:
    try:
        socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        return False, str(error) or error.__class__.__name__
    return True, ""


def _tcp(host: str, port: int) -> tuple[bool, str]:
    try:
        with socket.create_connection((host, port), timeout=3.0):
            return True, ""
    except OSError as error:
        return False, str(error) or error.__class__.__name__


def _server_check(state: Path, server: str | None) -> Check:
    if not server:
        return Check(
            "server",
            TODO,
            "no appliance address yet",
            fix="neuman-client login --server https://appliance.example:8443 --user <account>",
        )

    from .session import normalize_server, secure_scheme

    server = normalize_server(server)
    if unsafe := secure_scheme(server):
        return Check(
            "server",
            ERROR,
            f"{server} is not safe to send a password to",
            detail=unsafe,
            fix="put TLS in front of the appliance, or use a loopback address",
        )

    parts = urlsplit(server)
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    ok, reason = _dns(host, port)
    if not ok:
        return Check(
            "server",
            ERROR,
            f"cannot resolve {host}",
            detail=reason,
            fix="check the address, or the DNS settings on this computer",
        )
    ok, reason = _tcp(host, port)
    if not ok:
        return Check(
            "server",
            ERROR,
            f"nothing is answering at {server}",
            detail=reason,
            fix=("the appliance may be down; `journalctl -u neuman-server` on it says why"),
        )

    status, payload, error = _versions(state, server, verify=True)
    untrusted = False
    if status == 0 and "certificate" in error.lower():
        # The version is still worth reporting when trust is the only problem:
        # the person can compare releases before deciding to press Trust.
        untrusted = True
        status, payload, error = _versions(state, server, verify=False)
    if status == 0:
        return Check(
            "server",
            ERROR,
            f"cannot read {server}/versions",
            detail=error,
            fix="check TLS and the address; `neuman-client doctor` cannot see past it",
        )
    if payload is None or payload.get("product") != "neuman":
        return Check(
            "server",
            ERROR,
            f"{server} does not identify as a Neuman appliance",
            detail=str(payload)[:300],
        )

    release = payload.get("release") or "unknown"
    shapes = payload.get("rpc_versions")
    minimum = payload.get("minimum_client") or {}
    detail = f"speaks {shapes}; accepts clients from {minimum.get('release', 'unknown')}"
    if untrusted:
        return Check(
            "server",
            TODO,
            f"{server} — Neuman {release}, certificate not trusted by this client",
            detail=detail,
            fix=(
                "open the login card and press Trust, or set "
                "programs.neuman-client.caCertificate / ca.pem"
            ),
        )

    from .daemon import RPC_VERSION

    if isinstance(shapes, list) and shapes and RPC_VERSION not in shapes:
        if RPC_VERSION < min(shapes):
            mismatch = "the appliance is newer than this client"
            command = update_command()
            url = update_url()
            fix = f"`{command}`" if command else (url or "install the matching Neuman package")
        else:
            mismatch = "this client is newer than the appliance"
            fix = (
                "ask whoever administers the appliance to update it; "
                "nothing here needs changing"
            )
        return Check(
            "server",
            TODO,
            f"{server} — Neuman {release}, shapes {shapes}",
            detail=f"{detail}; {mismatch}",
            fix=fix,
        )

    return Check(
        "server",
        OK,
        f"{server} — Neuman {release}, shapes {shapes}",
        detail=detail,
    )


# -- the UI process -----------------------------------------------------------


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _alive(pid: int) -> bool:
    """Whether a pid is still this account's process.

    `kill(0)` is the portable existence check: no signal is sent, and a
    `PermissionError` means the pid exists but belongs to someone else, which
    for a stale state file is still not this client.
    """

    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _client_process(state: Path) -> dict[str, Any] | None:
    """The running client's own description of itself, or None.

    `ui-url` only exists when a UI is served, so a headless executor has no
    file to find and would read as "not running" (D118). This file exists for
    both, carries no secret, and its pid separates a crash's leftover from a
    live process.
    """

    try:
        data = json.loads((state / "client.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    pid = data.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool):
        return None
    data["alive"] = _alive(pid)
    return data


def _ui(state: Path) -> dict[str, Any]:
    """What the client's own UI process says, or why it did not answer.

    The token bootstrap is tested exactly as a browser runs it: the token in the
    query must produce a `303`, and the cookie it sets must open `/api/local`.
    That separates "the client is not running" from "the browser opened the
    page in a profile that never saw the token" (N183) — the second is the one
    that reads as a login failure and is not one.
    """

    url = _read(state / "ui-url")
    token = _read(state / "ui-token")
    if not url:
        return {"error": "no ui-url; the client is not serving the UI"}
    parts = urlsplit(url)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 80
    query = parse_qs(parts.query).get("token", [""])[0]
    # The URL is what a browser actually opens; the token file is the fallback
    # for a URL written before the query (or one a launcher stripped).
    token = query or token
    target = f"{parts.path or '/'}?{parts.query}"
    if not parts.query and token:
        target = f"{parts.path or '/'}?token={quote(token)}"

    try:
        connection = http.client.HTTPConnection(host, port, timeout=3.0)
        try:
            connection.request("GET", target)
            response = connection.getresponse()
            bootstrap = response.status
            response.read()
            if bootstrap != 303:
                return {"url": url, "error": f"token bootstrap answered HTTP {bootstrap}"}
            connection.close()
            connection = http.client.HTTPConnection(host, port, timeout=3.0)
            connection.request(
                "GET", "/api/local", headers={"Cookie": f"neuman_client={token}"}
            )
            response = connection.getresponse()
            body = response.read()
            status = response.status
        finally:
            connection.close()
    except (OSError, http.client.HTTPException) as error:
        return {"url": url, "error": str(error) or error.__class__.__name__}

    if status != 200:
        return {"url": url, "error": f"/api/local answered HTTP {status}"}
    try:
        local = json.loads(body)
    except ValueError:
        return {"url": url, "error": "/api/local did not return JSON"}
    return {
        "url": url,
        "host": host,
        "port": port,
        "local": local if isinstance(local, dict) else {},
    }


# -- the browser --------------------------------------------------------------


def _browser_version(browser: str) -> str:
    try:
        completed = subprocess.run(
            [browser, "--version"],
            check=False,
            capture_output=True,
            text=True,
            timeout=3.0,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (completed.stdout or completed.stderr).strip().splitlines()
    return text[0] if text else ""


def _snap_network_bind() -> str:
    """Whether Ubuntu's Chromium snap has the interface its DevTools port needs.

    The snap opens no loopback port until `network-bind` is connected (N184),
    so `browse` starts, looks healthy and can never be reached. `unknown` is a
    real answer: a host with no snap, or a snap too old to answer, must not be
    told it is misconfigured.
    """

    snap = shutil.which("snap")
    if not snap:
        return "unknown"
    try:
        completed = subprocess.run(
            [snap, "connections", "chromium"],
            check=False,
            capture_output=True,
            text=True,
            timeout=5.0,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    if completed.returncode != 0:
        return "unknown"
    for line in completed.stdout.splitlines():
        fields = line.split()
        if len(fields) >= 3 and "chromium:network-bind" in fields[1]:
            return "connected" if fields[2] != "-" else "not connected"
    return "unknown"


def _socket_answers(path: Path) -> bool:
    """Whether the browse bridge is accepting connections, not just a path."""

    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(1.0)
        try:
            probe.connect(os.fspath(path))
        except OSError:
            return False
    return True


def _profile_lock(profile: Path) -> str:
    """The pid holding Chromium's profile, if any.

    A profile in use is not a failure: the browser is already open, and a
    second launch hands the URL to it. It is the reason "open Neuman" can show
    a page in another profile, so the doctor says which state it found.
    """

    try:
        target = os.readlink(profile / "SingletonLock")
    except OSError:
        return ""
    _, _, pid = target.rpartition("-")
    if pid.isdigit() and _alive(int(pid)):
        return pid
    return "stale"


def _browse_check(socket: Path | None) -> Check:
    browser = find_chromium()
    if browser is None:
        return Check(
            "browse",
            WARN,
            "no Chromium-family browser found; the browse tool is unavailable",
            detail="the chat window works in any browser; only `browse` needs Chromium",
            fix="install Google Chrome or Chromium, or set NEUMAN_BROWSER_CHROMIUM",
        )

    profile = browser_profile_dir(browser)
    refusal = browser_profile_refusal(browser, profile)
    if refusal:
        return Check(
            "browse",
            TODO,
            "the browser cannot open Neuman's profile",
            detail=refusal,
            fix="move the profile with NEUMAN_BROWSER_PROFILE, or install an unconfined browser",
        )

    version = _browser_version(browser)
    labels = [browser]
    if version:
        labels.append(version)
    if browser_is_confined(browser):
        labels.append("snap-confined")
    summary = " · ".join(labels)

    if socket is None:
        return Check(
            "browse",
            WARN,
            summary,
            detail=f"profile {profile}; no browse socket in this session",
            fix="check XDG_RUNTIME_DIR is set and owned by this user",
        )

    limit = 104 if sys.platform == "darwin" else 108
    length = len(os.fsencode(str(socket)))
    if length >= limit:
        return Check(
            "browse",
            TODO,
            summary,
            detail=f"socket {socket} is {length} of {limit} bytes",
            fix="move the client's runtime directory to a shorter path",
        )

    snap = ""
    if browser_is_confined(browser) and _snap_network_bind() == "not connected":
        snap = "; the chromium snap's `network-bind` is not connected"

    if not socket.exists():
        return Check(
            "browse",
            WARN,
            summary,
            detail=(
                f"profile {profile}; {socket} does not exist, so the browse host "
                f"is not running{snap}"
            ),
            fix="start neuman-browser.service, or open Neuman from its launcher",
        )
    if not _socket_answers(socket):
        return Check(
            "browse",
            WARN,
            summary,
            detail=(f"profile {profile}; {socket} exists but nothing is accepting on it{snap}"),
            fix="restart neuman-browser.service",
        )

    if snap:
        return Check(
            "browse",
            TODO,
            summary,
            detail=(
                f"profile {profile}; the chromium snap's `network-bind` is not "
                "connected, so its DevTools port never opens"
            ),
            fix="sudo snap connect chromium:network-bind",
        )

    lock = _profile_lock(profile)
    detail = f"profile {profile}; socket {socket} ({length}/{limit} bytes)"
    if lock.isdigit():
        detail += f"; profile in use by pid {lock}"
    elif lock == "stale":
        detail += "; a stale profile lock"
    return Check("browse", OK, summary, detail=detail)


# -- the checklist ------------------------------------------------------------


def checks(state: Path, *, server: str | None = None) -> list[Check]:
    """Every check, in the order a person reads them."""

    state = state.expanduser()
    session = Session(state / "session.json")
    from .session import normalize_server

    target = normalize_server(server or session.server() or "") or None
    cookie = session.cookie()
    process = _client_process(state)
    headless = bool(process and process.get("alive") and process.get("ui") is False)
    ui = {} if headless else _ui(state)
    local = ui.get("local") or {}

    found: list[Check] = [
        Check(
            "environment",
            INFO,
            f"Python {sys.version.split()[0]} · {sys.platform} {os.uname().machine}",
            detail=f"state {state}",
        )
    ]

    running = running_build_id()
    installed = installed_build_id()
    client = Check(
        "client",
        OK,
        f"{__version__}" + (f" ({running})" if running else ""),
    )
    if installed and running and installed != running:
        client.status = WARN
        client.detail = f"installed {installed} is not the process serving this session"
        client.fix = "restart the client when it is idle: the build-id watcher does this"
    found.append(client)

    if process and process.get("alive") and headless:
        found.append(Check("process", OK, f"running headless (pid {process['pid']})"))
    elif process and process.get("alive"):
        if ui.get("local") is not None:
            found.append(
                Check(
                    "process",
                    OK,
                    f"running; UI on {ui.get('host')}:{ui.get('port')}",
                )
            )
        else:
            found.append(
                Check(
                    "process",
                    WARN,
                    f"running (pid {process['pid']}), but its UI is not answering",
                    detail=ui.get("error", ""),
                )
            )
    elif process and ui.get("local") is not None:
        # A stale state file and a live UI: the process is the evidence.
        found.append(Check("process", OK, f"running; UI on {ui.get('host')}:{ui.get('port')}"))
    elif process:
        found.append(
            Check(
                "process",
                TODO,
                f"not running (stale state for pid {process.get('pid')})",
                fix=f"start it ({service_status_hint()})",
            )
        )
    elif ui.get("local") is not None:
        # A client older than `client.json`; the UI is still evidence enough.
        found.append(Check("process", OK, f"running; UI on {ui.get('host')}:{ui.get('port')}"))
    else:
        found.append(
            Check(
                "process",
                TODO,
                "the client process is not serving its UI",
                detail=ui.get("error", ""),
                fix=f"start it ({service_status_hint()})",
            )
        )

    if cookie:
        found.append(Check("session", OK, "present"))
    else:
        found.append(
            Check(
                "session",
                TODO,
                "no session on this computer",
                fix="neuman-client login --server <url> --user <account>",
            )
        )

    server_check = _server_check(state, target)
    found.append(server_check)

    account: str | None = None
    if target and cookie and server_check.status not in (ERROR,):
        status, me, error = _me(state, target, cookie)
        if status == 200 and me:
            account = str(me.get("account") or "unknown")
            # Replace the session line with the account the core named. The
            # presence of the file proves a cookie; the answer proves it works.
            found[-2] = Check("session", OK, f"present ({account})")
        elif status == 401:
            found[-2] = Check(
                "session",
                TODO,
                "the appliance no longer accepts this session",
                detail=error or "HTTP 401",
                fix="sign in again: neuman-client login --server <url> --user <account>",
            )
        elif error:
            found[-2].detail = error

    if headless:
        found.append(
            Check(
                "link",
                CANNOT,
                "a headless client does not expose its link locally",
                fix="neuman-admin doctor on the appliance names the machines connected",
            )
        )
    elif local:
        link_state = local.get("state")
        title = local.get("title") or ""
        body = local.get("body") or ""
        if link_state == "connected":
            machine = local.get("machine") or "this computer"
            who = f"{account}@{machine}" if account else machine
            rpc = local.get("client_rpc")
            found.append(
                Check(
                    "link",
                    OK,
                    f"connected as {who}" + (f", shape {rpc}" if rpc else ""),
                    detail=(
                        f"appliance {local.get('appliance_release') or 'unknown'}; "
                        f"accepted {local.get('accepted') or 'unknown'}"
                    ),
                )
            )
        elif link_state == "refused":
            found.append(
                Check(
                    "link",
                    TODO,
                    title or "the appliance refused this client",
                    detail=body,
                    fix=local.get("command") or local.get("url") or "",
                )
            )
        elif link_state == "no_session":
            found.append(
                Check(
                    "link",
                    TODO,
                    "not signed in to the appliance",
                    detail=body,
                    fix="neuman-client login --server <url> --user <account>",
                )
            )
        elif link_state == "updating":
            found.append(
                Check("link", INFO, "updating into the package installed on disk", detail=body)
            )
        elif link_state == "unreachable":
            found.append(
                Check("link", WARN, title or "cannot reach the appliance", detail=body)
            )
        elif link_state in (None, "connecting"):
            found.append(Check("link", INFO, "connecting to the appliance", detail=body))
        else:
            found.append(
                Check(
                    "link",
                    CANNOT,
                    f"the client reports {link_state or 'no state'}",
                    detail=body,
                )
            )
    else:
        found.append(
            Check(
                "link",
                CANNOT,
                "the client process is not running, so its link has no state",
                fix=f"start it ({service_status_hint()})",
            )
        )

    if headless:
        found.append(Check("ui", INFO, "headless; this client serves no UI"))
    elif ui.get("local") is not None:
        found.append(
            Check(
                "ui",
                OK,
                f"{ui.get('url', '').split('?')[0]} — token present, answers",
                detail=(
                    "a tab opened without this URL's token says it is not signed in "
                    "to the local client; `neuman-client open` carries it"
                ),
            )
        )
    else:
        found.append(
            Check(
                "ui",
                TODO,
                "the UI did not answer its token bootstrap",
                detail=ui.get("error", ""),
                fix=f"start the client, then open Neuman from its launcher ({service_status_hint()})",
            )
        )

    found.append(_browse_check(browse_socket()))

    if sys.platform == "darwin":
        tcc = tcc_status()
        denied = [name for name, value in tcc.items() if value == "denied"]
        errored = [name for name, value in tcc.items() if value == "error"]
        if denied:
            found.append(
                Check(
                    "files",
                    TODO,
                    "macOS withholds " + ", ".join(f"~/{name}" for name in denied),
                    detail="a role may grant these; the OS still refuses the read",
                    fix="grant Full Disk Access in System Settings, or move the files",
                )
            )
        elif errored:
            found.append(
                Check(
                    "files", WARN, "cannot read " + ", ".join(f"~/{name}" for name in errored)
                )
            )

    channel = install_channel()
    if channel == "nix":
        found.append(
            Check(
                "update",
                INFO,
                "Nix install — update the flake input and rebuild",
                detail=(
                    "this process runs from a store path; there is no auto-update — "
                    "`neuman-client update` asks whether a newer release exists"
                ),
            )
        )
    elif channel == "deb-repo":
        found.append(
            Check(
                "update",
                INFO,
                "Ubuntu package from the Neuman repository",
                detail="unattended upgrades install client releases; the window reconnects",
            )
        )
    elif channel == "deb-file":
        found.append(
            Check(
                "update",
                WARN,
                "Ubuntu package installed without the Neuman repository",
                detail="this installation does not update itself",
                fix=f"install the newer .deb from {update_url()}",
            )
        )
    elif channel == "pkg":
        found.append(
            Check(
                "update",
                INFO,
                "signed macOS package",
                detail=(
                    "updates are a new .pkg, not an in-app download; "
                    "`neuman-client update` says when one exists"
                ),
                fix=f"download a newer package from {update_url()}",
            )
        )
    else:
        found.append(Check("update", INFO, "install channel not recognised"))

    return found


def render(checks: list[Check], *, host: str = "") -> str:
    """The checklist as a person reads it in a terminal."""

    title = f"Neuman {__version__} · this computer"
    if host:
        title += f" · {host}"
    lines = [title, ""]
    width = max((len(check.id) for check in checks), default=4)
    for check in checks:
        lines.append(f"  {check.status:<7} {check.id:<{width}}  {check.summary}")
        for line in check.detail.splitlines():
            lines.append(" " * (11 + width) + line)
        if check.fix:
            lines.append(" " * (11 + width) + f"fix: {check.fix}")
    counts: dict[str, int] = {}
    for check in checks:
        counts[check.status] = counts.get(check.status, 0) + 1
    summary = ", ".join(f"{counts[status]} {status}" for status in _ORDER if status in counts)
    lines.append("")
    lines.append(summary or "no checks")
    return "\n".join(lines)


def to_json(checks: list[Check], *, host: str = "") -> str:
    return json.dumps(
        {
            "product": "neuman",
            "role": "client",
            "release": __version__,
            "host": host,
            "checks": [check.to_json() for check in checks],
        },
        indent=2,
        sort_keys=True,
    )


def open_ui(state: Path, *, timeout: float = 10.0) -> tuple[bool, str]:
    """Open the UI's token URL in the default browser, or say why not.

    This is the repair for a tab opened in the wrong browser profile: the URL
    carries the token, and the default browser is the one the person actually
    uses. It deliberately does not start the browse browser; that is the
    `browse` host's job, and the UI does not need Chromium.
    """

    import time

    state = state.expanduser()
    process = _client_process(state)
    if process and process.get("alive") and process.get("ui") is False:
        return False, "this client is headless; it serves no UI to open"
    url = _read(state / "ui-url")
    if not url:
        return False, "the client is not serving the UI yet; start it and try again"
    parts = urlsplit(url)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 80
    query = parts.query
    if not query:
        token = _read(state / "ui-token")
        if token:
            query = f"token={quote(token)}"
    deadline = time.monotonic() + timeout
    last = "no answer"
    while time.monotonic() < deadline:
        try:
            connection = http.client.HTTPConnection(host, port, timeout=2.0)
            try:
                connection.request("GET", f"{parts.path or '/'}?{query}")
                response = connection.getresponse()
                status = response.status
                response.read()
            finally:
                connection.close()
            if status == 303:
                if open_url(url):
                    return True, f"opened {parts.scheme}://{host}:{port} in the default browser"
                return False, "the URL is ready, but no default browser could open it"
            last = f"the UI answered HTTP {status}"
        except (OSError, http.client.HTTPException) as error:
            last = str(error) or error.__class__.__name__
        time.sleep(0.2)
    return False, f"the UI did not answer within {timeout:g}s ({last})"
