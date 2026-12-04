"""What an update would do to this appliance, answered before it is taken.

The two facts that make an update a decision rather than a leap are already on
the machine: `apt` knows which version the repository offers, and that version's
control fields say which schema it expects. Reading them here means the operator
learns "this migrates 7→8, take a backup" from the appliance instead of from a
release page and their memory of what they installed.

The control fields are the deb's own declaration (`X-Neuman-Schema`,
`X-Neuman-Min-Client`, set by `deploy/ubuntu/build.sh`). A package built without
them is old enough that its answer is unknown, and unknown is printed as unknown
rather than as "no migration" — the one direction a wrong guess must not take.

Nothing here reaches the network. `apt-cache` reads the lists `apt-daily` already
fetched; a machine that has not updated them says "cannot tell", which is true.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

__all__ = ["Candidate", "report"]

# The build id the package installs. It is the fallback for a host where
# `dpkg-query` cannot answer, and it carries the Debian revision the version
# comparison needs.
BUILD_ID = "/usr/share/neuman/build-id"


def _default_run(argv: list[str]) -> str:
    """Run one local query and return stdout, or empty when it cannot be run.

    Empty rather than raising: every caller here has an honest "cannot tell"
    answer, and a missing `apt-cache` is a fact about the host (a NixOS
    appliance), not an error in the command.
    """

    try:
        completed = subprocess.run(
            argv,
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return completed.stdout if completed.returncode == 0 else ""


def _default_compare(installed: str, available: str) -> bool | None:
    """Whether `available` is newer, by Debian's own ordering.

    `dpkg --compare-versions` answers with its exit status and prints nothing,
    so it cannot share the stdout-returning runner above. `None` when dpkg is
    absent: a guess here would either invent an update or hide one.
    """

    try:
        completed = subprocess.run(
            ["dpkg", "--compare-versions", installed, "lt", available],
            check=False,
            capture_output=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode == 0:
        return True
    if completed.returncode == 1:
        return False
    return None


@dataclass(frozen=True, slots=True)
class Candidate:
    """One version the repository offers, and what its control file claims."""

    version: str
    schema: int | None
    min_client: str | None


def _int(value: str | None) -> int | None:
    return int(value) if value and value.isdigit() else None


def installed_version(run: Callable[[list[str]], str]) -> str | None:
    """The installed package's version, with its Debian revision."""

    out = run(["dpkg-query", "-W", "-f=${Version}", "neuman"]).strip()
    if out:
        return out
    try:
        with open(BUILD_ID, encoding="utf-8") as handle:
            text = handle.read().strip()
    except OSError:
        return None
    # `deb 0.3.0+deb1`, written by the package's build script.
    return text.split(None, 1)[1] if text.startswith("deb ") else None


def _policy(text: str) -> tuple[str | None, str | None]:
    """The installed and candidate versions from `apt-cache policy`."""

    installed = candidate = None
    for line in text.splitlines():
        match = re.match(r"\s*(Installed|Candidate):\s*(\S+)", line)
        if not match:
            continue
        value = match.group(2)
        if value == "(none)":
            continue
        if match.group(1) == "Installed":
            installed = value
        else:
            candidate = value
    return installed, candidate


def _fields(text: str) -> dict[str, str]:
    """One stanza of `apt-cache show`, as a mapping.

    Fields are case-insensitive by specification; the ones this reads are
    spelled as the build script writes them, and a lowercased copy is kept so a
    repository that re-cases them still answers.
    """

    found: dict[str, str] = {}
    for line in text.splitlines():
        if not line.strip():
            if found:
                break
            continue
        name, _, value = line.partition(":")
        found[name.strip().lower()] = value.strip()
    return found


def candidate(run: Callable[[list[str]], str]) -> tuple[Candidate | None, str | None]:
    """The version the repository offers, or why it cannot be named.

    Returns `(candidate, reason)`. `reason` is not an error: "no repository" and
    "already newest" are different answers with different fixes, and the caller
    prints one of them.
    """

    policy = run(["apt-cache", "policy", "neuman"])
    _installed, newest = _policy(policy)
    if newest is None:
        return None, "no_repository"
    fields = _fields(run(["apt-cache", "show", f"neuman={newest}"]))
    return (
        Candidate(
            version=newest,
            schema=_int(fields.get("x-neuman-schema")),
            min_client=fields.get("x-neuman-min-client") or None,
        ),
        None,
    )


def report(
    status: dict[str, Any] | None,
    *,
    run: Callable[[list[str]], str] = _default_run,
    compare: Callable[[str, str], bool | None] = _default_compare,
) -> dict[str, Any]:
    """Everything `neuman-admin upgrade-check` prints, as one payload."""

    status = status if isinstance(status, dict) else {}
    schema = status.get("schema") if isinstance(status.get("schema"), dict) else {}
    applied = schema.get("applied") if isinstance(schema.get("applied"), int) else None
    expected = schema.get("expected") if isinstance(schema.get("expected"), int) else None

    installed = installed_version(run)
    available, reason = candidate(run)
    payload: dict[str, Any] = {
        "installed": installed,
        "schema": {"applied": applied, "expected": expected},
        "candidate": None,
        "update": False,
        "migrates": None,
        "steps": [],
        "detail": "",
    }

    if reason == "no_repository":
        payload["detail"] = (
            "This appliance has no Neuman apt repository; it was installed another way. "
            "A NixOS install moves its flake input and rebuilds, and a .deb from the "
            "download page is replaced by installing the newer file."
        )
        return payload

    if available is None:  # pragma: no cover - `candidate` returns one or the other
        payload["detail"] = "No version could be read from the repository."
        return payload

    payload["candidate"] = {
        "version": available.version,
        "schema": available.schema,
        "min_client": available.min_client,
    }

    if installed is None:
        payload["detail"] = (
            f"The repository offers {available.version}, but the installed version "
            "could not be read; compare it with `neuman-admin status` before upgrading."
        )
        return payload

    newer = False if installed == available.version else compare(installed, available.version)
    if newer is False:
        payload["detail"] = f"Neuman {installed} is the newest version the repository has."
        return payload
    if newer is None:
        payload["detail"] = (
            f"The repository offers {available.version} and {installed} is installed. "
            "The upgrade order could not be compared; check the release notes."
        )
        return payload

    payload["update"] = True
    migrating = (
        available.schema is not None and applied is not None and available.schema > applied
    )
    payload["migrates"] = migrating if available.schema is not None else None
    payload["detail"] = f"Neuman {available.version} is available; {installed} is installed."

    if available.schema is None:
        payload["detail"] += (
            " The package does not say which schema it expects, so whether it "
            "migrates is unknown; read the release notes."
        )
    elif migrating:
        payload["detail"] += (
            f" It migrates the database {applied}→{available.schema}, and a "
            "migration is forward-only — the backup is the way back."
        )
        payload["steps"].append(
            "neuman-admin backup /var/lib/neuman/backups/pre-"
            f"{available.version.split('+', 1)[0]}-$(date +%F)"
        )
    elif applied is not None:
        payload["detail"] += " It does not migrate the database."

    if available.min_client:
        payload["detail"] += f" It accepts clients from {available.min_client} or newer."

    payload["steps"].append("sudo apt update && sudo apt install --only-upgrade neuman")
    if payload["migrates"]:
        payload["steps"].append("neuman-admin status   # applied == expected after the restart")
    payload["steps"].append("neuman-admin doctor")
    return payload
