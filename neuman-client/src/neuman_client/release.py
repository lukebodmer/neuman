"""Which release exists, and whether this copy is it.

The client has no update mechanism of its own: `apt` replaces the files and the
build-id watcher exits into them, a Nix install moves the flake input, and the
macOS package is replaced by a signed `.pkg`. What none of those answer is the
question a person actually asks — "is there a newer one?" — at the moment they
ask it. This reads `release.json`, the same manifest the website and
`neuman-admin upgrade-check` read, and answers it in the vocabulary of the
install channel the client is running from.

**A request, not a poll.** Nothing here runs on a timer (D140). A client that
reaches a public URL every day is an egress path nobody asked for, and on the
platforms where a client can update itself the package manager already knows. A
person runs `neuman-client update`; the macOS package's Sparkle feed is the one
background check, and it is the platform's own convention with its own consent.
"""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from . import __version__
from .link import install_channel, update_command, update_hint, update_url

__all__ = ["MANIFEST_URL", "ReleaseError", "check", "report"]

# The stable URL `docs/releases/README.md` publishes: `release.json` attached to
# the newest published release. GitHub redirects `latest` past drafts and
# prereleases, which is exactly what a person checking for an update wants.
MANIFEST_URL = "https://github.com/lukebodmer/neuman/releases/latest/download/release.json"

# A manifest is a few kilobytes. A response larger than this is not one, and
# reading it whole would be the client's problem rather than the server's.
MAX_BYTES = 1 << 20


class ReleaseError(Exception):
    """The manifest could not be read, so no answer can be given."""


def fetch(url: str = MANIFEST_URL, *, timeout: float = 10.0) -> dict[str, Any]:
    """Read and parse `release.json`.

    https only: the manifest names a version and a download URL, and a plain
    http one could be rewritten by anything on the path. Air-gapped machines
    get `ReleaseError`, which is honest — the check is a network question.
    """

    if not url.startswith("https://"):
        raise ReleaseError("the release manifest must be https")
    request = urllib.request.Request(
        url,
        headers={"User-Agent": f"neuman-client/{__version__}", "Accept": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(MAX_BYTES + 1)
    except (OSError, ValueError) as error:
        raise ReleaseError(str(error)) from error
    if len(body) > MAX_BYTES:
        raise ReleaseError("the release manifest is larger than a manifest")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ReleaseError(f"the release manifest is not JSON: {error}") from error
    if not isinstance(payload, dict):
        raise ReleaseError("the release manifest is not an object")
    return payload


def _version(text: Any) -> tuple[int, int, int] | None:
    """A release version as comparable numbers, or None if it is not one.

    A prerelease is a draft release, not a suffix (D135), so anything that is
    not `MAJOR.MINOR.PATCH` is refused rather than ordered wrongly.
    """

    if not isinstance(text, str):
        return None
    parts = text.split(".")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2])


def report(
    manifest: dict[str, Any],
    *,
    installed: str = __version__,
    channel: str | None = None,
) -> dict[str, Any]:
    """What the manifest says about this installation, as one payload.

    `installed` and `channel` are parameters so the wording can be tested
    without a network and without pretending to be a `.deb`.
    """

    channel = channel if channel is not None else install_channel()
    available = manifest.get("version")
    ours = _version(installed)
    theirs = _version(available)
    notes = manifest.get("notes") if isinstance(manifest.get("notes"), str) else ""

    payload: dict[str, Any] = {
        "installed": installed,
        "available": available if isinstance(available, str) else None,
        "update": False,
        "notes": notes,
        "channel": channel,
        "command": update_command(channel),
        "hint": update_hint(channel),
        "url": update_url(channel),
        "detail": "",
    }

    if theirs is None:
        payload["detail"] = (
            "The release manifest does not name a version this client can compare "
            "with; read the release notes."
        )
        return payload
    if ours is None:
        payload["detail"] = (
            f"The newest release is {available}; this copy reports {installed!r}, "
            "which is not a release version."
        )
        payload["update"] = True
        return payload

    if theirs > ours:
        payload["update"] = True
        payload["detail"] = f"Neuman {available} is available; this computer runs {installed}."
    elif theirs < ours:
        payload["detail"] = (
            f"This computer runs {installed}, which is newer than the newest "
            f"published release ({available}) — a build from the development line."
        )
    else:
        payload["detail"] = f"Neuman {installed} is the newest published release."
    return payload


def check(url: str = MANIFEST_URL, **kwargs: Any) -> dict[str, Any]:
    """Fetch the manifest and report on it. Raises `ReleaseError` on a failed read."""

    return report(fetch(url), **kwargs)
