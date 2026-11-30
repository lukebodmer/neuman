"""Reports: what a person sent to the appliance's administrators.

A report is a support record, not a governance decision. The row carries the
person's words and the window's own account of itself, and points at the
session and branch with text ids rather than foreign keys: retention may purge
a transcript while "someone asked for help about this" remains true. The task
run record keeps session ids as text for the same reason.

The screenshot is a table beside the row, the shape `session_images` uses
(`docs/database.md`): the appliance's backup is a `pg_dump`, and a picture in
the row every list query reads would make a page of reports as heavy as its
images. The list read selects no snapshot and no picture; only the detail does.

SQL only. The ownership check on a named session, the envelope validation and
the audit appends live in the two route surfaces that share this store.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

__all__ = ["ReportDetail", "ReportStore", "ReportSummary"]


@dataclass(frozen=True, slots=True)
class ReportSummary:
    """One row of the inbox: enough to draw the list, never the picture."""

    id: str
    account: str
    session_id: str | None
    branch_id: str | None
    created_at: datetime
    preview: str
    read_at: datetime | None
    closed_at: datetime | None
    handled_by: str | None
    screenshot: bool

    @classmethod
    def of(cls, row: dict[str, Any]) -> ReportSummary:
        return cls(
            id=row["id"],
            account=row["account"],
            session_id=row.get("session_id"),
            branch_id=row.get("branch_id"),
            created_at=row["created_at"],
            preview=row.get("preview") or "",
            read_at=row.get("read_at"),
            closed_at=row.get("closed_at"),
            handled_by=row.get("handled_by"),
            screenshot=bool(row.get("screenshot")),
        )


@dataclass(frozen=True, slots=True)
class ReportDetail:
    """One report whole: the words, the snapshot, and whether a picture exists."""

    id: str
    account: str
    session_id: str | None
    branch_id: str | None
    seq: int | None
    created_at: datetime
    description: str
    snapshot: dict[str, Any]
    read_at: datetime | None
    closed_at: datetime | None
    handled_by: str | None
    note: str | None
    screenshot: bool
    screenshot_media: str | None
    screenshot_bytes: int | None

    @classmethod
    def of(cls, row: dict[str, Any]) -> ReportDetail:
        return cls(
            id=row["id"],
            account=row["account"],
            session_id=row.get("session_id"),
            branch_id=row.get("branch_id"),
            seq=row.get("seq"),
            created_at=row["created_at"],
            description=row["description"],
            snapshot=dict(row.get("snapshot") or {}),
            read_at=row.get("read_at"),
            closed_at=row.get("closed_at"),
            handled_by=row.get("handled_by"),
            note=row.get("note"),
            screenshot=row.get("screenshot_sha256") is not None,
            screenshot_media=row.get("screenshot_media"),
            screenshot_bytes=row.get("screenshot_bytes"),
        )


class ReportStore:
    """The report rows and their screenshots."""

    def __init__(self, conn: Any) -> None:
        self._conn = conn

    async def create(
        self,
        *,
        account_id: str,
        session_id: str | None,
        branch_id: str | None,
        seq: int | None,
        description: str,
        snapshot: dict[str, Any],
        screenshot: tuple[str, bytes] | None,
    ) -> tuple[str, datetime]:
        """Store one report and its picture together; return id and creation time."""

        from psycopg.types.json import Jsonb

        report_id = uuid.uuid4().hex
        digest = media = size = None
        if screenshot is not None:
            media, data = screenshot
            digest = hashlib.sha256(data).hexdigest()
            size = len(data)

        async with self._conn.transaction():
            cursor = await self._conn.execute(
                """
                INSERT INTO reports (
                    id, account_id, session_id, branch_id, seq, description, snapshot,
                    screenshot_sha256, screenshot_media, screenshot_bytes
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING created_at
                """,
                (
                    report_id,
                    account_id,
                    session_id,
                    branch_id,
                    seq,
                    description,
                    Jsonb(snapshot),
                    digest,
                    media,
                    size,
                ),
            )
            row = await cursor.fetchone()
            if screenshot is not None:
                await self._conn.execute(
                    """
                    INSERT INTO report_screenshots (report_id, media_type, data)
                    VALUES (%s, %s, %s)
                    """,
                    (report_id, screenshot[0], screenshot[1]),
                )
        return report_id, row["created_at"]

    async def list(
        self,
        *,
        status: str,
        account: str | None,
        limit: int,
    ) -> list[ReportSummary]:
        """The inbox page. The snapshot and the picture are deliberately absent."""

        clauses: list[str] = []
        args: list[Any] = []
        if status == "new":
            clauses.append("r.read_at IS NULL")
        elif status == "open":
            clauses.append("r.closed_at IS NULL")
        elif status == "closed":
            clauses.append("r.closed_at IS NOT NULL")
        if account:
            clauses.append("a.name = %s")
            args.append(account)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        args.append(limit)

        cursor = await self._conn.execute(
            f"""
            SELECT r.id, a.name AS account, r.session_id, r.branch_id, r.created_at,
                   left(r.description, 160) AS preview, r.read_at, r.closed_at,
                   r.handled_by, (r.screenshot_sha256 IS NOT NULL) AS screenshot
              FROM reports r
              JOIN accounts a ON a.id = r.account_id
              {where}
             ORDER BY r.created_at DESC, r.id DESC
             LIMIT %s
            """,
            args,
        )
        return [ReportSummary.of(row) for row in await cursor.fetchall()]

    async def count_new(self) -> int:
        """How many reports no administrator has opened. One indexed count."""

        cursor = await self._conn.execute(
            "SELECT count(*) AS n FROM reports WHERE read_at IS NULL"
        )
        row = await cursor.fetchone()
        return int(row["n"] or 0) if row else 0

    async def get(self, report_id: str) -> ReportDetail | None:
        cursor = await self._conn.execute(
            """
            SELECT r.*, a.name AS account
              FROM reports r
              JOIN accounts a ON a.id = r.account_id
             WHERE r.id = %s
            """,
            (report_id,),
        )
        row = await cursor.fetchone()
        return ReportDetail.of(row) if row else None

    async def mark_read(self, report_id: str) -> datetime | None:
        """First read wins; a later read changes nothing and returns the same time."""

        cursor = await self._conn.execute(
            """
            UPDATE reports
               SET read_at = COALESCE(read_at, now())
             WHERE id = %s
            RETURNING read_at
            """,
            (report_id,),
        )
        row = await cursor.fetchone()
        return row["read_at"] if row else None

    async def close(
        self,
        report_id: str,
        *,
        handled_by: str,
        note: str,
    ) -> tuple[datetime, str, str] | None:
        """Close one report. Returns closed time, handler and the owner's id."""

        cursor = await self._conn.execute(
            """
            UPDATE reports
               SET closed_at = now(), handled_by = %s, note = %s
             WHERE id = %s
            RETURNING closed_at, handled_by, account_id
            """,
            (handled_by, note, report_id),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return row["closed_at"], row["handled_by"], row["account_id"]

    async def delete(self, report_id: str) -> str | None:
        """Delete one report and its picture; return the owner's id, or None."""

        cursor = await self._conn.execute(
            "DELETE FROM reports WHERE id = %s RETURNING account_id",
            (report_id,),
        )
        row = await cursor.fetchone()
        return row["account_id"] if row else None

    async def screenshot(self, report_id: str) -> tuple[str, bytes] | None:
        cursor = await self._conn.execute(
            "SELECT media_type, data FROM report_screenshots WHERE report_id = %s",
            (report_id,),
        )
        row = await cursor.fetchone()
        if row is None:
            return None
        return row["media_type"], row["data"]
