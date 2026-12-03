"""macOS host facts.

macOS is not XDG: state belongs under `~/Library/Application Support`, and the
per-session runtime directory is `$TMPDIR` rather than `XDG_RUNTIME_DIR`.
Chromium is normally an app bundle, not a name on `PATH`, and Chromium must not
be given Linux's Ozone flags.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

_APP_PATHS = (
    "Google Chrome.app/Contents/MacOS/Google Chrome",
    "Chromium.app/Contents/MacOS/Chromium",
)


def default_build_id_file() -> Path:
    # The package's wrapper points NEUMAN_CLIENT_BUILD_ID_FILE at the copy
    # inside Neuman.app, so this is only the path a hand-built payload uses.
    return Path("/usr/local/share/neuman-client/build-id")


def home_dir() -> Path:
    return Path.home()


def default_state_dir() -> Path:
    return home_dir() / "Library" / "Application Support" / "Neuman" / "client"


def runtime_dir() -> Path | None:
    value = os.environ.get("TMPDIR")
    return Path(value) if value else None


def browser_profile_dir(browser: str | None = None) -> Path:
    # macOS confines an app rather than a path: TCC withholds a folder until
    # the user consents, and then prompts, so a profile is never unopenable in
    # the way snap confinement makes it. `doctor` reports the consent it needs.
    return home_dir() / "Library" / "Application Support" / "Neuman" / "browser"


def browser_is_confined(browser: str | None) -> bool:
    # TCC is a consent on a folder, not a confinement of a browser's profile.
    return False


def browser_profile_refusal(browser: str | None, profile: Path) -> str | None:
    # No path is unopenable here for a packaging reason; see browser_profile_dir.
    return None


def browser_copy_source() -> Path:
    """The user's real browser profile, seeded once by `--profile copy`.

    Chrome first, then Chromium: a Neuman profile can be driven by either, and
    copying nothing while the operator believed copy mode was on is the failure
    D108 fixed for Linux. The first that exists wins; `--copy-source` names one
    explicitly when neither is where this expects.
    """

    base = home_dir() / "Library" / "Application Support"
    candidates = (base / "Google" / "Chrome", base / "Chromium")
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def find_chromium() -> str | None:
    for root in (Path("/Applications"), home_dir() / "Applications"):
        for relative in _APP_PATHS:
            candidate = root / relative
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    for name in ("chromium", "google-chrome"):
        found = shutil.which(name)
        if found:
            return found
    return None


def adopt_display() -> str | None:
    # macOS has one window server, and nothing to name in the environment.
    return "native"


def display_args() -> list[str]:
    # No Wayland and no X11 on macOS; Chromium starts its normal native window.
    return []


def tcc_status() -> dict[str, str]:
    report: dict[str, str] = {}
    for name in ("Desktop", "Documents", "Downloads"):
        folder = home_dir() / name
        if not folder.is_dir():
            report[name] = "missing"
            continue
        try:
            with os.scandir(folder) as entries:
                next(entries, None)
        except PermissionError:
            report[name] = "denied"
        except OSError:
            report[name] = "error"
        else:
            report[name] = "ok"
    return report


def open_url(url: str) -> bool:
    try:
        subprocess.run(["/usr/bin/open", url], check=False, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def start_service() -> bool:
    """Kickstart the LaunchAgent that runs this client."""

    launchctl = shutil.which("launchctl")
    if launchctl is None:
        return False
    try:
        completed = subprocess.run(
            [launchctl, "kickstart", "-k", f"gui/{os.getuid()}/dev.neuman.client"],
            check=False,
            capture_output=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return completed.returncode == 0


def service_status_hint() -> str:
    return f"launchctl print gui/{os.getuid()}/dev.neuman.client"


def runtime_hint() -> str:
    return "check TMPDIR is set and owned by this user"
