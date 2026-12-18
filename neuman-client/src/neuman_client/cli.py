"""Run the Neuman client: the executor, the UI, and the session they use.

Two commands. `login` checks a credential against a core and keeps the cookie it
returns; `run` (the default) serves the UI locally, connects to the core, and
executes what the core dispatches. The login is the same one a person would
perform in the UI — this command exists so a client can be brought up before the
UI is open, and so a scripted deployment has a way in.
"""

from __future__ import annotations

import argparse
import asyncio
import errno
import getpass
import http.client
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from . import doctor
from . import extensions as extension_store
from .daemon import ClientDaemon
from .drops import DropStore
from .executor import Executor
from .hosts import HostManager
from .jobs import JobRegistry
from .link import install_channel
from .machine import MachineError
from .machine import label as machine_label
from .platform import (
    browse_socket,
    find_chromium,
    home_dir,
    service_status_hint,
    start_service,
    state_dir,
)
from .release import MANIFEST_URL, ReleaseError
from .release import check as release_check
from .session import Session, SessionError, secure_scheme
from .tools import ToolHost, ToolHostError
from .transport import WebSocketTransport, client_url
from .ui import UiServer

# Where a `.deb` puts its user units. A constant so a test can point at a
# temporary directory instead of this machine's /usr.
USER_UNITS = Path("/usr/lib/systemd/user")

__all__ = ["main"]

DEFAULT_SERVER = "https://127.0.0.1:8443"
DEFAULT_UI_PORT = 8642

# `sysexits.h` EX_TEMPFAIL. The client exits with this when a package was
# installed under the running process and the user unit should restart into it.
# Exit 2 is already "not signed in", which the unit deliberately does not retry
# (D111, D108), so a restart needs a code of its own.
_RESTART_CODE = 75


def _machine_name(state: Path) -> str:
    """This installation's label for `doctor`, or a sentence saying why not.

    Never raises: `doctor` is the command someone runs when the client will not
    start, so it must be able to report the reason it will not start.
    """

    try:
        return machine_label(state)
    except MachineError as error:
        return f"unusable ({error})"


# The scheme check lives beside the session it protects, so the UI's first-run
# login and this command cannot disagree about which addresses are safe. This
# name stays because it is what the command-line tests and callers use.
_secure_scheme = secure_scheme


def _private_write(path: Path, value: str) -> None:
    """Write a small secret, 0600 from creation rather than after."""

    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        stream.write(value)


def _ui_token(state: Path) -> str:
    """The credential this daemon mints for its own UI.

    Stable across restarts, because a restart should not invalidate the cookie
    the open browser is already holding.
    """

    path = state / "ui-token"
    try:
        value = path.read_text(encoding="utf-8").strip()
    except OSError:
        value = ""
    if value:
        return value
    value = secrets.token_urlsafe(32)
    _private_write(path, value)
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="neuman-client",
        description="Run Neuman's tools on this machine, as you.",
    )
    parser.add_argument("--state-dir", default=str(state_dir()))
    sub = parser.add_subparsers(dest="command")

    socket = browse_socket()

    run = sub.add_parser("run", help="serve the UI, connect, and execute dispatches")
    run.add_argument("--server", default=os.environ.get("NEUMAN_CLIENT_SERVER"))
    run.add_argument("--manifests", default=os.environ.get("NEUMAN_CLIENT_MANIFESTS"))
    run.add_argument("--bin", default=os.environ.get("NEUMAN_CLIENT_BIN"))
    run.add_argument("--web-root", default=os.environ.get("NEUMAN_CLIENT_WEB"))
    run.add_argument(
        "--extension-catalog",
        default=os.environ.get(extension_store.CATALOG_DIR_ENV),
        help="signed extension bundles shipped with this client's release",
    )
    run.add_argument("--ui-port", type=int, default=DEFAULT_UI_PORT)
    run.add_argument("--ui-host", default="127.0.0.1")
    run.add_argument(
        "--no-ui",
        action="store_true",
        help=(
            "execute dispatches without serving the window (a machine work happens "
            "on, watched from wherever its owner sits)"
        ),
    )
    run.add_argument(
        "--machine",
        default=None,
        help=(
            "what this computer is called on the appliance (default: the hostname, "
            "recorded the first time and kept)"
        ),
    )
    run.add_argument(
        "--browse-socket",
        default=str(socket) if socket else None,
        help="the bridge socket the tools dial for `browse`",
    )

    login = sub.add_parser("login", help="check a credential and keep the session")
    login.add_argument(
        "--server", default=os.environ.get("NEUMAN_CLIENT_SERVER", DEFAULT_SERVER)
    )
    login.add_argument(
        "--user",
        required=True,
        help="the account on the core, not this machine's account",
    )
    login.add_argument(
        "--password-file",
        default=None,
        help="read the password from this file instead of prompting (for a service)",
    )
    login.add_argument(
        "--machine",
        default=None,
        help="what this computer is called on the appliance (default: the hostname)",
    )

    report = sub.add_parser("doctor", help="report what this host can and cannot do")
    report.add_argument(
        "--server",
        default=None,
        help="check this address instead of the stored one",
    )
    report.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print the checks as JSON",
    )
    report.add_argument(
        "--strict",
        action="store_true",
        help="fail on warnings as well as on todo and error",
    )

    opening = sub.add_parser("open", help="open the UI from its token URL")
    opening.add_argument("--timeout", type=float, default=10.0)

    # A request, not a poll: this reads the published manifest once, when a
    # person asks, and says what their install channel would do about it
    # (D140). Nothing schedules it.
    update = sub.add_parser("update", help="check whether a newer release exists")
    update.add_argument(
        "--url",
        default=MANIFEST_URL,
        help="the release manifest to read (default: the newest published release)",
    )
    update.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print the answer as JSON",
    )

    wait = sub.add_parser(
        "wait-for-ui",
        help="wait until the UI answers its token bootstrap (for the browser unit)",
    )
    wait.add_argument("--timeout", type=float, default=30.0)
    wait.add_argument("--interval", type=float, default=0.2)

    extensions = sub.add_parser("extension", help="signed extension bundles on this machine")
    ext_sub = extensions.add_subparsers(dest="extension_command", required=True)
    ext_list = ext_sub.add_parser("list", help="installed extensions")
    ext_list.add_argument("--json", action="store_true", dest="as_json")
    ext_install = ext_sub.add_parser(
        "install", help="install a signed bundle from a directory or .tar.gz archive"
    )
    ext_install.add_argument("source")
    ext_install.add_argument(
        "--trust",
        metavar="FINGERPRINT",
        default=None,
        help="trust the signing key with this fingerprint and install",
    )
    ext_remove = ext_sub.add_parser("remove", help="remove an installed extension")
    ext_remove.add_argument("extension")

    return parser


def _run(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if not args.manifests or not args.bin:
        parser.error("--manifests and --bin are required (or set NEUMAN_CLIENT_MANIFESTS/BIN)")

    state = Path(args.state_dir).expanduser()
    # One path for both ends: the executor writes spilled output here and the
    # tool host lets the read tools reach it.
    spill = state / "spill"
    # Files dropped on the window (D102): written by the UI server, readable
    # by the read tools, and named to the core so it can accept them as
    # attachments. One object, so the three agree on the path.
    drops = DropStore(state / "drops")
    try:
        host = ToolHost(
            manifests_dir=args.manifests,
            bin_dir=args.bin,
            browse_socket=args.browse_socket,
            browse_tab=state / "browse-tab",
            browser=find_chromium() is not None,
            spill_dir=spill,
            drops_dir=drops.root,
            extensions_dir=extension_store.extensions_dir(state),
        )
    except ToolHostError as error:
        print(f"neuman-client: unusable manifests: {error}", file=sys.stderr)
        return 2

    session = Session(state / "session.json")

    try:
        machine = machine_label(state, args.machine)
    except MachineError as error:
        print(f"neuman-client: {error}", file=sys.stderr)
        return 2

    server = args.server or session.server()
    if server and (unsafe := _secure_scheme(server)):
        print(f"neuman-client: {unsafe}", file=sys.stderr)
        return 2

    ui: UiServer | None = None
    # A flag rather than an empty `NEUMAN_CLIENT_WEB`: the packaged wrapper sets
    # that variable unconditionally, so `headless` used to be expressible only as
    # blanking a value the package just set — which no operator would guess, and
    # which reads like a broken environment rather than a choice. A headless
    # client is an executor on a machine work happens on, watched from wherever
    # its owner sits (D112).
    serves_ui = bool(args.web_root) and not args.no_ui
    if not server and not serves_ui:
        # A headless client has no login card to ask on, so the address has to
        # already be here. The UI client does not: its first sign-in carries
        # one, which is what lets a `.pkg` install work without a terminal
        # (D114).
        print(
            "neuman-client: no --server and no stored session; "
            "run `neuman-client login --server <url>` first, or run with the UI "
            "and sign in there",
            file=sys.stderr,
        )
        return 2
    if not serves_ui and not session.cookie():
        # A headless client with an address but no session has no way to get
        # one: there is no login card, and waiting for a click that cannot come
        # is a unit that looks alive and cannot execute.
        print(
            "neuman-client: no stored session; run `neuman-client login "
            f"--server {server}` first (a headless client has no login card)",
            file=sys.stderr,
        )
        return 2

    def endpoint() -> str | None:
        """The core this client should be on, asked at every connect.

        A closure rather than a value because the address may not exist when
        the daemon starts: the UI's first sign-in stores it, and the daemon's
        next attempt is the one that uses it (D114).
        """

        target = args.server or session.server()
        return client_url(target) if target else None

    # One registry, two readers: the daemon runs the jobs, the UI server lists
    # and stops them (D98). Built here because this is where both are wired.
    jobs = JobRegistry()
    daemon = ClientDaemon(
        transport=WebSocketTransport(url=endpoint, cookie=session.cookie),
        machine=machine,
        home=str(home_dir()),
        drops=str(drops.root),
        host=host,
        executor=Executor(spill_dir=spill),
        jobs=jobs,
        hosts=HostManager(state / "hosts"),
    )
    if serves_ui:
        ui = UiServer(
            web_root=args.web_root,
            server_url=server or "",
            session=session,
            token=_ui_token(state),
            port=args.ui_port,
            host=args.ui_host,
            jobs=jobs,
            drops=drops,
            # The page's banner is this daemon's own state; the retry it offers
            # is the daemon's too (D111).
            link=daemon.link,
            retry=daemon.retry,
            machine=machine,
            extensions_dir=extension_store.extensions_dir(state),
            extension_catalog_dir=args.extension_catalog,
            extensions_changed=daemon.reload_extensions,
        )
        # A leftover file from a previous run names a URL nothing is listening
        # on. A browser opened against it never completes the token bootstrap,
        # so every request is refused as "not this client" and the page blames
        # the password (N183). The file is written again only once the port is
        # bound, below.
        (state / "ui-url").unlink(missing_ok=True)

    restart = asyncio.Event()
    process_file = state / "client.json"

    def _write_process() -> None:
        """Say a client is running, for a machine that has no `ui-url`.

        A headless executor serves no window, so `doctor` had no way to tell it
        from a client that never started (D118). This file carries the pid,
        whether this process serves a UI, the address it dials and the machine
        name; it holds no secret and is checked by pid before it is removed.
        """

        _private_write(
            process_file,
            json.dumps(
                {
                    "pid": os.getpid(),
                    "ui": serves_ui,
                    "server": server or "",
                    "machine": machine,
                }
            ),
        )

    def _clear_process() -> None:
        """Remove the file only when it describes this process.

        A second client failing to bind must not erase the running client's
        state on its way out; that would make `doctor` call a live headless
        executor missing.
        """

        try:
            data = json.loads(process_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict) and data.get("pid") == os.getpid():
            process_file.unlink(missing_ok=True)

    async def both() -> int:
        try:
            if ui is not None:
                await ui.start()
                # The browser host reads this rather than being told the URL, so
                # a launch does not have to carry a token through a command
                # line. Written after the bind, so the file's presence means the
                # UI is actually answering — the browser's ExecStartPre waits on
                # that URL, not on the file alone (N183).
                _private_write(state / "ui-url", ui.url)
            _write_process()
            served = asyncio.create_task(daemon.run())
            watched = asyncio.create_task(daemon.watch_build(restart))
            try:
                done, _pending = await asyncio.wait(
                    {served, watched}, return_when=asyncio.FIRST_COMPLETED
                )
                if served in done:
                    # `run()` is not supposed to return. If it did, the reason is
                    # the caller's to see — an exception swallowed here would be
                    # a client that exits zero for no reason.
                    served.result()
                elif not restart.is_set():
                    # The watcher finished and no update is pending, which means
                    # there was nothing to watch: a Nix install has no build-id
                    # file to compare against, so `watch_build` returns at once
                    # rather than sleeping on a timer for a change that cannot
                    # come (D111). That is the watcher's answer, not the
                    # client's — serving carries on.
                    #
                    # Treating its completion as the end of the run made every
                    # Nix client exit 0 a fifth of a second after it started,
                    # taking the UI with it. No test saw it because every test
                    # passes a build id, and the one check that would have seen
                    # it needs a booted machine (N187).
                    await served
            finally:
                for task in (served, watched):
                    task.cancel()
                await asyncio.gather(served, watched, return_exceptions=True)
            # A package installed under this process: exit non-zero so the user
            # unit restarts into it. Exit 2 is already "not logged in", which
            # the unit deliberately does not retry, so this needs its own code
            # (D111).
            return _RESTART_CODE if restart.is_set() else 0
        finally:
            if ui is not None:
                await ui.stop()
            _clear_process()

    def _terminate(_signum: int, _frame: object) -> None:
        """Turn SIGTERM into the same path Ctrl-C takes.

        The daemon's `finally` kills every job when its loop is cancelled; a
        default SIGTERM would exit before that, and launchd's process group does
        not reach a tool that called `setsid` (D98). A stop is a stop on both
        hosts, not only where systemd owns a cgroup.
        """

        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _terminate)
    try:
        return asyncio.run(both())
    except KeyboardInterrupt:
        return 0
    except OSError as error:
        # The one OSError that reaches here is the UI failing to bind, and the
        # cause is nearly always another client already holding the port — the
        # user service the module installs, most of the time. A traceback for
        # that is a wall of store paths around one sentence.
        if error.errno != errno.EADDRINUSE:
            raise
        print(
            f"neuman-client: cannot serve the UI on {args.ui_host}:{args.ui_port}: "
            "address already in use",
            file=sys.stderr,
        )
        print(
            f"  a client is probably already running — {service_status_hint()}",
            file=sys.stderr,
        )
        print("  or serve this one elsewhere: --ui-port <port>", file=sys.stderr)
        return 1


def _doctor(args: argparse.Namespace) -> int:
    """The checklist a person reads, and the same checks as JSON.

    The checks live in `doctor.py`; this command only decides how to draw them.
    Every secret the checks use — the session cookie, the UI token, the
    certificate — is used and never printed. `--server` checks an address
    before a login, which is the moment a person most needs to know whether the
    address, the certificate or the version is the problem.
    """

    state = Path(args.state_dir).expanduser()
    found = doctor.checks(state, server=args.server)
    machine = _machine_name(state)
    if args.as_json:
        print(doctor.to_json(found, host=machine))
    else:
        print(doctor.render(found, host=machine))
    return 1 if doctor.failed(found, strict=args.strict) else 0


def _open(args: argparse.Namespace) -> int:
    """Open the UI's token URL in the default browser.

    The client's UI is ordinary HTTP; it does not need Chromium. The URL is the
    one thing a tab opened by hand does not have, so a person who sees "not
    signed in to the local client" can run this instead of waiting for the
    browser host to open a window in its own profile (N183).
    """

    state = Path(args.state_dir).expanduser()
    ok, message = doctor.open_ui(state, timeout=min(args.timeout, 1.0))
    if not ok:
        # The common failure is "the window is not up yet", not "the URL is
        # wrong". Start the user unit and wait the rest of the timeout; the
        # command exists so a person does not have to know which unit that is.
        start_service()
        ok, message = doctor.open_ui(state, timeout=args.timeout)
    if ok:
        print(f"neuman-client: {message}")
        return 0
    print(f"neuman-client: {message}", file=sys.stderr)
    print(f"neuman-client: {service_status_hint()}", file=sys.stderr)
    return 1


def _wait_for_ui(args: argparse.Namespace) -> int:
    """Block until the UI answers with the 303 its token bootstrap returns.

    The browser unit runs this before opening a window. A leftover `ui-url`
    from a previous run names a URL nothing is listening on, and opening it
    never completes the bootstrap (N183): a file existing and a server
    listening are different facts, and only the 303 means both.

    The URL carries the per-install token, so nothing here prints it — a
    failure names the host and port and what was last seen instead.
    """

    state = Path(args.state_dir).expanduser()
    path = state / "ui-url"
    deadline = time.monotonic() + args.timeout
    location = "the UI"
    last = "no ui-url file yet"

    while time.monotonic() < deadline:
        try:
            url = path.read_text(encoding="utf-8").strip()
        except OSError:
            url = ""
        if url:
            parts = urlsplit(url)
            host = parts.hostname or "127.0.0.1"
            port = parts.port or 80
            location = f"{host}:{port}"
            target = parts.path or "/"
            if parts.query:
                target = f"{target}?{parts.query}"
            try:
                connection = http.client.HTTPConnection(host, port, timeout=2.0)
                try:
                    connection.request("GET", target)
                    response = connection.getresponse()
                    status = response.status
                    response.read()
                finally:
                    connection.close()
                if status == 303:
                    return 0
                last = f"answered HTTP {status}"
            except (OSError, http.client.HTTPException) as error:
                last = str(error) or "connection failed"
        time.sleep(args.interval)

    print(
        f"neuman-client: {location} did not answer within {args.timeout:g}s ({last})",
        file=sys.stderr,
    )
    return 1


def _login(args: argparse.Namespace) -> int:
    if unsafe := _secure_scheme(args.server):
        print(f"neuman-client: {unsafe}", file=sys.stderr)
        return 2
    state = Path(args.state_dir).expanduser()
    try:
        # Recorded at login as well as at `run`, so the name a person chooses is
        # the one the first hello carries — a `login --machine dgx` that only
        # took effect after a restart would leave the machine named one thing and
        # recorded as another.
        machine_label(state, args.machine)
    except MachineError as error:
        print(f"neuman-client: {error}", file=sys.stderr)
        return 2
    user = args.user
    if args.password_file:
        password = Path(args.password_file).read_text(encoding="utf-8").rstrip("\n")
    else:
        password = getpass.getpass(f"password for {user}@{args.server}: ")
    try:
        Session(state / "session.json").login(
            server=args.server, username=user, password=password
        )
    except SessionError as error:
        print(f"neuman-client: {error}", file=sys.stderr)
        return 1
    print(f"neuman-client: logged in to {args.server} as {user}")
    if _enable_user_units() is False:
        print(
            "neuman-client: could not start the client service; run "
            "`systemctl --user daemon-reload` and `systemctl --user enable --now "
            "neuman-client.service neuman-browser.service`",
            file=sys.stderr,
        )
    return 0


def _enable_user_units() -> bool | None:
    """Finish a packaged install: start the user units only their owner can.

    postinst runs as root and cannot reach a person's user manager, so a `.deb`
    install used to end with two `systemctl --user` commands the documentation
    had to spell out. `login` runs as the person who owns the units, which is
    the one moment the package can finish by itself (D139).

    `None` means "not this install": a Nix client's units belong to
    home-manager, and macOS installs LaunchAgents from its package. `False`
    means the attempt was made and failed, which is worth a sentence.
    """

    if install_channel() not in ("deb-repo", "deb-file"):
        return None
    if not (USER_UNITS / "neuman-client.service").is_file():
        return None

    def systemctl(*verb: str) -> bool:
        try:
            done = subprocess.run(
                ["systemctl", "--user", *verb],
                check=False,
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0

    systemctl("daemon-reload")
    started = systemctl("enable", "--now", "neuman-client.service")
    # The browser is optional: a headless machine has no session for it, and a
    # missing browser is a fact `doctor` reports rather than a failed login.
    systemctl("enable", "--now", "neuman-browser.service")
    return started


def _update(args: argparse.Namespace) -> int:
    """Answer "is there a newer one?", in this installation's own terms.

    Exit 0 when this is the newest release, 1 when there is a newer one (the
    same convention as `neuman-admin upgrade-check`, so one timer can watch
    both), and 2 when the question could not be asked. The last is deliberately
    not 0: a failed check must never read as "you are current".
    """

    try:
        payload = release_check(args.url)
    except ReleaseError as error:
        if args.as_json:
            print(json.dumps({"error": str(error), "update": None}, indent=2))
        else:
            print(f"neuman-client: could not check for an update: {error}", file=sys.stderr)
        return 2

    if args.as_json:
        print(json.dumps(payload, indent=2, sort_keys=True))
        return 1 if payload["update"] else 0

    print(payload["detail"])
    if payload["update"]:
        # One action, chosen by the channel: a command where a command is
        # true, a sentence where it is not, a download page where neither is
        # (D111's rule for the refusal banner, reused here).
        action = payload["command"] or payload["hint"] or payload["url"]
        if action:
            print(action)
        if payload["notes"]:
            print(f"what changed: {payload['notes']}")
    return 1 if payload["update"] else 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    if argv is None:
        argv = sys.argv[1:]
    # `run` is the default: `neuman-client` with no subcommand is the common case.
    if not argv:
        argv = ["run"]
    args = parser.parse_args(argv)

    if args.command == "login":
        return _login(args)
    if args.command == "doctor":
        return _doctor(args)
    if args.command == "update":
        return _update(args)
    if args.command == "open":
        return _open(args)
    if args.command == "wait-for-ui":
        return _wait_for_ui(args)
    if args.command == "extension":
        return _extension_command(args)
    if args.command in (None, "run"):
        return _run(args, parser)
    parser.error(f"unknown command: {args.command}")
    return 2  # pragma: no cover - parser.error exits


if __name__ == "__main__":
    raise SystemExit(main())


# -- extensions ---------------------------------------------------------------


def _extension_command(args: argparse.Namespace) -> int:
    state = Path(args.state_dir).expanduser()
    if args.extension_command == "list":
        installed = extension_store.list_installed(state)
        if args.as_json:
            print(json.dumps([item.to_json() for item in installed], indent=2, sort_keys=True))
        elif not installed:
            print("neuman-client: no extensions installed on this machine")
        else:
            for item in installed:
                print(f"{item.id} {item.version}  {item.title}  ({item.fingerprint})")
        return 0
    if args.extension_command == "install":
        source = Path(args.source).expanduser()
        try:
            if source.is_dir():
                installed = extension_store.install_from_dir(state, source, trust=args.trust)
            elif source.is_file():
                installed = extension_store.install_archive(
                    state, source.read_bytes(), trust=args.trust
                )
            else:
                print(f"neuman-client: {source}: no such file or directory", file=sys.stderr)
                return 1
        except extension_store.UntrustedKey as untrusted:
            print(
                f"neuman-client: signed by an untrusted key for {untrusted.publisher} "
                f"({untrusted.fingerprint}).\n"
                f"  Re-run with --trust {untrusted.fingerprint} to trust it.",
                file=sys.stderr,
            )
            return 1
        except extension_store.ExtensionError as error:
            print(f"neuman-client: {error}", file=sys.stderr)
            return 1
        print(
            f"neuman-client: installed {installed.id} {installed.version} "
            f"({installed.fingerprint}); restart the client (or install from the "
            "Extensions view) to advertise its tools"
        )
        return 0
    if args.extension_command == "remove":
        try:
            extension_store.remove_installed(state, args.extension)
        except extension_store.ExtensionError as error:
            print(f"neuman-client: {error}", file=sys.stderr)
            return 1
        print(f"neuman-client: removed {args.extension}")
        return 0
    return 2  # pragma: no cover
