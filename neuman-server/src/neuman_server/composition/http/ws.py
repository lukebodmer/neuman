"""WebSocket bridge: stream one branch's turn out, feed its inbox in.

This is the transport half of docs/decisions.md D12. The turn runs as an asyncio task; the
receive loop runs concurrently and posts into the branch's inbox. Neither blocks
the other, so a message arriving mid-turn is *delivered* rather than dropped —
which is precisely what v1 could not do, because its approval waited on a
`concurrent.futures.Future` inside a worker thread and anything else arriving
meanwhile was discarded.

A socket is opened for a **branch**, not a session: the branch is the transcript
the turn appends to, and two branches of one session may have turns running at
once — that is what a fork is for. The session owns the title and the rail row;
the branch owns the settings and the log.

The socket carries four inbound kinds — `message` (start a turn), `approval`,
`steer`, `interrupt` — and streams the harness's events out verbatim. A socket
that asks where to resume (`?after=`) is also a *watcher*: it is sent a `resume`
frame carrying the buffer of the branch's in-flight step, and then every frame
the branch emits, whichever socket started the turn (D113). The turn belongs to
the branch while at least one socket is attached to it: any of them may steer or
stop it, and the last one leaving is the Stop (D119).

Authentication happens on the upgrade: the cookie is checked, and Origin is
checked explicitly because browsers do not apply CORS to WebSockets.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from ...adapters.persistence import (
    AccountStore,
    AgentSessionStore,
    AuditStore,
    BranchStore,
    EventStore,
    GrantStore,
    ImageStore,
    SessionStore,
    UsageStore,
)
from ...decision.harness import Actor, Harness, HarnessConfig, ServerNativeResult
from ...decision.harness.inbox import InboxMessage
from ...decision.identity import resolve_session
from ...decision.policy.ops import preview_policy
from ...foundation import get_logger
from ..tasks import task_chat_prompt, task_tool
from ..workspace_chat import WORKSPACE_CONTEXT_MAX_CHARS, workspace_chat_prompt
from .deps import COOKIE_NAME, machine_facts

if TYPE_CHECKING:  # pragma: no cover
    from starlette.websockets import WebSocket

__all__ = ["ws_routes"]

_log = get_logger("neuman.server.http.ws")

_INBOUND = frozenset({"message", "approval", "steer", "interrupt"})


def ws_routes() -> list[Any]:
    from starlette.routing import WebSocketRoute

    return [WebSocketRoute("/ws/branches/{branch_id}", _branch_socket)]


async def _attach(
    websocket: WebSocket, services: Any, branch_id: str
) -> tuple[asyncio.Queue[dict[str, Any] | None] | None, asyncio.Task[None] | None]:
    """Register this socket on the branch's feed, and tell a watcher where to start.

    A socket asks by naming its cursor (`?after=`). The value is the caller's
    own bookkeeping and is not trusted: the answer is the feed's position, which
    is derived from rows the core wrote. Its *presence* is what opts in, which
    is what keeps this additive — a client that does not ask sees exactly the
    frames it saw in 0.1.0, and a client that does is a watcher (D113).

    Returns `(None, None)` for a socket that did not ask. Either way the branch
    gets a feed: the buffer is what a later watcher catches up from, and it has
    to be filling from the turn's first frame rather than from the first reader.
    """

    async with services.database.connection() as conn:
        head = await EventStore(conn).head(branch_id)
    if websocket.query_params.get("after") is None:
        services.feeds.attach(branch_id, head)
        return None, None

    queue, from_seq, frames, complete = services.feeds.join(branch_id, head)
    turn = services.running_turn(branch_id)
    # The state a window would otherwise learn from the working-set poll, up to
    # four seconds later: whether a turn is running, and whether it is waiting on
    # a person. One field rather than a boolean beside it — two facts that always
    # agree are two chances to disagree.
    pending = turn.inbox.pending() if turn is not None else []
    try:
        await websocket.send_json(
            {
                "type": "resume",
                "from_seq": from_seq,
                "state": "idle" if turn is None else ("approval" if pending else "running"),
                "complete": complete,
                "frames": frames,
            }
        )
    except Exception:
        services.feeds.leave(branch_id, queue)
        # `join` attached this socket before the handshake was sent. The caller
        # has not returned, so its `finally` cannot be the one to unwind it.
        if services.feeds.detach(branch_id) == 0:
            services.cancel_turn(branch_id)
        raise

    return queue, asyncio.create_task(_drain(websocket, queue))


async def _drain(websocket: WebSocket, queue: asyncio.Queue[dict[str, Any] | None]) -> None:
    """Send this branch's frames to one socket, in order, until it goes away.

    A `None` in the queue is the feed's tombstone: this reader fell behind and
    was dropped rather than allowed to stall the turn (`feeds.py`). Closing with
    4408 tells the window to come back and ask for a fresh resume, which is the
    only correct way to rejoin a stream that has moved on.
    """

    try:
        while True:
            frame = await queue.get()
            if frame is None:
                await websocket.close(code=4408)
                return
            await websocket.send_json(frame)
    except Exception:  # noqa: BLE001 - a closed socket is the normal exit
        # Close so the receive loop wakes. That loop is where a turn's ownership
        # lives, so a *watcher's* dead socket cannot stop a turn it never owned.
        try:
            await websocket.close(code=1011)
        except Exception:  # noqa: BLE001 - already closed is the same outcome
            pass


async def _branch_socket(websocket: WebSocket) -> None:
    services = websocket.app.state.services
    branch_id = websocket.path_params["branch_id"]

    if not _origin_ok(websocket, services.settings):
        await websocket.close(code=4403)
        return

    token = websocket.cookies.get(COOKIE_NAME)
    if not token:
        await websocket.close(code=4401)
        return

    async with services.database.connection() as conn:
        principal = await resolve_session(
            token,
            sessions=SessionStore(conn),
            accounts=AccountStore(conn),
        )
        if principal is None:
            await websocket.close(code=4401)
            return
        if principal.must_change_password:
            # The password change is an HTTP act; a socket opened before it
            # would be a way around the block.
            await websocket.close(code=4403)
            return

        # `visible_to` rather than `owned_by`: a branch of a session the user
        # removed is not reconnectable, so a tab holding a stale id gets 4404
        # ("no such branch") instead of resuming a conversation the user took
        # off their list on another device. Removal also stops the turn that
        # was running (D63, D147), so there is nothing left for a stale socket
        # to reconnect to.
        branch = await BranchStore(conn).visible_to(branch_id, principal.account_id)
        if branch is None:
            await websocket.close(code=4404)
            return

    await websocket.accept()
    inbox = services.inbox_for(branch_id)
    turn: asyncio.Task[Any] | None = None
    # `None` for a socket that did not ask for the handshake: it is the socket
    # that owns a turn and nothing else, exactly the behaviour that shipped in
    # 0.1.0. A socket that named its cursor is also a watcher, and its frames
    # arrive through the branch's feed rather than from the turn (D113).
    queue: asyncio.Queue[dict[str, Any] | None] | None = None
    sender: asyncio.Task[None] | None = None
    # Whether this socket is counted on the branch's feed. `_attach` unwinds its
    # own half-failure, so only a socket that got past it may decrement the
    # count — otherwise a failed upgrade would take a reader off a branch it
    # never joined and could stop a turn somebody else is watching (D119).
    attached = False

    try:
        queue, sender = await _attach(websocket, services, branch_id)
        attached = True
        while True:
            message = await websocket.receive_json()
            kind = message.get("type")
            if kind not in _INBOUND:
                await websocket.send_json({"type": "error", "code": "unknown_message"})
                continue

            if kind == "message":
                # One turn per *branch*, not per socket (D63). A second connection
                # on the same branch must not start a second turn while the first
                # is mid-dispatch: its request would project the first turn's
                # assistant message before that turn has written its `tool`
                # replies, and every provider refuses the half-answered history
                # (N179). The turn's life is the branch's while any socket is
                # attached, so the registry below is also what the `finally`
                # consults when the last reader leaves (D119).
                if services.running_turn(branch_id) is not None:
                    await websocket.send_json(
                        {
                            "type": "error",
                            "code": "turn_in_flight",
                            "message": (
                                "a turn is already running in this branch; "
                                "wait for it to finish"
                            ),
                        }
                    )
                    continue
                inbox.clear_interrupt()
                turn = asyncio.create_task(
                    _run_turn(
                        websocket,
                        services,
                        principal,
                        branch_id,
                        message,
                        inbox,
                        watching=queue is not None,
                    )
                )
                # The session id and the account id travel with the turn so the
                # rail can answer "what is this account running" without a query
                # per poll, and the inbox travels with it because that is the
                # one a blocked turn is actually waiting on (D63).
                services.begin_turn(
                    branch_id,
                    account=principal.name,
                    account_id=principal.account_id,
                    session_id=branch.session_id,
                    machine=branch.machine,
                    inbox=inbox,
                    task=turn,
                )
            elif kind == "steer":
                # Shape-checked before it reaches the inbox: the frame comes
                # from the network surface, and an id the core cannot echo is
                # worse than no id at all — the window would keep a queued row
                # nobody answers (D1, D127). A frame without one is valid: a
                # client that has no pending row matches the echo on content.
                content = message.get("content")
                client_id = message.get("client_id")
                if not isinstance(content, str) or not content:
                    await websocket.send_json({"type": "error", "code": "invalid_request"})
                    continue
                if client_id is not None and (
                    not isinstance(client_id, str) or not 1 <= len(client_id) <= 64
                ):
                    await websocket.send_json({"type": "error", "code": "invalid_request"})
                    continue
                inbox.post(InboxMessage(kind=kind, payload=message))
            else:
                inbox.post(InboxMessage(kind=kind, payload=message))

    except Exception as exc:  # noqa: BLE001 - a disconnect is the normal exit
        _log.debug("websocket closed", fields={"branch": branch_id, "reason": str(exc)})
    finally:
        if sender is not None:
            sender.cancel()
        if queue is not None:
            services.feeds.leave(branch_id, queue)
        # The turn belongs to the branch while a window is attached to it, not
        # to the socket that sent the message (D119). Only the last reader
        # leaving is a Stop: a watcher's departure, or the sender's while another
        # window still holds the branch, cancels nothing. `detach` answers the
        # count after this socket is gone, which is why the decision is made
        # here rather than by the socket that happens to be closing.
        if attached and services.feeds.detach(branch_id) == 0:
            services.cancel_turn(branch_id)


# Long enough to be recognisable, short enough for a list row. A title is a
# label rather than a summary: the transcript is one click away, so the only job
# here is telling two sessions apart.
TITLE_MAX = 60


def _derive_title(message: str) -> str:
    """A session name from its opening message.

    Collapses whitespace so a pasted multi-line prompt does not become a title
    with newlines in it, and breaks on a word boundary when it can — a label cut
    mid-word reads as corrupted rather than truncated.
    """

    flat = " ".join(message.split())
    if len(flat) <= TITLE_MAX:
        return flat or "untitled"

    cut = flat[:TITLE_MAX]
    space = cut.rfind(" ")
    # Only honour a late space: an early one would leave a title of two words
    # when the limit allowed ten.
    if space > TITLE_MAX * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,.;:") + "…"


async def _run_turn(
    websocket: WebSocket,
    services: Any,
    principal: Any,
    branch_id: str,
    message: dict[str, Any],
    inbox: Any,
    *,
    watching: bool,
) -> None:
    """Run one turn in one branch, streaming its events to this socket.

    `watching` says this socket joined the branch's feed, so its frames reach it
    through the queue like every other reader's. A socket that did not ask is
    sent them directly, which is the 0.1.0 path and keeps an old client working
    beside a new one (D113).
    """

    content = message.get("content")
    model = message.get("model")
    if not isinstance(content, str) or not content or not isinstance(model, str) or not model:
        await websocket.send_json({"type": "error", "code": "invalid_request"})
        return

    # Optional: absent means the model's declared default. Shape-checked here
    # and *validated* in the harness, against the catalog entry — only the
    # resolved target knows which levels are real, and a surface that guessed
    # would be a second opinion about the catalog.
    reasoning = message.get("reasoning")
    if reasoning is not None and (not isinstance(reasoning, str) or not reasoning):
        await websocket.send_json({"type": "error", "code": "invalid_request"})
        return

    # Optional workspace snapshot supplied by the client with this turn (D168).
    # Shape-checked here like every inbound field; bounded because it is put in
    # the prompt, and ignored on a session not anchored to a workspace.
    raw_context = message.get("workspace_context")
    if raw_context is not None:
        if not isinstance(raw_context, str) or len(raw_context) > WORKSPACE_CONTEXT_MAX_CHARS:
            await websocket.send_json({"type": "error", "code": "invalid_request"})
            return
    workspace_context_input = raw_context

    task_id: str | None = None
    async with services.database.connection() as naming:
        branches = BranchStore(naming)
        # `visible_to`, not `owned_by`: a removed session accepts no new turn.
        # Removal cancels the turn that was running (D63, D147), and a stale
        # socket on another device must not start another one in a conversation
        # its owner has taken off their list. A turn already past this point
        # keeps writing through the row it holds; this is the start, not a
        # continuation.
        branch = await branches.visible_to(branch_id, principal.account_id)
        if branch is None:
            await websocket.send_json({"type": "error", "code": "not_found"})
            return
        store = AgentSessionStore(naming)
        # Name the session from the first message in any branch, if it has no
        # name yet. Derived rather than generated: asking the model for a title
        # costs a request per session and fails when the gateway is down.
        await store.title_if_unnamed(
            branch.session_id, principal.account_id, _derive_title(content)
        )
        account = await AccountStore(naming).by_id(principal.account_id)
        instructions = account.instructions if account is not None else ""
        # What the branch remembers for next time. Written before the turn so a
        # failure still leaves the choice the user made, and read by the next
        # open on any device. The frame remains the authority for *this* turn;
        # the row is the memory.
        await branches.set_model_reasoning(branch_id, model=model, reasoning=reasoning)
        session_row = await store.get(branch.session_id)
        task_id = session_row.task_id if session_row is not None else None
        workspace = session_row.workspace if session_row is not None else None
        branch = await branches.owned_by(branch_id, principal.account_id)
        if branch is None:  # the session was purged while this turn started
            await websocket.send_json({"type": "error", "code": "not_found"})
            return

    async def emit(event: dict[str, Any]) -> None:
        # Published first, always: a watcher may be attached while this socket
        # did not ask for the handshake, and a frame that skipped the feed would
        # be visible to one window and invisible to the rest (D113).
        services.feeds.publish(branch_id, event)
        if watching:
            return
        try:
            await websocket.send_json(event)
        except Exception:  # noqa: BLE001 - the client may have gone
            # This socket is gone, but the turn is not, if another window still
            # holds the branch. Its receive loop will unwind and the last-reader
            # rule decides (D119); posting an interrupt here would stop a turn
            # somebody else is watching. Only a branch with no reader at all is
            # a Stop from this path.
            if services.feeds.readers(branch_id) == 0:
                inbox.post(InboxMessage(kind="interrupt"))

    # Task chats carry the task's current record in the prompt (D167). Read once
    # per turn, outside the connection the harness holds for the turn, and only
    # for an anchored session; an ordinary chat pays no extra read.
    task_context = None
    if task_id is not None:
        task_context = await task_chat_prompt(
            services,
            account_id=principal.account_id,
            account=principal.name,
            task_id=task_id,
        )

    # A workspace chat's prompt carries the snapshot the client sent with this
    # turn (D168). The client reads its own extension data directory; the core
    # never touches it, and the snapshot is wrapped as untrusted by the builder.
    workspace_context = None
    if workspace is not None:
        workspace_context = workspace_chat_prompt(workspace, workspace_context_input)

    settings = services.settings

    async with services.database.connection() as conn:
        grants = GrantStore(conn)
        source = services.policy_source()

        # Where this turn runs. A branch always names a machine (D112): the
        # column is NOT NULL, and the only rows without one were written before
        # machines existed and were given one by `0004`, with the paths that
        # belonged to no identified computer cleared at the same time. There is
        # no adoption and no fallback here — an implicit "whichever client is
        # connected" is exactly what ran conversations on the wrong computer
        # (N186).
        machine = branch.machine

        # One read for the home, the drops and what the operator says is
        # installed on that machine. Live where it can be, the last hello where
        # it cannot, so a sleeping laptop composes the same policy as an awake
        # one.
        facts = await machine_facts(conn, services, principal, machine)

        async def policy_for(name: str):
            # Re-composed on every call, so a revocation lands mid-turn.
            return await preview_policy(
                name, source=source, directory=services.directory, grants=grants
            )

        harness = Harness(
            gateway=services.gateway,
            execution=services.execution,
            registry=services.registry,
            audit_repository=AuditStore(conn),
            event_repository=EventStore(conn),
            usage=UsageStore(conn),
            images=ImageStore(conn),
            policy_for=policy_for,
            # The catalog lookup, over the runtime baseline (D35). Resolved per
            # turn, so a model an administrator adds or edits is used on the
            # next turn without a restart.
            resolve_model=services.model_catalog().resolve,
            config=HarnessConfig(
                tool_wait_ms=settings.tool_wait_ms,
                approval_timeout_s=settings.approval_timeout_s,
                max_tokens=settings.max_tokens,
                operator_prompt=services.operator_prompt,
                agent_name=services.agent_name,
                build_id=settings.build_id,
            ),
            context=services.context,
            server_native=_server_native_handlers(conn, branch_id, services),
            emit=emit,
            audit_mirror=settings.audit_mirror_path,
        )

        await harness.run_turn(
            branch_id=branch_id,
            session_id=branch.session_id,
            actor=Actor(
                account_id=principal.account_id,
                name=principal.name,
                machine=machine,
                machine_notes=facts.notes,
                home=facts.home,
            ),
            message=content,
            model=model,
            inbox=inbox,
            working_dir=branch.working_dir,
            attachments=list(branch.attachments),
            account_prompt=instructions,
            task_context=task_context,
            workspace_context=workspace_context,
            reasoning=reasoning,
            approval=branch.approval,
            tool_selection=branch.tool_selection,
        )


def _server_native_handlers(conn: Any, current_branch: str, services: Any) -> dict[str, Any]:
    """Tools the core answers itself, never dispatching (docs/decisions.md D13).

    Three tools, all *user-facing*: `session_query` reads the person's own
    sessions, `canvas` validates and records one model-authored document per
    branch, and `tasks` reads their tasks and prepares an editor draft (D167).
    An admin reading anyone's sessions goes through `neuman-admin session`,
    which is the one admin surface — so there is no second implementation here
    and no wider scope to gate.

    `session_query` is branch-aware. A model asking about "this conversation"
    means the branch it is running in, which is why the handler is built with
    that branch: omitting `branch` answers for it. Naming another branch of the
    same account is allowed — the scope is the actor's own rows either way.
    `tasks` is anchored to the conversation's task too, when it has one: `get`,
    `runs`, `step` and `propose` default their `task_id` to it.
    """

    import json

    from ...decision.ops import canvas as canvas_ops
    from ...decision.ops import sessions as session_ops

    async def canvas(actor: Actor, args: dict[str, Any], branch_id: str) -> ServerNativeResult:
        """The branch's one generated page: validate it, and read it back.

        The canvas document is model output, so it belongs in the tool call the
        log already records. This handler only decides whether the call is
        well-formed and what revision it is; it never touches the browser or
        the client's disk. A canvas asset later passes through the client's own
        `fs_read` path check, not this handler.
        """

        del actor  # The branch was resolved for this actor before the turn began.
        events = await EventStore(conn).read(branch_id, kinds=("tool_proposal", "tool_result"))
        try:
            outcome = canvas_ops.show(args, events)
        except canvas_ops.CanvasError as exc:
            return ServerNativeResult(f"error: {exc}")
        return ServerNativeResult(outcome.content, canvas=outcome.canvas)

    async def session_query(actor: Actor, args: dict[str, Any], branch_id: str) -> str:
        branches = BranchStore(conn)
        action = args.get("action") or "list"

        if action in ("events", "event", "kinds"):
            wanted = str(args.get("branch") or current_branch)
            # Scoped by account, so someone else's branch is indistinguishable
            # from one that does not exist. A refusal that distinguished them
            # would be a probe for ids.
            branch = await branches.owned_by(wanted, actor.account_id)
            if branch is None:
                return json.dumps({"error": "branch not found"})

            store_events = EventStore(conn)

            if action == "kinds":
                return json.dumps(
                    session_ops.kinds(await store_events.summary(wanted), branch_id=wanted)
                )

            if action == "event":
                try:
                    seq = int(args.get("seq", -1))
                except (TypeError, ValueError):
                    return json.dumps({"error": "seq must be an integer"})
                return json.dumps(
                    session_ops.event(
                        await store_events.at_seq(wanted, seq),
                        branch_id=wanted,
                        seq=seq,
                    )
                )

            try:
                last = int(args["last"]) if args.get("last") is not None else None
                after = int(args.get("after", 0))
                limit = int(args.get("limit", 50))
            except (TypeError, ValueError):
                return json.dumps({"error": "last, after and limit must be integers"})

            kind = args.get("kind")
            return json.dumps(
                session_ops.events(
                    await store_events.window(
                        wanted,
                        kinds=session_ops.split_kinds(str(kind) if kind else None),
                        last=last,
                        after=after,
                        limit=limit,
                    ),
                    branch_id=wanted,
                )
            )

        # By creation. The rail's chosen order and its pins are the reader's
        # statements about their own list; a tool answering "what sessions do I
        # have" has no rail to read them from, and a stable order is worth more
        # there than one that follows a preference.
        rows = await AgentSessionStore(conn).list_for_account(actor.account_id, sort="created")
        out = []
        for row in rows:
            out.append(
                {
                    "id": row.id,
                    "title": row.title,
                    "created_at": row.created_at.isoformat(),
                    "branches": [
                        {
                            "id": item.id,
                            "created_at": item.created_at.isoformat(),
                            "forked_from": item.forked_from,
                            "first_message": item.first_message,
                        }
                        for item in await branches.list_for_session(row.id)
                    ],
                }
            )
        return json.dumps({"sessions": out})

    async def tasks(actor: Actor, args: dict[str, Any], branch_id: str) -> ServerNativeResult:
        """Read the account's tasks and validate a proposed editor draft.

        The current task is resolved from the branch's session rather than from
        a client-supplied argument, so a fork or another device still defaults to
        the same conversation anchor. Ownership of every task named is checked in
        `task_tool` against the actor's account id.
        """

        current_task_id = None
        branch = await BranchStore(conn).owned_by(branch_id, actor.account_id)
        if branch is not None:
            session = await AgentSessionStore(conn).owned_by(
                branch.session_id, actor.account_id
            )
            if session is not None and session.task_run_id is None:
                current_task_id = session.task_id
        content, structured = await task_tool(
            services,
            account_id=actor.account_id,
            account=actor.name,
            machine=actor.machine,
            args=args,
            current_task_id=current_task_id,
        )
        return ServerNativeResult(content, structured=structured)

    return {"canvas": canvas, "session_query": session_query, "tasks": tasks}


def _origin_ok(websocket: WebSocket, settings: Any) -> bool:
    """Check Origin on the upgrade; browsers do not apply CORS to WebSockets."""

    origin = websocket.headers.get("origin")
    if origin is None:
        # A non-browser client. The session cookie still governs.
        return True
    if origin in settings.allowed_origins:
        return True
    host = websocket.headers.get("host")
    return bool(host and origin.endswith(f"//{host}"))
