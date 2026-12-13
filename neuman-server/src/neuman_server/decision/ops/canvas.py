"""The branch's one canvas: validate a shown document, and read it back.

A canvas is model-authored HTML kept in the tool call that produced it. There
is no canvas table: the event log is the record, and the tool result carries
only the metadata a reader needs to find the document again. One canvas per
branch means the branch is the identity; a revision number on each result is
enough to order them, and a fork inherits its source's history without sharing
mutable state.

This module is deliberately storage-free. The caller hands it the branch's
events, which keeps the rules testable without a database and keeps the
adapter/decision split the rest of `decision/ops` uses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

__all__ = [
    "CANVAS_ASSET_TYPES",
    "CANVAS_MAX_ASSETS",
    "CANVAS_MAX_BYTES",
    "CANVAS_TOOL",
    "CanvasError",
    "CanvasOutcome",
    "show",
    "source_for",
]

CANVAS_TOOL = "canvas"
CANVAS_MAX_BYTES = 64 * 1024
CANVAS_MAX_ASSETS = 8
CANVAS_MAX_TITLE = 120
CANVAS_MAX_ASSET_PATH = 4096

# Media only. A canvas styles and scripts itself inline; an asset is a file on
# the user's disk that the browser should display, not a second code path into
# the document. The client enforces the same list before it opens a file.
CANVAS_ASSET_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
}

_ASSET_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")


class CanvasError(ValueError):
    """A canvas call the model can correct by sending different arguments."""


@dataclass(frozen=True, slots=True)
class CanvasOutcome:
    content: str
    canvas: dict[str, Any] | None = None


def _result_rows(events: Any) -> list[Any]:
    return [
        event
        for event in events
        if getattr(event, "kind", "") == "tool_result"
        and event.payload.get("name") == CANVAS_TOOL
        and isinstance(event.payload.get("canvas"), dict)
    ]


def _latest(events: Any) -> Any | None:
    best = None
    best_revision = 0
    for event in _result_rows(events):
        revision = event.payload["canvas"].get("revision")
        if isinstance(revision, int) and revision > best_revision:
            best = event
            best_revision = revision
    return best


def _proposal(events: Any, call_id: str) -> Any | None:
    for event in events:
        if getattr(event, "kind", "") != "tool_proposal":
            continue
        if event.payload.get("tool_call_id") != call_id:
            continue
        if event.payload.get("name") == CANVAS_TOOL:
            return event
    return None


def _title(raw: Any) -> str:
    if raw is None:
        return "Canvas"
    if not isinstance(raw, str):
        raise CanvasError("title must be a string")
    title = "".join(ch for ch in raw.strip() if ch.isprintable())
    if len(title) > CANVAS_MAX_TITLE:
        title = title[:CANVAS_MAX_TITLE].rstrip()
    return title or "Canvas"


def _assets(raw: Any) -> list[dict[str, str]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise CanvasError("assets must be an array")
    if len(raw) > CANVAS_MAX_ASSETS:
        raise CanvasError(f"assets may name at most {CANVAS_MAX_ASSETS} files")
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            raise CanvasError("each asset must be an object with name and path")
        name = item.get("name")
        path = item.get("path")
        if not isinstance(name, str) or not _ASSET_NAME.fullmatch(name):
            raise CanvasError(
                "asset names must be 1-32 letters, digits, dots, underscores or hyphens"
            )
        if name in seen:
            raise CanvasError(f"asset name {name!r} is used twice")
        if not isinstance(path, str) or not path or "\x00" in path or "\n" in path:
            raise CanvasError(f"asset {name!r} has no usable path")
        if "://" in path:
            raise CanvasError(f"asset {name!r} must be a local path, not a URL")
        if len(path) > CANVAS_MAX_ASSET_PATH:
            raise CanvasError(f"asset {name!r} path is too long")
        media_type = CANVAS_ASSET_TYPES.get(
            "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
        )
        if media_type is None:
            allowed = ", ".join(sorted(CANVAS_ASSET_TYPES))
            raise CanvasError(
                f"asset {name!r} has an unsupported media extension; allowed: {allowed}"
            )
        seen.add(name)
        out.append({"name": name, "path": path, "media_type": media_type})
    return out


def _show(args: dict[str, Any], events: Any) -> CanvasOutcome:
    html = args.get("html")
    if not isinstance(html, str) or not html.strip():
        raise CanvasError("html is required for action='show' and must be a document")
    if "\x00" in html:
        raise CanvasError("html may not contain a NUL character")
    size = len(html.encode("utf-8"))
    if size > CANVAS_MAX_BYTES:
        raise CanvasError(
            f"html is {size} bytes; the canvas accepts at most {CANVAS_MAX_BYTES}"
        )

    title = _title(args.get("title"))
    interactive = args.get("interactive", False)
    if not isinstance(interactive, bool):
        raise CanvasError("interactive must be true or false")
    present = args.get("present", True)
    if not isinstance(present, bool):
        raise CanvasError("present must be true or false")
    assets = _assets(args.get("assets"))

    previous = _latest(events)
    revision = (
        int(previous.payload["canvas"].get("revision", 0)) + 1 if previous is not None else 1
    )
    canvas = {
        "revision": revision,
        "title": title,
        "interactive": interactive,
        "assets": assets,
        "bytes": size,
        "present": present,
    }

    lines = [
        f'Canvas "{title}" is showing, revision {revision}, '
        f"{'interactive' if interactive else 'static'}."
    ]
    if not present:
        lines.append("It was updated quietly; the user was not asked to open it.")
    if interactive:
        lines.append(
            "Scripts are enabled. A button may call window.neuman.send(action, payload) "
            "after a user gesture; the result arrives as a user message."
        )
    else:
        lines.append(
            "Scripts are disabled. Set interactive=true if the canvas needs buttons or "
            "JavaScript."
        )
    if assets:
        names = ", ".join(f"{item['name']} (assets/{item['name']})" for item in assets)
        lines.append(
            f"Local assets: {names}. The client serves them from the user's disk on "
            "this branch's machine only if the paths are readable."
        )
    lines.append(
        "Do not call canvas again in this response unless the user asks for changes. "
        'To update it later, call canvas action="show" with the complete new document; '
        'call action="read" first if you need the current source.'
    )
    return CanvasOutcome("\n".join(lines), canvas)


def _read(events: Any) -> CanvasOutcome:
    latest = _latest(events)
    if latest is None:
        return CanvasOutcome(
            "No canvas has been shown in this conversation yet. Call canvas with "
            'action="show" and a complete HTML document.'
        )
    meta = latest.payload["canvas"]
    proposal = _proposal(events, str(latest.payload.get("tool_call_id", "")))
    if proposal is None:
        return CanvasOutcome("error: the canvas source is missing from this branch")
    args = proposal.payload.get("arguments") or {}
    html = args.get("html")
    if not isinstance(html, str):
        return CanvasOutcome("error: the canvas source is not readable")
    assets = meta.get("assets") or []
    lines = [
        f'Canvas "{meta.get("title", "Canvas")}", revision {meta.get("revision", 0)}, '
        f"{'interactive' if meta.get('interactive') else 'static'}. Current HTML:",
        html,
    ]
    if assets:
        lines.append("Assets:")
        for item in assets:
            lines.append(f"- {item.get('name')}: {item.get('path')} ({item.get('media_type')})")
    return CanvasOutcome("\n".join(lines))


def show(args: dict[str, Any], events: Any) -> CanvasOutcome:
    """Run one canvas call against the branch's events."""

    action = args.get("action") or "show"
    if action == "show":
        return _show(args, events)
    if action == "read":
        return _read(events)
    raise CanvasError("action must be 'show' or 'read'")


def source_for(events: Any, call_id: str) -> dict[str, Any] | None:
    """The document and metadata for one completed canvas revision.

    The source route and the asset route both need this. It returns the raw HTML
    from the proposal, not a projection: the projection deliberately masks it so
    every later model request and every replayed transcript stays small.
    """

    result = None
    for event in _result_rows(events):
        if event.payload.get("tool_call_id") == call_id:
            result = event
            break
    if result is None or result.payload.get("exit_code") != 0:
        return None
    meta = result.payload["canvas"]
    proposal = _proposal(events, call_id)
    if proposal is None:
        return None
    args = proposal.payload.get("arguments") or {}
    html = args.get("html")
    if not isinstance(html, str):
        return None
    return {
        "html": html,
        "revision": meta.get("revision"),
        "title": meta.get("title") or "Canvas",
        "interactive": bool(meta.get("interactive")),
        "assets": meta.get("assets") or [],
        "present": bool(meta.get("present", True)),
    }
