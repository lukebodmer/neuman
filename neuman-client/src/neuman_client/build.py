"""Which code this process is running, and which code is on disk.

The client is a package installed on the person's machine and a process started
by their session — a systemd user unit on Linux, a LaunchAgent on macOS. The
package replaces files; nothing restarts a per-user unit, and the process keeps
the modules it imported. So "installed" and "running" are two different facts,
and after an upgrade they disagree until this process exits (D111).

`NEUMAN_CLIENT_BUILD_ID` is what the running process was started from — the deb
and `.pkg` wrappers export it, the Nix wrapper can too — and the package's
build-id file is what is on disk now. A process notices the difference and
restarts itself at the next idle moment; there is no root component and no reach
into another person's session, which is exactly what D108 requires.
"""

from __future__ import annotations

import os

from .platform import build_id_file

__all__ = ["installed_build_id", "running_build_id"]


def running_build_id() -> str:
    """The build this process started from, or "" when nothing says."""

    from_env = os.environ.get("NEUMAN_CLIENT_BUILD_ID", "").strip()
    if from_env:
        return from_env
    return installed_build_id()


def installed_build_id() -> str:
    """The build on disk now, read every time because a package may have replaced it."""

    try:
        return build_id_file().read_text(encoding="utf-8").strip()
    except OSError:
        return ""
