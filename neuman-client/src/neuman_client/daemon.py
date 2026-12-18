"""Connect to a Neuman core and run the dispatches it sends.

The client opens one authenticated WebSocket and holds it. It says hello with
the home directory on this machine and the tool names it offers — the ones it
can run and the server-native ones its UI can present; the core
answers with the account the session resolved and then pushes dispatches down
the same socket. Each dispatch runs through the executor as the local account
that runs the client, and its output streams back in order.

The connection is the client's whole job. It holds no policy and makes no
decision: a dispatch that arrives has already been gated and approved, and the
only questions the client answers are "can I run this name" and "what happened".

A dispatch still running at its wait may become a background job (D98,
`jobs.py`): the dispatch ends with `detached`, the process goes on, and how it
ends is reported later as `job_settled`. `job_output` and `job_kill` are
answered here rather than run, because the jobs they read are held here.

A dropped connection cancels what is running, jobs included. A tool that kept
executing after the core lost sight of it would be an effect with no record and
no approver waiting on it, so every in-flight dispatch and every job is killed
when the socket closes and the process is reaped before the daemon reconnects.

**A refusal is not a dropped connection.** The core can turn this client away on
purpose — it speaks a dispatch shape the appliance no longer does — and backing
off against that forever is a daemon reconnecting in a journal nobody reads while
the person's agent quietly has no tools. So the handshake's refusal is terminal:
it is recorded on the `Link`, the page draws it, and the loop waits for a person
to act rather than for the next retry (D111).
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
from collections.abc import Iterable
from typing import Any

from . import __version__
from .build import installed_build_id, running_build_id
from .executor import Executor, Outcome
from .hosts import HostManager
from .jobs import Job, JobRegistry, job_kill, job_output
from .link import Link, rpc_versions
from .tools import MissingProgram, PathOutsideSurface, ToolHost
from .transport import Connection, LinkClosed, NoServer, NoSession, Transport

__all__ = ["RPC_VERSION", "ClientDaemon", "hello_payload"]

_log = logging.getLogger("neuman.client.daemon")

RPC_VERSION = 3


class StaleRead(RuntimeError):
    """An edit whose file changed after the agent last read it.

    A guardrail, not a boundary: the write is still the one the approval
    preview authorised. What it prevents is the common reconstruction-from-
    memory edit, where another writer (a person, another session, a formatter)
    moved the text between the read and the edit. The model must read again.
    """


# The one machine kind this build is. `ssh` is in the contract for a target the
# client dials and is not built yet, so this build claims only what it is.
MACHINE_KIND = "client"

_RECONNECT_MIN_S = 1.0
_RECONNECT_MAX_S = 30.0


class Refused(Exception):
    """The appliance turned this client away on purpose, and will again.

    Distinct from every other failure because the answer does not change on a
    timer: the loop waits for `retry()` — a login, a click, a new package —
    instead of backing off into the same refusal (D111).
    """


class _Out:
    """One dispatch's messages, with the sequence the core checks for gaps."""

    def __init__(self, connection: Connection, lock: asyncio.Lock, dispatch_id: str) -> None:
        self._connection = connection
        self._lock = lock
        self._dispatch_id = dispatch_id
        self._sequence = 0

    async def _stream(self, message: dict[str, Any]) -> None:
        # The sequence is assigned and the message sent under one lock, so two
        # pump tasks cannot interleave an assignment with a send and produce a
        # gap that never happened.
        async with self._lock:
            envelope = {
                "rpc_version": RPC_VERSION,
                "dispatch_id": self._dispatch_id,
                "sequence": self._sequence,
                **message,
            }
            self._sequence += 1
            await self._connection.send(envelope)

    async def started(self, pid: int | None) -> None:
        await self._stream({"type": "started", "pid": pid})

    async def chunk(self, stream: str, data: bytes) -> None:
        await self._stream({"type": stream, "chunk": base64.b64encode(data).decode("ascii")})

    async def result(self, outcome: Outcome) -> None:
        await self._stream(
            {
                "type": "result",
                "exit_code": outcome.exit_code,
                "wall_ms": outcome.wall_ms,
                "timed_out": outcome.timed_out,
                "cancelled": outcome.cancelled,
                "truncated": outcome.truncated,
                "persisted_out": outcome.persisted_out,
                "persisted_err": outcome.persisted_err,
            }
        )

    async def detached(self, job: Job, outcome: Outcome) -> None:
        await self._stream(
            {
                "type": "detached",
                "job_id": job.id,
                "wall_ms": outcome.wall_ms,
                "lifetime_ms": job.background.lifetime_ms,
                "persisted_out": outcome.persisted_out,
                "persisted_err": outcome.persisted_err,
            }
        )

    async def answer(self, exit_code: int, text: str) -> None:
        """A daemon tool's whole reply: no process, so no pid, and one chunk.

        `started` is already on the wire by the time this runs (see
        `_run_dispatch`): the work it answers can take minutes, and the core's
        D15 deadline is measured until that frame.
        """

        if text:
            await self.chunk("stdout", text.encode("utf-8"))
        await self._stream(
            {
                "type": "result",
                "exit_code": exit_code,
                "wall_ms": 0,
                "timed_out": False,
                "cancelled": False,
                "truncated": False,
                "persisted_out": None,
                "persisted_err": None,
            }
        )

    async def error(self, code: str, message: str) -> None:
        async with self._lock:
            await self._connection.send(
                {
                    "type": "error",
                    "rpc_version": RPC_VERSION,
                    "dispatch_id": self._dispatch_id,
                    "code": code,
                    "message": message,
                }
            )


class _Sink:
    """Adapts the executor's sink protocol onto one dispatch's messages."""

    def __init__(self, out: _Out) -> None:
        self._out = out

    async def started(self, pid: int) -> None:
        await self._out.started(pid)

    async def output(self, stream: str, data: bytes) -> None:
        await self._out.chunk(stream, data)


def hello_payload(
    *,
    machine: str,
    home: str,
    drops: str,
    tools: Iterable[str],
    release: str = "",
    tool_digests: dict[str, str] | None = None,
) -> dict[str, Any]:
    """The handshake frame, built in one place.

    The daemon sends it, and the VM probe that drives this same path sends it —
    a second hand-constructed copy is how the core came to refuse a probe the
    client had already moved past (N145).

    `machine` is the named place this connection runs dispatches for (D112). It
    is what a branch records and what a later turn reads, so a conversation
    created on one computer and reopened on another is pointed at the filesystem
    it was actually about.

    `home` is where `~` means on the machine this process runs on. It is reported
    rather than looked up by the core, which can only see its own host's answer
    (N145). No account name is sent: the session names the principal, and the
    local account behind the process is the executor, not an identity claim
    (D67).

    `drops` is where this client keeps files dropped on its window. The core
    accepts an attachment inside it although no policy names it, and only
    while this client is connected (D102).

    `tools` is what this client offers, not only what it can execute: a
    server-native tool is answered by the core, and the name is how the core
    learns this UI can present the result (D13, D148, N229).

    `tool_digests` is the extension tools' manifest SHA-256 (D150). The core
    compares each with the manifest it holds before advertising the tool, so a
    client and an appliance carrying different versions of an extension do not
    dispatch one through the other's gate. Built-in tools need no entry: both
    halves ship one release of those and an old client speaks shape 2 without
    the field (D111).
    """

    payload = {
        "type": "hello",
        "rpc_version": RPC_VERSION,
        "machine": {"label": machine, "kind": MACHINE_KIND},
        "home": home,
        "drops": drops,
        "tools": sorted(tools),
        # Optional in the contract, and always sent by this build: it is what an
        # operator sees per machine before installing a release whose floor
        # moved, and what a refusal quotes back (D111).
        "release": release or __version__,
    }
    if tool_digests:
        payload["tool_digests"] = dict(sorted(tool_digests.items()))
    return payload


class ClientDaemon:
    """Runs dispatches for the session's account against one core."""

    def __init__(
        self,
        *,
        transport: Transport,
        machine: str,
        home: str,
        drops: str,
        host: ToolHost,
        executor: Executor,
        jobs: JobRegistry | None = None,
        hosts: HostManager | None = None,
        link: Link | None = None,
        build_id: str | None = None,
    ) -> None:
        self._transport = transport
        # What this computer is called (D112). Stable across restarts: it is
        # recorded in the state directory, because a hostname change is not a
        # new computer and becoming a second machine would strand every
        # conversation pointed at the first.
        self._machine = machine
        self._home = home
        self._drops = drops
        self._host = host
        # The toolkit hosts this client starts on demand (D101). None in a
        # daemon that serves no toolkit tool, which then refuses one.
        self._hosts = hosts
        self._executor = executor
        # Shared with the UI server when there is one: the browser's job menu
        # and the model's `job_output` read the same registry, so the human can
        # stop what the model started (D98).
        self._jobs = jobs if jobs is not None else JobRegistry()
        # What the agent last read, per (session, real path): mtime_ns and size.
        # A file the model has never read is not refused — this guards against
        # stale anchors, not against editing without the daemon's memory.
        self._reads: dict[tuple[str | None, str], tuple[int, int]] = {}
        # Shared with the UI server: what this daemon knows about its own link,
        # in the words the page draws. A daemon with no UI (a test, or the VM
        # probe) keeps one anyway, because a refusal has to end somewhere.
        self._link = (
            link
            if link is not None
            else Link(client_release=__version__, client_rpc=RPC_VERSION)
        )
        # What this process started from. Compared against the file the package
        # rewrites, never against the environment, which cannot change under a
        # running process (D111).
        self._build_id = running_build_id() if build_id is None else build_id
        # Dispatches that have not reached a terminal frame. Read by `idle` so an
        # update never cuts a tool call in half.
        self._inflight: dict[str, asyncio.Event] = {}
        # Set when a person does something that could change the answer — signed
        # in, or clicked Try again — so a terminal refusal waits for that rather
        # than for a timer.
        self._retry = asyncio.Event()
        # The live socket, so installing an extension can make this client
        # reconnect and say hello with the new tool set (D150).
        self._active_connection: Connection | None = None

    @property
    def link(self) -> Link:
        """What the UI server shows, and what `doctor` reports."""

        return self._link

    @property
    def idle(self) -> bool:
        """No tool call and no job in flight, so restarting costs the person nothing.

        A job that outlives its dispatch is still the person's (D98): an update
        waits for it rather than being the one thing that kills a build someone
        started.
        """

        return not self._inflight and not self._jobs.live()

    def retry(self) -> None:
        """Try the handshake again now, without waiting for a backoff or a timer."""

        self._retry.set()

    def reload_extensions(self) -> None:
        """Re-read installed extensions and reconnect so the new tools are advertised.

        The handshake is where the core learns what this client offers (D150);
        a tool set that changed without a new hello would not be dispatchable
        until the next reconnect. Closing the socket lets the run loop do that
        with the new set.
        """

        self._host.reload_extensions()
        connection = self._active_connection
        if connection is not None:
            try:
                asyncio.get_running_loop().create_task(connection.close())
            except RuntimeError:
                pass

    async def run(self) -> None:
        """Serve until cancelled, reconnecting with capped backoff.

        A refusal is the one failure that does not back off: the appliance has
        said the same thing and will keep saying it, so retrying would only fill
        the journal. The loop waits on `retry()` instead — a login, a click, or
        a new package — which is the only event that can change the answer.
        """

        backoff = _RECONNECT_MIN_S
        while True:
            try:
                await self._serve()
                backoff = _RECONNECT_MIN_S
            except asyncio.CancelledError:
                raise
            except Refused as refusal:
                _log.warning("client refused: %s", refusal)
                self._retry.clear()
                await self._retry.wait()
                backoff = _RECONNECT_MIN_S
                continue
            except (NoServer, NoSession) as waiting:
                # A `.pkg` client is installed before it is told which appliance
                # it belongs to, and a client whose session was cleared is in
                # the same state: the UI login is the only event that can change
                # either answer, so waiting on it is the whole loop (D114).
                self._link.signed_out()
                _log.info("waiting for a session: %s", waiting)
                self._retry.clear()
                await self._retry.wait()
                backoff = _RECONNECT_MIN_S
                continue
            except Exception as error:  # noqa: BLE001 - any failure reconnects
                _log.warning("client connection lost: %s", error)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, _RECONNECT_MAX_S)

    async def _serve(self) -> None:
        connection = await self._transport.connect()
        self._active_connection = connection
        lock = asyncio.Lock()
        inflight = self._inflight
        tasks: set[asyncio.Task[None]] = set()

        async def settled(job: Job) -> None:
            background = job.background
            try:
                async with lock:
                    await connection.send(
                        {
                            "type": "job_settled",
                            "rpc_version": RPC_VERSION,
                            "job_id": job.id,
                            "dispatch_id": job.dispatch_id,
                            "exit_code": background.exit_code or 0,
                            "wall_ms": background.wall_ms or 0,
                            "ended": background.ended or "exited",
                            "observed": job.observed,
                        }
                    )
            except Exception as error:  # noqa: BLE001 - the socket may be gone
                _log.warning("could not report job %s: %s", job.id, error)

        self._jobs.on_settled = settled
        try:
            await self._handshake(connection)

            while True:
                message = await connection.recv()
                kind = message.get("type")
                if kind == "dispatch":
                    task = asyncio.create_task(
                        self._run_dispatch(message, connection, lock, inflight)
                    )
                    tasks.add(task)
                    task.add_done_callback(tasks.discard)
                elif kind == "cancel":
                    dispatch_id = str(message.get("dispatch_id"))
                    cancel = inflight.get(dispatch_id)
                    if cancel is not None:
                        cancel.set()
                    job = self._jobs.by_dispatch(dispatch_id)
                    if job is not None:
                        job.background.kill()
                elif kind == "error":
                    _log.warning("core error: %s", message.get("message", ""))
                    return
        finally:
            # A connection the core has lost is a dispatch nobody is waiting
            # for. Kill what is running rather than leaving it as an effect with
            # no record.
            for cancel in inflight.values():
                cancel.set()
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
            # After the dispatches, so none can detach into a registry that has
            # already been emptied. The core records these as ended with the
            # connection; there is no socket left to tell it on.
            self._jobs.on_settled = None
            await self._jobs.kill_all()
            await connection.close()
            if self._active_connection is connection:
                self._active_connection = None

    async def _handshake(self, connection: Connection) -> None:
        """Say who we are, and read what the appliance answers with.

        Four answers are possible and only one of them is silence-worthy:
        `welcome` is a link; a `version_mismatch` error names both ends and is
        terminal; any other `error` is a hello this appliance would not take;
        and a close before either means an appliance older than the version
        payload, which can only be reported as "one of these needs updating"
        (D111). The last is not retried either — a bare `4400` will be a bare
        `4400` on every attempt.
        """

        self._link.connecting()
        await connection.send(
            hello_payload(
                machine=self._machine,
                home=self._home,
                drops=self._drops,
                tools=self._host.names(),
                tool_digests=self._host.tool_digests(),
            )
        )
        try:
            first = await connection.recv()
        except LinkClosed as closed:
            if closed.code == 4406:
                self._link.refused(None)
                raise Refused(
                    "the appliance refused this client's protocol version"
                ) from closed
            if closed.code == 4400:
                self._link.refused(None)
                raise Refused(
                    "the appliance closed the handshake without saying why"
                ) from closed
            if closed.code == 4401:
                self._link.signed_out()
                raise Refused("not signed in to the appliance") from closed
            if closed.code == 4403:
                self._link.signed_out()
                raise Refused("the appliance wants this account's password changed") from closed
            raise

        kind = first.get("type")
        if kind == "welcome":
            rpc = first.get("rpc_version")
            # What the core recorded, echoed back. A disagreement is worth a line
            # in the log rather than a refusal: the record is the core's, and a
            # client that argued with it would be asserting an identity the
            # appliance does not check anyway (D112). But two answers to "which
            # computer is this" is exactly the kind of quiet split that makes a
            # record untrustworthy, so it is said out loud.
            recorded = first.get("machine")
            if isinstance(recorded, dict) and recorded.get("label") not in (
                None,
                self._machine,
            ):
                _log.warning(
                    "the appliance recorded this computer as %s, not %s",
                    recorded.get("label"),
                    self._machine,
                )
            self._link.connected(
                release=first.get("release") if isinstance(first.get("release"), str) else None,
                rpc=rpc if isinstance(rpc, int) and not isinstance(rpc, bool) else None,
                accepted=rpc_versions(first.get("rpc_versions")),
            )
            _log.info("connected to the appliance")
            return

        if kind == "error" and first.get("code") == "version_mismatch":
            self._link.refused(
                first.get("versions") if isinstance(first.get("versions"), dict) else None
            )
            raise Refused(str(first.get("message") or "the appliance refused this client"))

        self._link.refused(None)
        raise Refused(str(first.get("message") or "the appliance refused this client's hello"))

    async def watch_build(self, restart: asyncio.Event, *, interval: float = 30.0) -> None:
        """Exit into a package that was installed under this process (D111).

        A package replaces the files; nothing restarts a per-user unit, so
        without this the new code is installed and not running until the person
        logs out. `apt` and a macOS `.pkg` both leave the process running on the
        code it imported; launchd and systemd both leave it alone until it exits.
        The check waits for `idle`: a restart kills every job on the way out
        (D98), and an update is not a reason to kill a build someone started.
        """

        if not self._build_id:
            return
        # Only an install whose tree can change under it has anything to watch. A
        # Nix client has no file to compare against — home-manager restarts it
        # with the session, which is the same outcome by a different route — and
        # a timer on every laptop is a cost with no benefit.
        if not installed_build_id():
            return
        while True:
            await asyncio.sleep(interval)
            installed = installed_build_id()
            if not installed or installed == self._build_id:
                continue
            if not self.idle:
                continue
            self._link.updating(installed)
            # Long enough for the page's poll to see the state before the
            # process goes; the window reconnects on its own afterwards.
            await asyncio.sleep(0.5)
            restart.set()
            return

    @staticmethod
    def _path_argument(args: dict[str, Any], cwd: str | None) -> str | None:
        """The real path an edit/read names, or None when it names no path."""

        value = args.get("path")
        if not isinstance(value, str) or not value:
            return None
        candidate = value if os.path.isabs(value) else os.path.join(cwd or os.getcwd(), value)
        return os.path.realpath(candidate)

    @staticmethod
    def _stamp(path: str) -> tuple[int, int] | None:
        """The file's identity for a stale-read check, or None if it is gone."""

        try:
            stat = os.stat(path)
        except OSError:
            return None
        return stat.st_mtime_ns, stat.st_size

    def _remember_read(
        self, session_id: str | None, arguments: dict[str, Any], cwd: str | None
    ) -> None:
        path = self._path_argument(arguments, cwd)
        if path is None:
            return
        stamp = self._stamp(path)
        if stamp is not None:
            self._reads[(session_id, path)] = stamp

    def _refuse_stale_read(
        self, session_id: str | None, arguments: dict[str, Any], cwd: str | None
    ) -> None:
        """Refuse an edit whose file moved since this session last read it.

        `fs_edit` matches text, so a stale anchor usually fails later with
        “does not appear” and costs a retry anyway. Refusing before the tool
        runs makes the cause explicit and keeps the retry cheap: read the file,
        then edit the bytes that are actually there.
        """

        path = self._path_argument(arguments, cwd)
        if path is None:
            return
        recorded = self._reads.get((session_id, path))
        if recorded is None:
            return
        current = self._stamp(path)
        if current is not None and current != recorded:
            raise StaleRead(
                f"{path} changed after this session read it. Read the file again "
                "with fs_read, then make the edit against what is there now."
            )

    async def _run_dispatch(
        self,
        message: dict[str, Any],
        connection: Connection,
        lock: asyncio.Lock,
        inflight: dict[str, asyncio.Event],
    ) -> None:
        dispatch_id = str(message.get("dispatch_id", ""))
        tool = str(message.get("tool", ""))
        args = message.get("args")
        out = _Out(connection, lock, dispatch_id)
        cancel = asyncio.Event()
        inflight[dispatch_id] = cancel
        arguments = args if isinstance(args, dict) else {}
        session = message.get("session_id")
        session_id = session if isinstance(session, str) and session else None
        addressed = message.get("machine")
        if isinstance(addressed, str) and addressed != self._machine:
            # The core aimed this at another computer and it arrived here. That
            # is a routing bug on the core's side, and the one thing this
            # connection must not do with it is run the command: an `rm` meant
            # for `dgx` executed on a laptop is the failure the machine field
            # exists to make impossible, so it stops here instead.
            await out.error(
                "wrong_machine",
                f"this dispatch is for {addressed!r}; this computer is {self._machine!r}",
            )
            inflight.pop(dispatch_id, None)
            return
        try:
            daemon_tool = self._host.daemon_tool(tool)
            if daemon_tool is not None:
                # Before the work, not after. A look can wait ten minutes, and
                # the core gives up at five seconds without a `started` frame
                # (D15) — which would fail the dispatch and leave the model
                # believing it had lost a job it can still see.
                await out.started(None)
                wait_ms = min(
                    _int(message.get("wait_ms"), daemon_tool.wait_ms), daemon_tool.lifetime_ms
                )
                if tool == "job_output":
                    exit_code, text = await job_output(
                        self._jobs,
                        arguments,
                        session_id=session_id,
                        wait_ms=wait_ms,
                        cancel=cancel,
                    )
                elif tool == "job_kill":
                    exit_code, text = await job_kill(
                        self._jobs, arguments, session_id=session_id
                    )
                else:
                    await out.error("unknown_tool", f"this client does not run {tool}")
                    return
                await out.answer(exit_code, text)
                return

            # A toolkit tool: check the program it needs, and have its host
            # starting before the tool dials it. Before `command`, so a missing
            # program is refused rather than spawned to fail (D101).
            host = self._host.host_for(tool)
            if host is not None:
                if self._hosts is None:
                    await out.error("spawn_failed", f"this client starts no host for {tool}")
                    return
                self._hosts.ensure(host)
            command = self._host.command(
                tool,
                arguments,
                dispatch_id=dispatch_id,
                cwd=message.get("working_dir"),
                wait_ms=message.get("wait_ms"),
                lifetime_ms=message.get("lifetime_ms"),
                surfaces=message.get("surfaces"),
            )
            if command is None:
                await out.error("unknown_tool", f"this client does not run {tool}")
                return
            cwd = message.get("working_dir")
            working_dir = cwd if isinstance(cwd, str) and cwd else None
            if tool == "fs_edit":
                self._refuse_stale_read(session_id, arguments, working_dir)
            outcome = await self._executor.run(
                command,
                _Sink(out),
                cancel=cancel,
                # Only a dispatch a session owns can become a job: a job is
                # found by its session, and one with none could never be
                # looked at or stopped.
                admit=self._jobs.admit if session_id is not None else None,
            )
            if outcome.background is not None:
                job = self._jobs.add(
                    outcome.background,
                    dispatch_id=dispatch_id,
                    session_id=session_id or "",
                    tool=tool,
                    args=arguments,
                )
                await out.detached(job, outcome)
                return
            if outcome.exit_code == 0 and tool in ("fs_read", "fs_edit", "fs_write"):
                self._remember_read(session_id, arguments, working_dir)
            await out.result(outcome)
        except MissingProgram as missing:
            # Named, with the program and where to get it, so the model can tell
            # the person what to install instead of guessing at a failure.
            await out.error("missing_program", str(missing))
        except PathOutsideSurface as refused:
            # The core decided the account may reach somewhere else. Reporting
            # it as a named refusal is what lets the model ask for the right
            # path instead of retrying the same one.
            await out.error("outside_surface", str(refused))
        except StaleRead as stale:
            await out.error("stale_read", str(stale))
        except OSError as error:
            # The process never ran, which is a different thing from running and
            # failing: there is no exit status to report.
            await out.error("spawn_failed", str(error))
        except Exception as error:  # noqa: BLE001 - report, never die on one dispatch
            _log.exception("dispatch %s failed", dispatch_id)
            await out.error("internal", str(error))
        finally:
            inflight.pop(dispatch_id, None)


def _int(value: object, default: int) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return default
