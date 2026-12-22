"""A user's own sessions, their branches, and the fork that makes one.

Every query is scoped by the session's `account_id` at the repository, not by a
check in this file — `owned_by` either returns the row or does not exist for this
caller. A scope that lives in the query cannot be forgotten by a new route.

A **session** is the rail row; a **branch** is one transcript inside it. The
routes split along that line: `/api/sessions` names what the list shows and what
carries a title, a pin and a removal; `/api/branches` names a transcript and the
settings its next turn runs with. A fork is a branch of the session it came
from, so it never appears as a second row.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from ...adapters.persistence import (
    SESSION_SCOPES,
    SESSION_SORTS,
    AgentSessionStore,
    AuditStore,
    BranchStore,
    EventStore,
    GrantStore,
    ImageStore,
    MachineStore,
    TaskStore,
)
from ...adapters.persistence.machines import MACHINE_LABEL
from ...decision.harness import PROJECTION_KINDS, project
from ...decision.ops import fork as fork_op
from ...decision.policy import gate
from ...decision.policy.fragments import AUTO_ACCEPT_MODES, auto_accept_rank
from ...decision.policy.ops import preview_policy
from ...decision.policy.paths import attachable, expand_paths, within_reach
from ..tasks import TASK_CHAT_TOOLS
from ..workspace_chat import (
    RESERVED_WORKSPACES,
    WORKSPACE_ID,
    workspace_chat_title,
    workspace_chat_tools,
)
from .deps import (
    Unauthorized,
    connection,
    machine_facts,
    require_csrf,
    require_principal,
    services_of,
)

if TYPE_CHECKING:  # pragma: no cover
    from starlette.requests import Request
    from starlette.responses import Response

__all__ = ["session_routes"]

# One cap for every route that accepts a title. The derived title caps itself at
# 60 for a list row; a hand-chosen one gets this much room because someone typing
# it has a reason. Two constants for one concept would mean a title one route
# accepts and another truncates.
_MAX_TITLE = 200

# Attachments are paths the model is told about in every system prompt, so the
# cost of a long list is paid on every turn of the conversation. A dozen files is
# a working set; a hundred is someone using the field as a file manager.
_MAX_ATTACHMENTS = 12

# The longest filter string accepted. A type-ahead sends a request per
# keystroke, and a query longer than this is not a filter anyone typed into a
# sidebar — it is a paste, and `plainto_tsquery` would spend the time tokenising
# it to return nothing.
_MAX_QUERY = 128


def session_routes() -> list[Any]:
    from starlette.routing import Route

    return [
        # The account's working set, which is what the rail's Active section
        # draws (D63). Its own path rather than a view of `/api/sessions/{id}`:
        # it answers about what is happening rather than about what is stored,
        # and `/api/sessions/active` would be read as a session id by the route
        # below it.
        Route("/api/active", _active, methods=["GET"]),
        Route("/api/sessions", _list_sessions, methods=["GET"]),
        Route("/api/sessions", _create_session, methods=["POST"]),
        Route("/api/sessions/{session_id}", _get_session, methods=["GET"]),
        Route("/api/sessions/{session_id}", _patch_session, methods=["PATCH"]),
        Route("/api/sessions/{session_id}", _close_session, methods=["DELETE"]),
        Route("/api/sessions/{session_id}/remove", _remove_session, methods=["POST"]),
        # Opening a session is reading it, in every window (D63).
        Route("/api/sessions/{session_id}/read", _mark_read, methods=["POST"]),
        # Every path the account's conversations attach, which is what the
        # client sweeps its dropped files against (D102).
        Route("/api/attachments", _attachments, methods=["GET"]),
        Route("/api/branches/{branch_id}", _patch_branch, methods=["PATCH"]),
        # What a blocked branch is asking, so a window that did not start the
        # turn can draw the same card and answer it (D63). Its own read rather
        # than a field on the session, because it is the only thing here that is
        # not derived from the log and changes while a turn runs.
        Route("/api/branches/{branch_id}/pending", _pending, methods=["GET"]),
        Route("/api/branches/{branch_id}/fork", _fork_branch, methods=["POST"]),
        Route(
            "/api/branches/{branch_id}/tools/{tool_call_id}/image",
            _tool_image,
            methods=["GET"],
        ),
        Route(
            "/api/branches/{branch_id}/tools/{tool_call_id}/canvas-source",
            _canvas_source,
            methods=["GET"],
        ),
    ]


def _session_json(row: Any, *, snippet: str = "") -> dict[str, Any]:
    body = {
        "id": row.id,
        "title": row.title,
        "created_at": row.created_at.isoformat(),
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        # When the row was last touched, which is what the `used` ordering sorts
        # by and what the client puts on the row and in its date heading. The
        # client does not compute it: the order and the date drawn beside a row
        # must be one fact, and the server is the only side that knows it.
        "last_activity": (row.last_activity or row.created_at).isoformat(),
        # The newest prompt in the session, which is the active rail's order key
        # (D63, D175). Additive beside `last_activity`: one is the person's last
        # input, the other is everything said or done for the history dates.
        "last_input": (getattr(row, "last_input", None) or row.created_at).isoformat(),
        # Null when not pinned. The client draws a pinned section from this
        # rather than from its own list of ids.
        "pinned_at": row.pinned_at.isoformat() if row.pinned_at else None,
        # How many transcripts this conversation has, and which one opening the
        # row shows. The branch's settings are read with the branch, not here.
        "branch_count": row.branch_count,
        "open_branch_id": row.open_branch_id,
        # The task a Tasks workspace conversation is anchored to; null for an
        # ordinary chat. The client uses it to keep the task's chat panel on
        # the session it opened, and to find the row after another window
        # created it (D167).
        "task_id": getattr(row, "task_id", None),
        # The extension workspace the conversation is anchored to; null for an
        # ordinary chat (D168). The client uses it to attach its workspace's
        # local data snapshot to each turn.
        "workspace": getattr(row, "workspace", None),
        # The computer whose workspace data the chat belongs to, shown beside a
        # workspace chat so two computers' conversations are distinguishable
        # (D168, D176).
        "workspace_machine": getattr(row, "workspace_machine", None),
    }
    # Only when searching, and only when the match was in the conversation: a
    # title-only hit has no fragment to show and an empty string would render as
    # a blank second line.
    if snippet:
        body["snippet"] = snippet
    return body


def _pending_json(item: Any) -> dict[str, Any]:
    """One waiting call, shaped for the card the client already knows how to draw.

    The names are the frame's (`tool`, `arguments`, `preview`) rather than the
    inbox's, because the client has exactly one renderer for an approval card and
    it was written against `tool_approval_required`. A second shape would be a
    second description of the same card.
    """

    return {
        "tool_call_id": item.tool_call_id,
        "tool": item.tool,
        "arguments": item.arguments,
        # Null when the write could not be resolved. The card still asks: an
        # approval must be answerable when its preview is not (N97).
        "preview": item.preview,
    }


def _branch_json(
    row: Any,
    cost: dict[str, Any] | None = None,
    last_usage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body = {
        "id": row.id,
        "session_id": row.session_id,
        "created_at": row.created_at.isoformat(),
        # Provenance: the branch this one inherited from, and the inclusive seq
        # it took. Null on the root branch.
        "forked_from": row.forked_from,
        "forked_from_seq": row.forked_from_seq,
        "inherited_event_count": row.inherited_event_count,
        "machine": row.machine,
        "working_dir": row.working_dir,
        "attachments": list(row.attachments),
        # `None` rather than a list when the user has not narrowed, so the client
        # can tell Select all from a selection that happens to name everything —
        # the first keeps tracking the registry, the second would not.
        "tool_selection": None if row.tool_selection is None else list(row.tool_selection),
        "model": row.model,
        "reasoning": row.reasoning,
        "approval": row.approval,
        # The first message said after the inherited prefix: the branch switcher
        # labels a fork with it. Null until the branch has said something.
        "first_message": row.first_message,
    }
    # What the branch has spent since 00:00 UTC, when anything of it could be
    # priced. Carried with the branch rather than left to the live stream so
    # the panel is there when a conversation is opened, not only after its
    # next step lands (D37). Absent, never zero, when nothing had a price.
    if cost is not None:
        body["cost_today"] = cost
    # The last model call's own reading — the counts, the window, the point
    # compaction fires — so the gauge is drawn on open. The `usage` frame says
    # the same things, but a frame is only spoken while a turn runs.
    if last_usage is not None:
        body["last_usage"] = last_usage
    return body


def _read_scope(request: Request) -> tuple[str, str | None, str | None] | None:
    """The listing scope, or ``None`` when one of its parts is malformed.

    The rail narrows to a workspace by an explicit scope rather than by a
    client-side filter: the listing is capped before it leaves the core, and
    filtering after that cap would show fewer rows than belong to the workspace
    (D176). Only `workspace` takes `workspace` and `machine`; the other scopes
    are fixed sets, so an unexpected argument is a bad request rather than a
    silently ignored one.
    """

    scope = (request.query_params.get("scope") or "all").strip()
    workspace = (request.query_params.get("workspace") or "").strip() or None
    machine = (request.query_params.get("machine") or "").strip() or None
    if scope not in SESSION_SCOPES:
        return None
    if scope == "workspace":
        if (
            workspace is None
            or not WORKSPACE_ID.fullmatch(workspace)
            or workspace in RESERVED_WORKSPACES
        ):
            return None
    elif workspace is not None or machine is not None:
        return None
    if machine is not None and not MACHINE_LABEL.fullmatch(machine):
        return None
    return scope, workspace, machine


async def _list_sessions(request: Request) -> Response:
    """This account's sessions, optionally filtered by what was said in them.

    One row per conversation, never one per branch. `?q=` searches across every
    branch and matches a deliberately-chosen title too. `?sort=` chooses the date
    the list is ordered by; the order is decided here because the listing is
    capped, exactly as D61 says. `?scope=` narrows to the workspace a rail shows:
    ordinary chats, Tasks chats, or one extension workspace and computer (D176).
    """

    from starlette.responses import JSONResponse

    query = (request.query_params.get("q") or "").strip()[:_MAX_QUERY]
    sort = request.query_params.get("sort") or "used"
    if sort not in SESSION_SORTS:
        return JSONResponse({"error": "invalid_request"}, status_code=400)
    scope = _read_scope(request)
    if scope is None:
        return JSONResponse({"error": "invalid_request"}, status_code=400)
    scope_name, workspace, machine = scope

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        store = AgentSessionStore(conn)
        if query:
            matches = await store.search_for_account(
                principal.account_id,
                query,
                sort=sort,
                scope=scope_name,
                workspace=workspace,
                machine=machine,
            )
        else:
            matches = [
                (row, "")
                for row in await store.list_for_account(
                    principal.account_id,
                    sort=sort,
                    scope=scope_name,
                    workspace=workspace,
                    machine=machine,
                )
            ]

    return JSONResponse(
        {"sessions": [_session_json(row, snippet=snippet) for row, snippet in matches]}
    )


async def _attachments(request: Request) -> Response:
    """Every path any of the account's conversations still attaches.

    The client deletes a file dropped on its window once nothing attaches it
    (D102), and only the core holds every branch's list. Paths, not just the
    dropped ones: the core does not know which directory a client keeps them
    in once it has disconnected, and the client filters its own.
    """

    from starlette.responses import JSONResponse

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)
        paths = await BranchStore(conn).attached_paths(principal.account_id)
    return JSONResponse({"attachments": paths})


async def _active(request: Request) -> Response:
    """The account's working set: what it is doing, and what it was just in.

    One answer for every window and every device, because every fact in it is
    the account's: a turn running in a branch (`Services.turns`), a session
    opened within the account's window (`read_at`), the last thing said in it
    (`last_activity`), and whether a reply is newer than the last look
    (derived from the log against `read_at`). The client draws this list in this
    order and adds `open` to the one it has on screen; everything else is
    `idle`, `running`, `needs you` or `finished` — the same in every window
    (D63).

    In this order: the person's last input — their newest message in the
    session (`last_input`), not opening it. Agent activity does not reorder
    rows, so two sessions working in the background no longer trade places as
    each thinks or calls a tool. The idle window still runs from the last thing done in the
    session (`last_activity`), which starts when a turn ends, not from the user
    message that began it (D175).

    A turn running *now* comes from the in-memory registry and is handed to the
    query, so it is present whatever the account's window says — including a
    window of zero, where the cutoff alone would match nothing — and carries the
    same derived fields and order key as every other row.

    What this deliberately does not say: which window holds a transcript, or
    what the turn has done step by step. Those arrive as frames on the socket
    that owns the turn (`GET /api/sessions/{id}` gives any window the log so
    far). A row here is a pointer, not a transcript.

    A GET, so it records nothing: reading your own work is not an act the chain
    has to answer for. The cross-account reads in the admin API are the ones
    that are audited.
    """

    from datetime import UTC, datetime, timedelta

    from starlette.responses import JSONResponse

    scope = _read_scope(request)
    if scope is None:
        return JSONResponse({"error": "invalid_request"}, status_code=400)
    scope_name, workspace, machine = scope

    services = services_of(request)

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        # One entry per session, and the most urgent branch wins when a fork is
        # running beside its source: the row can only say one thing.
        turns = services.live_turns(principal.account_id)
        live: dict[str, dict[str, Any]] = {}
        for turn in turns:
            current = live.get(turn["session_id"])
            if current is None or turn["state"] == "approval":
                live[turn["session_id"]] = turn

        store = AgentSessionStore(conn)
        window = timedelta(minutes=principal.active_minutes)
        cutoff = datetime.now(UTC) - window
        rows = list(
            await store.active_for_account(
                principal.account_id,
                cutoff=cutoff,
                running=tuple(live),
                scope=scope_name,
                workspace=workspace,
                machine=machine,
            )
        )

        dated = sorted(
            ((row.last_input or row.last_activity or row.created_at, row) for row in rows),
            key=lambda item: (item[0], item[1].id),
            reverse=True,
        )

        sessions = []
        for when, row in dated:
            turn = live.get(row.id)
            activity = max(row.last_activity or row.created_at, row.read_at or row.created_at)
            sessions.append(
                {
                    "id": row.id,
                    "title": row.title,
                    # Where to open it: the branch the work is in, else the one
                    # the session would open on anyway.
                    "branch_id": turn["branch_id"] if turn else row.open_branch_id,
                    "state": (
                        turn["state"] if turn else ("finished" if row.unread else "idle")
                    ),
                    "tool": turn["tool"] if turn else None,
                    # Where a running turn is executing, so the rail can say it
                    # before the session is opened. Only a live turn carries it:
                    # an idle row's machine is a fact about the branch the open
                    # view already names (D118).
                    "machine": turn["machine"] if turn else None,
                    "last_activity": (row.last_activity or row.created_at).isoformat(),
                    # The active list's order key: the person's last message or
                    # opening. Additive so older readers can keep using the
                    # field they already know (D175).
                    "last_input": when.isoformat(),
                    # When an idle row leaves Active: the later of its last turn
                    # activity and its opening plus the account's window. Sent
                    # rather than derived in the browser so every window shows
                    # the same figure; a running turn has no clock (D175).
                    "idle_until": (activity + window).isoformat(),
                }
            )

    return JSONResponse({"sessions": sessions})


async def _mark_read(request: Request) -> Response:
    """Say that this session has been read — by the account, everywhere.

    Email's rule, and the reason the watermark is a column rather than a flag in
    a browser: opening a session is the act, and it is the account's, so the
    next poll clears `finished` in every window and on every device (D63).

    A route rather than a field on `PATCH`, because there is no second value to
    state — nobody marks a session unread — which is the same distinction that
    makes removal a route and a pin a field.
    """

    from starlette.responses import JSONResponse

    session_id = request.path_params["session_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
            require_csrf(request, principal)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        if not await AgentSessionStore(conn).mark_read(session_id, principal.account_id):
            return JSONResponse({"error": "not_found"}, status_code=404)

    return JSONResponse({"ok": True})


async def _create_session(request: Request) -> Response:
    from starlette.responses import JSONResponse

    services = services_of(request)
    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
            require_csrf(request, principal)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        try:
            body = await request.json()
        except ValueError:
            body = {}

        title = body.get("title") if isinstance(body, dict) else None
        if title is not None and (not isinstance(title, str) or len(title) > _MAX_TITLE):
            return JSONResponse({"error": "invalid_request"}, status_code=400)

        raw_task = body.get("task_id") if isinstance(body, dict) else None
        if raw_task is not None and (not isinstance(raw_task, str) or not raw_task.strip()):
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        task_id = raw_task.strip() if isinstance(raw_task, str) else None

        raw_workspace = body.get("workspace") if isinstance(body, dict) else None
        if raw_workspace is not None:
            if not isinstance(raw_workspace, str) or not raw_workspace.strip():
                return JSONResponse({"error": "invalid_request"}, status_code=400)
            raw_workspace = raw_workspace.strip()
            if (
                not WORKSPACE_ID.fullmatch(raw_workspace)
                or raw_workspace in RESERVED_WORKSPACES
            ):
                return JSONResponse({"error": "invalid_request"}, status_code=400)
            if task_id is not None:
                return JSONResponse({"error": "invalid_request"}, status_code=400)
        workspace = raw_workspace

        # Where the conversation starts, and it is not optional. The window names
        # the machine — its own by default, but another it is granted is equally
        # a valid answer (D118) — and a window that cannot name one gets no
        # session. This used to fall back to "the account's most recently
        # connected client", which is how a session created at one computer came
        # to run its tools on another (N186); the fallback is gone rather than
        # narrowed.
        machine = body.get("machine") if isinstance(body, dict) else None
        if not isinstance(machine, str) or not MACHINE_LABEL.fullmatch(machine):
            return JSONResponse(
                {
                    "error": "invalid_request",
                    "detail": "a session must name the machine it runs on",
                },
                status_code=400,
            )

        # Enrolled, not merely well-formed: a label that no client of this
        # account has ever reported would create a conversation with nowhere to
        # run and a prompt naming a computer that does not exist.
        if await MachineStore(conn).get(principal.account_id, machine) is None:
            return JSONResponse(
                {
                    "error": "unknown_machine",
                    "detail": (
                        f"{machine!r} has never connected to this account. "
                        "Sign in from it first, or name one of the machines "
                        "this account has."
                    ),
                },
                status_code=400,
            )

        # The role's machine list is a ceiling on where a dispatch may run, and
        # `PATCH`/fork already refuse a move outside it. Creation is the same act
        # one step earlier: a session whose every tool call would be denied is
        # better refused than carried, and the refusal names the machines the
        # role does allow (D118).
        policy = await preview_policy(
            principal.name,
            source=services.policy_source(),
            directory=services.directory,
            grants=GrantStore(conn),
        )
        allowed = gate.check_machine(machine, policy)
        if not allowed.allowed:
            return JSONResponse(
                {"error": "machine_not_granted", "detail": allowed.detail},
                status_code=403,
            )

        task = None
        if task_id is not None:
            # A task chat is anchored to a task this account owns. Refused as
            # `not_found` for another account's task, so the route is not a
            # probe for task ids (D167).
            task = await TaskStore(conn).get_for_account(task_id, principal.account_id)
            if task is None:
                return JSONResponse({"error": "not_found"}, status_code=404)
            sessions = AgentSessionStore(conn)
            existing = await sessions.find_for_task(principal.account_id, task_id)
            if existing is not None:
                branch = await BranchStore(conn).open_for_session(existing.id)
                if branch is not None:
                    return JSONResponse(
                        {
                            **_session_json(replace(existing, open_branch_id=branch.id)),
                            "branch": _branch_json(branch),
                        }
                    )

        if workspace is not None:
            # A workspace chat is get-or-created per account, workspace and
            # computer: the extension's data lives on that computer and the
            # branch's tools run there (D168). The newest row wins if two
            # windows raced, exactly as for a task chat (D167).
            sessions = AgentSessionStore(conn)
            existing = await sessions.find_for_workspace(
                principal.account_id, workspace, machine
            )
            if existing is not None:
                branch = await BranchStore(conn).open_for_session(existing.id)
                if branch is not None:
                    return JSONResponse(
                        {
                            **_session_json(replace(existing, open_branch_id=branch.id)),
                            "branch": _branch_json(branch),
                        }
                    )

        if title is None and task is not None:
            # The task's name is the conversation's name until the person
            # renames it, so the Chat workspace row reads as what it is about.
            title = task.name
        elif title is None and workspace is not None:
            # Same idea for a workspace chat: the row says which workspace it
            # is about until the person renames it. The client sends the
            # extension's title when it has one, so this is the fallback.
            title = workspace_chat_title(workspace)

        session, branch = await AgentSessionStore(conn).create(
            account_id=principal.account_id,
            title=title,
            machine=machine,
            task_id=task_id,
            workspace=workspace,
            workspace_machine=machine if workspace is not None else None,
        )
        if task_id is not None:
            # A task chat starts narrowed to the tools that read the task and
            # propose a draft. This is a selection, never a grant: the policy
            # gate still intersects it, and the person may widen it in Chat.
            branches = BranchStore(conn)
            await branches.set_tool_selection(branch.id, TASK_CHAT_TOOLS)
            branch = await branches.get(branch.id) or branch
        elif workspace is not None:
            tools = workspace_chat_tools(workspace)
            if tools is not None:
                branches = BranchStore(conn)
                await branches.set_tool_selection(branch.id, tools)
                branch = await branches.get(branch.id) or branch

    # The session is the resource the caller created; its root branch rides
    # along because the socket it opens next is a branch, and a second GET to
    # learn that id would be a round trip for something already known.
    return JSONResponse(
        {**_session_json(session), "branch": _branch_json(branch)}, status_code=201
    )


async def _get_session(request: Request) -> Response:
    from starlette.responses import JSONResponse

    session_id = request.path_params["session_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        # `visible_to`, not `owned_by`: a session the user has removed is gone
        # from their view everywhere, including a tab that still holds its id.
        store = AgentSessionStore(conn)
        row = await store.visible_to(session_id, principal.account_id)
        if row is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        branches = BranchStore(conn)
        all_branches = await branches.list_for_session(session_id)
        wanted = request.query_params.get("branch")
        if wanted:
            branch = next((b for b in all_branches if b.id == wanted), None)
        else:
            # The branch with the newest activity: a fork just made, or the one
            # a message was last sent in. Re-read from the list so the branch
            # carries its `first_message`, which is what names it in the switcher.
            opened = await branches.open_for_session(session_id)
            branch = (
                next((b for b in all_branches if b.id == opened.id), opened)
                if opened is not None
                else None
            )
        if branch is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        store = EventStore(conn)
        events = await store.read(branch.id, kinds=PROJECTION_KINDS)
        # One query for the whole session rather than one per branch: the
        # switcher shows every branch, and each carries its own day's spend.
        spends = await store.spend_since([item.id for item in all_branches])
        costs = {branch_id: spend.to_json() for branch_id, spend in spends.items()}
        # The branch's last model call, from the row that recorded it. The gauge
        # has no other way to be there before the next turn: a `usage` frame is
        # only emitted while one runs, and the projection draws messages rather
        # than readings.
        last = next(
            (event for event in reversed(events) if event.kind == "response_final"), None
        )
        last_usage = None
        if last is not None and isinstance((last.payload or {}).get("usage"), dict):
            payload = last.payload
            last_usage = {
                "usage": payload["usage"],
                "context_tokens": payload.get("context_tokens"),
                "compacts_above": payload.get("compacts_above"),
            }
            # Added with D146. Omitted on rows written before it so a client
            # reading an old branch sees the shape it was written with; the
            # gauge falls back to `usage.prompt_tokens` for those.
            if payload.get("history_tokens") is not None:
                last_usage["history_tokens"] = payload["history_tokens"]
        # The row this projection can be trusted through, and the one a socket
        # resuming this branch must be cut at (D113). Equal to `max(seq)` on an
        # idle branch; on a running one it is the last durable boundary, so the
        # in-flight step is left to the live stream rather than drawn twice.
        resume_seq = services_of(request).feeds.resume_seq(
            branch.id, await store.head(branch.id)
        )
        row = replace(
            row,
            branch_count=len(all_branches),
            open_branch_id=branch.id,
        )

    return JSONResponse(
        {
            **_session_json(row),
            "branches": [_branch_json(item, costs.get(item.id)) for item in all_branches],
            "branch": _branch_json(branch, costs.get(branch.id), last_usage),
            # Where the live stream picks up: a window draws the projection, then
            # applies the frames the socket resumes it with, and no row appears
            # twice because both halves are cut here.
            "resume_seq": resume_seq,
            # The projection, not the raw log: this is what the model saw, which
            # is what a transcript should show. The browser also wants the tool
            # name, exit status and a write's diff, which `for_display` adds.
            "messages": project(events, for_display=True),
        }
    )


async def _pending(request: Request) -> Response:
    """The calls this branch's turn is blocked on, and what their cards say.

    The one read in the session surface that is not derived from the log: a
    pending approval exists only while a turn is waiting for it, and its preview
    is an act that did not happen and is deliberately not recorded. It is served
    from the turn's own inbox so a window that did not start the turn can draw
    the same card and answer it — the verdict is the account's, and the inbox is
    per branch, so any socket on the branch can already deliver one (D63, D12).

    Scoped like every other branch read: a branch of a session removed from this
    account's list is not reachable here either.
    """

    from starlette.responses import JSONResponse

    services = services_of(request)
    branch_id = request.path_params["branch_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        if await BranchStore(conn).visible_to(branch_id, principal.account_id) is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

    return JSONResponse(
        {"pending": [_pending_json(item) for item in services.pending_approvals(branch_id)]}
    )


async def _tool_image(request: Request) -> Response:
    """The picture an image tool produced, as bytes.

    A separate route rather than a field on the transcript, for the reason the
    WebSocket frame omits it: a screenshot is megabytes of base64, and neither
    every frame nor every reopen should pay for one. The client renders an
    `<img>` pointing here only for a card that says it has an image.

    Scoped like every other read: `visible_to` means a branch of a session
    removed from the user's list is not reachable here either. The image itself
    is rooted by the session, so a fork may show a picture its source produced.
    """

    from starlette.responses import JSONResponse, Response

    branch_id = request.path_params["branch_id"]
    call_id = request.path_params["tool_call_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        branch = await BranchStore(conn).visible_to(branch_id, principal.account_id)
        if branch is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        events = await EventStore(conn).read(branch_id, kinds=("tool_result",))
        image = _image_for(events, call_id)
        stored = (
            await ImageStore(conn).get(image["sha256"])
            if image and image.get("sha256")
            else None
        )

    if stored is None:
        return JSONResponse({"error": "not_found"}, status_code=404)

    return Response(
        content=stored.data,
        media_type=stored.media_type,
        # Private, so a shared cache cannot hold one user's picture; a short life
        # bounds how long a removed session's image stays fetchable from an
        # intermediary, without re-reading the log for every render.
        headers={"cache-control": "private, max-age=3600"},
    )


def _image_for(events: Any, call_id: str) -> dict[str, Any] | None:
    """The `image` half of the tool result with this call id, if any."""

    for event in events:
        if event.kind != "tool_result":
            continue
        if event.payload.get("tool_call_id") != call_id:
            continue
        image = event.payload.get("image")
        if isinstance(image, dict) and image.get("sha256"):
            return image
    return None


async def _canvas_source(request: Request) -> Response:
    """One completed canvas revision, as JSON rather than as an HTML document.

    The browser does not load this response into a frame. The client serves a
    fixed shell at the canvas URL and posts this document into it, which keeps
    the shell's policy in one place and lets the model's HTML be a full document
    without becoming the response's policy. The HTML is fetched only after the
    client has authenticated and the core has checked `visible_to`.

    The read surfaces travel with the source because the client is the only side
    that can read the user's disk. They are the expanded `files_read` paths for
    the branch's machine; the asset route checks every declared path against
    them before serving a byte.
    """

    from starlette.responses import JSONResponse

    from ...decision.ops import canvas as canvas_ops

    branch_id = request.path_params["branch_id"]
    call_id = request.path_params["tool_call_id"]
    services = services_of(request)

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        branch = await BranchStore(conn).visible_to(branch_id, principal.account_id)
        if branch is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        events = await EventStore(conn).read(branch_id, kinds=("tool_proposal", "tool_result"))
        source = canvas_ops.source_for(events, call_id)
        if source is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        policy = await preview_policy(
            principal.name,
            source=services.policy_source(),
            directory=services.directory,
            grants=GrantStore(conn),
        )
        facts = await machine_facts(conn, services, principal, branch.machine)
        read_surfaces = expand_paths(policy.files_read, home=facts.home)

    return JSONResponse(
        {
            **source,
            "branch_id": branch_id,
            "tool_call_id": call_id,
            "working_dir": branch.working_dir,
            "machine": branch.machine,
            "read_surfaces": read_surfaces,
        },
        headers={"cache-control": "no-store"},
    )


async def _patch_session(request: Request) -> Response:
    """Change a session's title or pin.

    `PATCH` rather than `PUT`: these change named fields and leave the rest,
    including a transcript that no route should be able to replace. A field
    absent from the body is untouched, which is what lets the client send one
    without knowing the other.

    The working directory, attachments, tool selection, model, reasoning and
    approval are branch settings now, on `PATCH /api/branches/{id}`. They belong
    to the conversation the branch is having, not to the row that names it.
    """

    from starlette.responses import JSONResponse

    session_id = request.path_params["session_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
            require_csrf(request, principal)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        if not isinstance(body, dict) or not any(f in body for f in ("title", "pinned")):
            return JSONResponse({"error": "invalid_request"}, status_code=400)

        store = AgentSessionStore(conn)
        if await store.owned_by(session_id, principal.account_id) is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        if "title" in body:
            title = body["title"]
            if not isinstance(title, str):
                return JSONResponse({"error": "invalid_request"}, status_code=400)

            # Collapsed the same way the derived title is, so a pasted newline
            # does not become a list row with a newline in it. The client cannot
            # be trusted to have done it, and this is the untrusted surface (D1).
            title = " ".join(title.split())[:_MAX_TITLE]
            if not title:
                return JSONResponse({"error": "invalid_request"}, status_code=400)
            await store.set_title(session_id, principal.account_id, title)

        # Pinning states a value rather than performing a one-way act, which is
        # why it is a field here and removal is a route of its own: there is a
        # second value (false), so `PATCH {pinned: false}` says something a route
        # could not.
        if "pinned" in body:
            pinned = body["pinned"]
            if not isinstance(pinned, bool):
                return JSONResponse({"error": "invalid_request"}, status_code=400)
            await store.set_pinned(session_id, principal.account_id, pinned)

        row = await store.owned_by(session_id, principal.account_id)

    return JSONResponse(
        {
            "id": row.id,
            "title": row.title,
            # The field this route can change and the client cannot infer: a pin
            # set from one tab has to read as set in the other's next repaint.
            "pinned_at": row.pinned_at.isoformat() if row.pinned_at else None,
        }
    )


async def _patch_branch(request: Request) -> Response:
    """Change a branch's settings, or the choices its next turn runs with.

    **The working directory is a hint, not a grant.** It must be inside what
    policy already grants for reading, checked against freshly composed policy.
    The attachments and tool selection get the same treatment, for the same
    reason: this route is where a staged value becomes stored state, and a stale
    grant must not be preserved by a PATCH that merely re-sends an older value.

    The model and reasoning are validated against the live catalog, not against
    what the client believed: a model that has been revoked or uninstalled is
    refused by name, and a level that model does not declare is refused with the
    levels it does. Approval is a choice within the operator's ceiling, so a
    request above it is refused here as well as clamped at the point of consent.
    """

    from starlette.responses import JSONResponse

    services = services_of(request)
    branch_id = request.path_params["branch_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
            require_csrf(request, principal)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        try:
            body = await request.json()
        except ValueError:
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        named = (
            "machine",
            "working_dir",
            "attachments",
            "tool_selection",
            "model",
            "reasoning",
            "approval",
        )
        if not isinstance(body, dict) or not any(field in body for field in named):
            return JSONResponse({"error": "invalid_request"}, status_code=400)

        branches = BranchStore(conn)
        branch = await branches.visible_to(branch_id, principal.account_id)
        if branch is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        policy = await preview_policy(
            principal.name,
            source=services.policy_source(),
            directory=services.directory,
            grants=GrantStore(conn),
        )

        if "machine" in body:
            wanted = body["machine"]
            if not isinstance(wanted, str) or not MACHINE_LABEL.fullmatch(wanted):
                return JSONResponse({"error": "invalid_request"}, status_code=400)
            if wanted != branch.machine:
                allowed = gate.check_machine(wanted, policy)
                if not allowed.allowed:
                    return JSONResponse(
                        {"error": "machine_not_granted", "detail": allowed.detail},
                        status_code=403,
                    )
                # A move is safe exactly while nothing has run. Once a tool has
                # returned anything, this branch's transcript holds output from
                # one filesystem, and carrying it to another would make every
                # path in the conversation mean two things with nothing saying
                # which. The answer for that case is a fork, which keeps the
                # history true by giving the move its own branch.
                if await EventStore(conn).last_of_kind(branch_id, "tool_result") is not None:
                    return JSONResponse(
                        {
                            "error": "branch_has_run",
                            "detail": (
                                "this branch has already run tools, so moving it would "
                                "leave one transcript describing two computers. Fork it "
                                "onto the other machine instead."
                            ),
                        },
                        status_code=409,
                    )
                # The paths go with the machine, because a path on one computer
                # is not a path on another. Cleared rather than reinterpreted:
                # the same spelling existing in both places is the silent
                # wrong-files case, and retyping a directory is the cheap half
                # of that trade.
                await branches.set_machine(branch_id, wanted)
                await branches.set_working_dir(branch_id, None)
                await branches.set_attachments(branch_id, [])
                branch = await branches.visible_to(branch_id, principal.account_id)
                if branch is None:  # pragma: no cover - removed mid-request
                    return JSONResponse({"error": "not_found"}, status_code=404)

        # Where this branch runs, and therefore which filesystem `$HOME`
        # expands against and which directory a drop may come from. Read from the
        # machine rather than from whoever happens to be connected: the two
        # differed whenever a person had two computers, which is the whole
        # reason this parameter exists.
        facts = await machine_facts(conn, services, principal, branch.machine)

        if "working_dir" in body:
            working_dir = body["working_dir"]
            if working_dir is not None:
                if not isinstance(working_dir, str):
                    return JSONResponse({"error": "invalid_request"}, status_code=400)

                if not within_reach(
                    working_dir,
                    policy,
                    home=facts.home,
                ):
                    # Named rather than a bare 400: the user picked a real
                    # directory and the answer is that policy does not reach it,
                    # which is a different problem from a malformed request.
                    return JSONResponse(
                        {
                            "error": "outside_policy",
                            "detail": (
                                f"{working_dir} is not inside any path this account "
                                "may read. An administrator grants reach in a role, "
                                "on the Roles page."
                            ),
                        },
                        status_code=403,
                    )
            await branches.set_working_dir(branch_id, working_dir)

        if "attachments" in body:
            attachments = body["attachments"]
            # The whole list, every time. The client sends what it just rendered,
            # so there is no add/remove ordering to get wrong — and clearing is
            # `[]` rather than a third verb.
            if not isinstance(attachments, list) or len(attachments) > _MAX_ATTACHMENTS:
                return JSONResponse({"error": "invalid_request"}, status_code=400)
            if not all(isinstance(entry, str) and entry for entry in attachments):
                return JSONResponse({"error": "invalid_request"}, status_code=400)

            # Every path, not just the new one. The client could have sent a list
            # containing something it never showed, and re-checking all of them
            # means a narrowed policy cannot be preserved by a PATCH that merely
            # re-sends an older list.
            for entry in attachments:
                if not attachable(
                    entry,
                    policy,
                    home=facts.home,
                    drops=facts.drops,
                ):
                    return JSONResponse(
                        {
                            "error": "outside_policy",
                            "detail": (
                                f"{entry} is not inside any path this account may "
                                "read, nor a file dropped on this client's window. An "
                                "administrator grants reach in a role, on the Roles page."
                            ),
                        },
                        status_code=403,
                    )

            # De-duplicated, order preserved: attaching the same file twice is a
            # double-click, not an instruction to mention it twice in the prompt.
            seen: dict[str, None] = {}
            for entry in attachments:
                seen.setdefault(entry, None)
            await branches.set_attachments(branch_id, list(seen))

        if "tool_selection" in body:
            selection = body["tool_selection"]
            # `null` is Select all, and it is a different statement from `[]`.
            # Null restores "every tool policy grants", which keeps working as
            # the registry changes; an empty list is a user who switched
            # everything off, which is a conversation with no tools and a
            # legitimate thing to ask for.
            if selection is not None:
                if not isinstance(selection, list):
                    return JSONResponse({"error": "invalid_request"}, status_code=400)
                if not all(isinstance(entry, str) and entry for entry in selection):
                    return JSONResponse({"error": "invalid_request"}, status_code=400)

                # Intersected against the live gate rather than refused for
                # naming something ungranted: a tool outside the grant is a
                # *stale checkbox*, and the honest response to "use these eleven"
                # when ten remain is to store the ten. Dropping it is safe
                # because this is a narrowing either way — the advertisement
                # intersects with `grantable` and the gate re-checks every
                # proposal.
                allowed = set(gate.grantable(policy, services.registry))
                seen_tools: dict[str, None] = {}
                for entry in selection:
                    if entry in allowed:
                        seen_tools.setdefault(entry, None)
                selection = list(seen_tools)

            await branches.set_tool_selection(branch_id, selection)

        if "model" in body or "reasoning" in body:
            model = body.get("model", branch.model)
            reasoning = body.get("reasoning", branch.reasoning)
            if model is not None:
                if not isinstance(model, str) or not model:
                    return JSONResponse({"error": "invalid_request"}, status_code=400)
                if model not in policy.models:
                    return JSONResponse({"error": "model_not_granted"}, status_code=403)
                entry = services.model_catalog().describe([model]).get(model)
                if entry is None:
                    return JSONResponse({"error": "model_unavailable"}, status_code=400)
                levels = (entry.get("reasoning") or {}).get("levels") or []
                if reasoning is not None:
                    if not isinstance(reasoning, str) or reasoning not in levels:
                        return JSONResponse(
                            {"error": "invalid_reasoning", "allowed": list(levels)},
                            status_code=400,
                        )
            elif reasoning is not None:
                return JSONResponse({"error": "invalid_reasoning"}, status_code=400)
            await branches.set_model_reasoning(branch_id, model=model, reasoning=reasoning)

        if "approval" in body:
            approval = body["approval"]
            if approval is not None:
                if approval not in AUTO_ACCEPT_MODES:
                    return JSONResponse(
                        {"error": "invalid_request", "allowed": list(AUTO_ACCEPT_MODES)},
                        status_code=400,
                    )
                if auto_accept_rank(approval) > auto_accept_rank(policy.auto_accept_max):
                    # Refused by name, because the fix is an operator raising
                    # the ceiling — a different problem from a malformed
                    # request, and one the user can act on by asking.
                    return JSONResponse(
                        {
                            "error": "above_ceiling",
                            "detail": (
                                f"this account's approval ceiling is {policy.auto_accept_max!r}"
                            ),
                        },
                        status_code=403,
                    )
            await branches.set_approval(branch_id, approval)

        fresh = await branches.visible_to(branch_id, principal.account_id)
        # Re-read through the list so the branch's `first_message` — the label
        # the switcher shows — comes back with the settings it just changed.
        listed = await branches.list_for_session(fresh.session_id)
        fresh = next((item for item in listed if item.id == branch_id), fresh)
        effective = policy.clamped_auto_accept(fresh.approval)

    body = _branch_json(fresh)
    body["effective_approval"] = effective
    return JSONResponse(body)


async def _fork_branch(request: Request) -> Response:
    """Fork this branch into a sibling of the same session.

    The boundary is a completed turn; `at_seq` and `side` say which one. The
    source's settings are re-checked against live policy before they are copied:
    a fork may not resurrect a directory or a tool the account has since lost.
    The branch itself is created, copied and audited by `ops.fork`, and the
    session row is untouched — no new list entry, no new title or pin.
    """

    from starlette.responses import JSONResponse

    services = services_of(request)
    branch_id = request.path_params["branch_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
            require_csrf(request, principal)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        try:
            body = await request.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            return JSONResponse({"error": "invalid_request"}, status_code=400)
        at_seq = body.get("at_seq")
        side = body.get("side")
        if at_seq is not None and (isinstance(at_seq, bool) or not isinstance(at_seq, int)):
            return JSONResponse({"error": "invalid_boundary"}, status_code=400)

        branches = BranchStore(conn)
        source = await branches.visible_to(branch_id, principal.account_id)
        if source is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        policy = await preview_policy(
            principal.name,
            source=services.policy_source(),
            directory=services.directory,
            grants=GrantStore(conn),
        )
        # Where the fork runs. Default the source's machine, because "continue
        # this conversation" means the conversation's place unless somebody says
        # otherwise; a request may name another, which is the one-click way to
        # carry a conversation to the computer its work belongs on (D112).
        machine = source.machine
        if "machine" in body and body["machine"] is not None:
            wanted = body["machine"]
            if not isinstance(wanted, str) or not MACHINE_LABEL.fullmatch(wanted):
                return JSONResponse({"error": "invalid_request"}, status_code=400)
            allowed = gate.check_machine(wanted, policy)
            if not allowed.allowed:
                return JSONResponse(
                    {"error": "machine_not_granted", "detail": allowed.detail},
                    status_code=403,
                )
            machine = wanted

        facts = await machine_facts(conn, services, principal, machine)

        warnings: list[str] = []
        working_dir = source.working_dir
        if machine != source.machine:
            # The inherited history is kept — it is what the fork is for — but
            # its paths are not carried: a directory named on one computer is
            # not that directory on another, and the two existing in both
            # places is the silent wrong-files case.
            if working_dir or source.attachments:
                warnings.append(
                    f"Continued on {machine}, so the working directory and "
                    "attachments from the other computer were left behind."
                )
            working_dir = None

        home = facts.home
        drops = facts.drops
        if working_dir and not within_reach(working_dir, policy, home=home):
            warnings.append(
                f"{working_dir} is outside what policy now reaches; "
                "the fork starts without a working directory."
            )
            working_dir = None

        attachments = []
        for entry in [] if machine != source.machine else source.attachments:
            if attachable(
                entry,
                policy,
                home=home,
                drops=drops,
            ):
                attachments.append(entry)
            else:
                warnings.append(f"{entry} is outside what policy now reaches and was dropped.")
        if len(attachments) != len(source.attachments) and machine == source.machine:
            warnings.append(
                f"{len(source.attachments) - len(attachments)} attachment(s) dropped."
            )

        tool_selection = source.tool_selection
        if tool_selection is not None:
            allowed = set(gate.grantable(policy, services.registry))
            kept = [name for name in tool_selection if name in allowed]
            if kept != list(tool_selection):
                warnings.append("A revoked tool was dropped from the fork's selection.")
            tool_selection = kept

        try:
            result = await fork_op.fork(
                actor=principal.name,
                session_id=source.session_id,
                source=source,
                at_seq=at_seq,
                side=side,
                machine=machine,
                working_dir=working_dir,
                attachments=tuple(attachments),
                tool_selection=tool_selection,
                events=EventStore(conn),
                branches=branches,
                audit=AuditStore(conn),
                mirror=services.settings.audit_mirror_path,
            )
        except fork_op.BoundaryError as exc:
            status = 409 if exc.code == "turn_open" else 400
            return JSONResponse({"error": exc.code, "detail": exc.detail}, status_code=status)

    return JSONResponse(
        {
            "branch": _branch_json(result["branch"]),
            "through_seq": result["through_seq"],
            "warnings": warnings,
        },
        status_code=201,
    )


async def _close_session(request: Request) -> Response:
    from starlette.responses import JSONResponse

    services = services_of(request)
    session_id = request.path_params["session_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
            require_csrf(request, principal)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        store = AgentSessionStore(conn)
        closed = await store.close(session_id, principal.account_id)
        branch_ids = [b.id for b in await BranchStore(conn).list_for_session(session_id)]

    if closed:
        services.drop_inboxes(branch_ids)
    return JSONResponse({"ok": closed}, status_code=200 if closed else 404)


async def _remove_session(request: Request) -> Response:
    """Take a session and every branch off this user's list, on every device.

    Its own route rather than a field on `PATCH`, because it is not an editable
    field. PATCH states a new value for something the client may state again
    differently — a title, a pin. Removal has no second value: there is no
    un-remove, by design.

    Deliberately *not* `DELETE`, which this surface already uses for closing.
    Closing marks the conversation over and starts the retention clock;
    removing stops it now — every running turn, on every device, not only on
    the one that asked (D63, D147). The rows, their transcripts and the audit
    entries naming them all survive for the operator: stopping the turn is not
    deleting the record.
    """

    from starlette.responses import JSONResponse

    services = services_of(request)
    session_id = request.path_params["session_id"]

    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
            require_csrf(request, principal)
        except Unauthorized as exc:
            return JSONResponse({"error": exc.reason}, status_code=exc.status)

        store = AgentSessionStore(conn)
        # Ownership first, so removing someone else's session is a 404 rather
        # than the 200 a bare rowcount of 0 would be indistinguishable from.
        if await store.owned_by(session_id, principal.account_id) is None:
            return JSONResponse({"error": "not_found"}, status_code=404)

        await store.mark_removed(session_id, principal.account_id)
        branch_ids = [b.id for b in await BranchStore(conn).list_for_session(session_id)]

    # Not conditional on `mark_removed`: it returns False for a session that was
    # already removed, and a second click must still read as success — the user
    # asked for a state the server is in.
    #
    # Cancel before dropping the inboxes: `cancel_turn` reads the registry, and
    # the interrupt it posts denies a pending approval rather than leaving the
    # turn blocked until its timeout. This is the server half of a rule the
    # client already followed (it closes its own sockets on removal), and it is
    # what makes the rule true when the session is open on another device.
    services.stop_sessions([session_id])
    services.drop_inboxes(branch_ids)
    return JSONResponse({"ok": True})
