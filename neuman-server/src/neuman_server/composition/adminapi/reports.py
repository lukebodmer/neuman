"""The report inbox: what people sent the appliance's administrators.

A report is read here under the same authority that lets an administrator read
any account's session, and the read is appended to the chain for the same
reason: "who saw this" must have an answer. `report.list`, `report.read`,
`report.close` and `report.delete` name the report and its owner; they never
carry the description or the snapshot, which live in the row rather than in the
governance record.

The list route selects no snapshot and no picture — the N160 rule applied before
it bites: a page of reports must be a SQL window, not a read of the whole set.
The picture has its own route, and only the detail calls it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ...adapters.persistence import AuditStore, ReportDetail, ReportStore, ReportSummary
from ...decision.audit import chain
from .deps import admin_actor, connection, services_of

if TYPE_CHECKING:  # pragma: no cover
    from starlette.requests import Request
    from starlette.responses import Response

__all__ = ["admin_report_routes"]

_MAX_NOTE = 2_000
_MAX_LIMIT = 200
_STATUSES = frozenset({"new", "open", "closed", "all"})


def admin_report_routes() -> list[Any]:
    from starlette.routing import Route

    return [
        Route("/admin/reports", _list, methods=["GET"]),
        Route("/admin/reports/{report_id}", _read, methods=["GET"]),
        Route("/admin/reports/{report_id}", _delete, methods=["DELETE"]),
        Route("/admin/reports/{report_id}/close", _close, methods=["POST"]),
        Route("/admin/reports/{report_id}/screenshot", _screenshot, methods=["GET"]),
    ]


async def _body(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - a body that will not parse is no body
        return {}
    return body if isinstance(body, dict) else {}


async def _record(request: Request, conn: Any, action: str, detail: dict[str, Any]) -> None:
    await chain.append(
        AuditStore(conn),
        actor=admin_actor(request),
        action=action,
        payload=detail,
        mirror=services_of(request).settings.audit_mirror_path,
    )


def _summary(row: ReportSummary) -> dict[str, Any]:
    return {
        "id": row.id,
        "account": row.account,
        "session_id": row.session_id,
        "branch_id": row.branch_id,
        "created_at": row.created_at.isoformat(),
        "preview": row.preview,
        "read_at": row.read_at.isoformat() if row.read_at else None,
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        "handled_by": row.handled_by,
        "screenshot": row.screenshot,
    }


def _detail(row: ReportDetail) -> dict[str, Any]:
    return {
        "id": row.id,
        "account": row.account,
        "session_id": row.session_id,
        "branch_id": row.branch_id,
        "seq": row.seq,
        "created_at": row.created_at.isoformat(),
        "description": row.description,
        "snapshot": row.snapshot,
        "read_at": row.read_at.isoformat() if row.read_at else None,
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        "handled_by": row.handled_by,
        "note": row.note,
        "screenshot": row.screenshot,
        "screenshot_bytes": row.screenshot_bytes,
    }


async def _list(request: Request) -> Response:
    """The inbox, newest first, filtered by status and optionally by account."""

    from starlette.responses import JSONResponse

    params = request.query_params
    status = params.get("status") or "open"
    if status not in _STATUSES:
        return JSONResponse({"error": "invalid_request"}, status_code=400)
    account = (params.get("account") or "").strip() or None
    try:
        limit = int(params.get("limit") or 100)
    except ValueError:
        return JSONResponse({"error": "invalid_request"}, status_code=400)
    limit = max(1, min(limit, _MAX_LIMIT))

    async with connection(request) as conn:
        store = ReportStore(conn)
        rows = await store.list(status=status, account=account, limit=limit)
        new = await store.count_new()
        await _record(
            request,
            conn,
            "report.list",
            {"status": status, "account": account or "all"},
        )

    return JSONResponse({"reports": [_summary(row) for row in rows], "new": new})


async def _read(request: Request) -> Response:
    """One report whole, and the first read is when it stops being new."""

    from dataclasses import replace

    from starlette.responses import JSONResponse

    report_id = request.path_params["report_id"]
    async with connection(request) as conn:
        store = ReportStore(conn)
        row = await store.get(report_id)
        if row is None:
            return JSONResponse({"error": "not_found"}, status_code=404)
        read_at = await store.mark_read(report_id)
        if read_at is not None and row.read_at is None:
            row = replace(row, read_at=read_at)
        await _record(
            request,
            conn,
            "report.read",
            {"report_id": report_id, "owner": row.account},
        )

    return JSONResponse(_detail(row))


async def _close(request: Request) -> Response:
    """Close one report with a note. The note is internal to the operators."""

    from starlette.responses import JSONResponse

    report_id = request.path_params["report_id"]
    body = await _body(request)
    note = body.get("note")
    if note is not None and (not isinstance(note, str) or len(note) > _MAX_NOTE):
        return JSONResponse({"error": "invalid_request"}, status_code=400)
    note = (note or "").strip()

    actor = admin_actor(request)
    async with connection(request) as conn:
        closed = await ReportStore(conn).close(report_id, handled_by=actor, note=note)
        if closed is None:
            return JSONResponse({"error": "not_found"}, status_code=404)
        closed_at, handled_by, owner = closed
        await _record(
            request,
            conn,
            "report.close",
            {"report_id": report_id, "owner": owner},
        )

    return JSONResponse({"closed_at": closed_at.isoformat(), "handled_by": handled_by})


async def _delete(request: Request) -> Response:
    """Delete one report and its picture. The audit entry is the remaining record."""

    from starlette.responses import JSONResponse
    from starlette.responses import Response as Empty

    report_id = request.path_params["report_id"]
    async with connection(request) as conn:
        owner = await ReportStore(conn).delete(report_id)
        if owner is None:
            return JSONResponse({"error": "not_found"}, status_code=404)
        await _record(
            request,
            conn,
            "report.delete",
            {"report_id": report_id, "owner": owner},
        )

    return Empty(status_code=204)


async def _screenshot(request: Request) -> Response:
    """The picture, as bytes. Same authority as the report, no list ever reads it."""

    from starlette.responses import JSONResponse
    from starlette.responses import Response as Bytes

    report_id = request.path_params["report_id"]
    async with connection(request) as conn:
        found = await ReportStore(conn).screenshot(report_id)
    if found is None:
        return JSONResponse({"error": "not_found"}, status_code=404)

    media_type, data = found
    disposition = "attachment" if request.query_params.get("download") else "inline"
    return Bytes(
        content=data,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'{disposition}; filename="neuman-report.png"',
            "X-Content-Type-Options": "nosniff",
        },
    )
