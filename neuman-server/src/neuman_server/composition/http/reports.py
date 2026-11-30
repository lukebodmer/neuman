"""A person's report to the appliance's administrators.

This is the one user-facing write that creates a record for someone else to
read. It is deliberately not a tool and not a model turn: the report is the
person's own account of what the window did, addressed to the people who run
the appliance. The route validates the envelope, refuses a session the caller
cannot see, stores the words and the picture, and appends one audit entry that
names the report but carries none of its content.

The envelope is validated here rather than by a generated contract. The REST
surface is hand-listed in `contracts/README.md`, the snapshot is an opaque
diagnostic payload versioned by its own `format`, and the admin page displays it
as JSON rather than deriving behaviour from it. The pieces both halves must
agree on — the field names and their bounds — are stated once in this file and
once in `neuman.js`; the source test in the client suite pins them together.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from typing import Any

from ...adapters.persistence import (
    AgentSessionStore,
    AuditStore,
    BranchStore,
    ReportStore,
)
from ...decision.audit import chain
from .deps import connection, require_csrf, require_principal, services_of

__all__ = ["report_routes"]

# The longest words a report may carry. The dialog's textarea is the same
# bound; a longer body is a paste of a document, not a description of a bug.
MAX_DESCRIPTION = 10_000

# The snapshot is the window's state: frames, errors, versions and viewport.
# 64 KiB is several times what the builder produces and small enough that the
# row and every backup stay ordinary.
MAX_SNAPSHOT_BYTES = 64_000

# A downscaled PNG of the tab is a few hundred kilobytes. The cap is generous
# for a high-DPI window and small enough that one report cannot fill a disk;
# the client proxy's 25 MiB body cap is the outer bound for every route.
MAX_SCREENSHOT_BYTES = 6_000_000
MAX_SCREENSHOT_BASE64 = 8_000_000

# A PNG's signature and its IHDR: the first two fields are enough to refuse a
# mislabelled file, and the dimensions refuse a decompression bomb before an
# administrator's browser has to decode it.
_PNG = b"\x89PNG\r\n\x1a\n"
_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def report_routes() -> list[Any]:
    from starlette.routing import Route

    return [Route("/api/reports", _create, methods=["POST"])]


def _bad(detail: str, status: int = 400) -> Any:
    from starlette.responses import JSONResponse

    return JSONResponse({"error": "invalid_report", "detail": detail}, status_code=status)


def _png(data: bytes) -> bool:
    if len(data) < 24 or not data.startswith(_PNG) or data[12:16] != b"IHDR":
        return False
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    return 1 <= width <= 10_000 and 1 <= height <= 10_000


class _TooLarge(ValueError):
    """A screenshot over the bound, so the route can answer 413 rather than 400."""


def _screenshot(value: Any) -> tuple[str, bytes] | None:
    """The decoded picture, or a ValueError whose message is safe to show."""

    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("screenshot must be base64 text")
    if value.startswith("data:"):
        value = value.partition(",")[2]
    if len(value) > MAX_SCREENSHOT_BASE64:
        raise _TooLarge("screenshot is too large")
    try:
        data = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("screenshot is not base64") from exc
    if len(data) > MAX_SCREENSHOT_BYTES:
        raise _TooLarge("screenshot is too large")
    if not _png(data):
        raise ValueError("screenshot must be a PNG no larger than 10000 pixels a side")
    return "image/png", data


async def _create(request: Any) -> Any:
    """Store one report for the administrators, and audit that it exists."""

    from starlette.responses import JSONResponse

    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - a body that will not parse is no body
        return _bad("the request body is not JSON")
    if not isinstance(body, dict):
        return _bad("the report must be an object")

    fmt = body.get("format")
    if isinstance(fmt, bool) or not isinstance(fmt, int) or fmt != 1:
        return _bad("this server does not understand that report format")

    description = body.get("description")
    if not isinstance(description, str):
        return _bad("description must be text")
    description = description.strip()
    if not description:
        return _bad("say what happened")
    if len(description) > MAX_DESCRIPTION:
        return _bad("description is too long", status=413)

    snapshot = body.get("snapshot")
    if not isinstance(snapshot, dict):
        return _bad("snapshot must be an object")
    try:
        encoded = json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return _bad("snapshot is not JSON")
    if len(encoded.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        return _bad("snapshot is too large", status=413)

    session_id = body.get("session_id")
    branch_id = body.get("branch_id")
    seq = body.get("seq")
    for name, value in (("session_id", session_id), ("branch_id", branch_id)):
        if value is not None and (not isinstance(value, str) or not _ID.fullmatch(value)):
            return _bad(f"{name} is not an id")
    if branch_id is not None and session_id is None:
        return _bad("a branch needs its session")
    if seq is not None and (isinstance(seq, bool) or not isinstance(seq, int) or seq < 0):
        return _bad("seq must be a non-negative integer")

    try:
        screenshot = _screenshot(body.get("screenshot"))
    except _TooLarge as exc:
        return _bad(str(exc), status=413)
    except ValueError as exc:
        return _bad(str(exc))

    services = services_of(request)
    async with connection(request) as conn:
        try:
            principal = await require_principal(request, conn)
            require_csrf(request, principal)
        except Exception as exc:  # noqa: BLE001 - Unauthorized is the ordinary path
            from starlette.responses import JSONResponse as Response

            reason = getattr(exc, "reason", "unauthenticated")
            status = getattr(exc, "status", 401)
            return Response({"error": reason}, status_code=status)

        if session_id is not None:
            visible = await AgentSessionStore(conn).visible_to(session_id, principal.account_id)
            if visible is None:
                return JSONResponse({"error": "not_found"}, status_code=404)
            if branch_id is not None:
                branch = await BranchStore(conn).get(branch_id)
                if branch is None or branch.session_id != session_id:
                    return JSONResponse({"error": "not_found"}, status_code=404)
            else:
                seq = None
        else:
            branch_id = None
            seq = None

        report_id, created_at = await ReportStore(conn).create(
            account_id=principal.account_id,
            session_id=session_id,
            branch_id=branch_id,
            seq=seq,
            description=description,
            snapshot=snapshot,
            screenshot=screenshot,
        )
        await chain.append(
            AuditStore(conn),
            actor=principal.name,
            action="report.filed",
            payload={
                "report_id": report_id,
                "session_id": session_id,
                "branch_id": branch_id,
                "screenshot": screenshot is not None,
            },
            mirror=services.settings.audit_mirror_path,
        )

    return JSONResponse(
        {"id": report_id, "created_at": created_at.isoformat()},
        status_code=201,
    )
