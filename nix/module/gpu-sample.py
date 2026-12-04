"""Sample GPU state into a file the server can read.

This unit exists because of one line in `neuman-server.service`:
`PrivateDevices=yes`. The server cannot see `/dev/nvidia*`, deliberately — it is
the process the untrusted network talks to, and giving it device access so it can
draw a status bar would trade the appliance's central hardening for a
convenience.

So the device access lives here, in a unit that does nothing else: no database, no
network, no ability to start or stop anything. It runs `nvidia-smi`, writes JSON,
and exits. A file is the entire interface between the two, which means the worst a
compromise of this unit yields is a lie about how full the GPU is.

Written atomically — temp file then rename — because the server may read at any
moment and a half-written JSON file is a parse error rather than stale data.

`nvidia-smi` absent is not an error. An appliance with no NVIDIA GPU is an
ordinary appliance; it gets a report saying so rather than a failed unit that an
operator has to investigate.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

# The fields every driver understands. `driver_version` and `compute_cap` are
# extra: the doctor needs them to say whether an installed CUDA engine can run
# on this card (D137), but an older driver rejects `compute_cap` outright. A
# sampler that reported no GPU at all because one optional field was unknown
# would regress every panel on that driver, so the query is retried without
# them and the device is still reported with what it could answer.
GPU_FIELDS = ("index", "name", "memory.used", "memory.total", "utilization.gpu")
EXTRA_FIELDS = ("driver_version", "compute_cap")


def _run(args: list[str]) -> tuple[str | None, str]:
    """Output, and *why* there is none.

    The reason matters as much as the result. `available: false` used to mean four
    different things — no driver, a version mismatch, a timeout, or a sampler that had
    never run — and an operator looking at a panel that says "no GPU detected" on a
    machine with a 3090 in it has no way to tell which. So the failure is carried
    forward and reported (N79).
    """

    try:
        done = subprocess.run(args, capture_output=True, timeout=15)
    except FileNotFoundError:
        return None, "no `nvidia-smi` on PATH; `services.neuman.gpuTools` is unset"
    except OSError as error:
        return None, f"could not run nvidia-smi: {error}"
    except subprocess.TimeoutExpired:
        return None, "nvidia-smi did not answer within 15s"

    if done.returncode != 0:
        # Both streams, because `nvidia-smi` prints the version mismatch to
        # **stdout** — checked — and reading only stderr reported the useless
        # `exit 18` for the single most confusing failure here: a tool that exists,
        # runs, and finds nothing.
        detail = (done.stderr or b"").decode("utf-8", "replace").strip() or (
            done.stdout or b""
        ).decode("utf-8", "replace").strip()
        first = detail.splitlines()[0] if detail else f"exit {done.returncode}"
        return None, first

    return done.stdout.decode("utf-8", "replace"), ""


def _query(smi: str, fields: tuple[str, ...]) -> tuple[str | None, str]:
    return _run([smi, f"--query-gpu={','.join(fields)}", "--format=csv,noheader,nounits"])


def _devices(smi: str) -> tuple[list[dict[str, object]], str]:
    fields = (*GPU_FIELDS, *EXTRA_FIELDS)
    out, why = _query(smi, fields)
    if out is None:
        # A driver that does not know `compute_cap` still knows the driver
        # version; the doctor can say the capability is unsampled rather than
        # the whole sample being missing.
        fields = (*GPU_FIELDS, "driver_version")
        out, why = _query(smi, fields)
    if out is None:
        fields = GPU_FIELDS
        out, why = _query(smi, fields)
    if out is None:
        return [], why

    devices: list[dict[str, object]] = []
    for line in out.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != len(fields):
            continue
        try:
            device: dict[str, object] = {
                "index": int(parts[0]),
                "name": parts[1],
                "memory_used_mb": int(parts[2]),
                "memory_total_mb": int(parts[3]),
                "utilization_pct": int(parts[4]),
            }
        except ValueError:
            # A field that is not a number — `[N/A]` on some drivers — makes that
            # one device unreportable rather than the whole sample.
            continue
        if "driver_version" in fields:
            device["driver_version"] = parts[fields.index("driver_version")]
        if "compute_cap" in fields:
            device["compute_cap"] = parts[fields.index("compute_cap")]
        devices.append(device)
    return devices, ""


def _processes(smi: str) -> list[dict[str, object]]:
    """Which processes hold VRAM, so the panel can attribute it.

    Names only, never command lines: a command line can contain a path or an
    argument that says more about the machine than a status panel should, and the
    process *name* is enough to tell a model runtime from a desktop compositor.

    One entry per process. `nvidia-smi --query-compute-apps` reports a process
    once per card it holds, so a model split across four GPUs arrives as four
    rows with the same pid; summing them is what lets the server credit the
    model with its whole footprint instead of failing its "one runtime" check.
    """

    out, _why = _run(
        [
            smi,
            "--query-compute-apps=pid,process_name,used_memory",
            "--format=csv,noheader,nounits",
        ]
    )
    if out is None:
        return []

    processes: dict[int, dict[str, object]] = {}
    for line in out.splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) != 3:
            continue
        try:
            pid = int(parts[0])
            memory = int(parts[2])
        except ValueError:
            continue
        entry = processes.get(pid)
        if entry is None:
            processes[pid] = {
                "pid": pid,
                "name": os.path.basename(parts[1]),
                "memory_mb": memory,
            }
        else:
            entry["memory_mb"] = int(entry["memory_mb"]) + memory
    return list(processes.values())


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: gpu-sample.py <output.json>", file=sys.stderr)
        return 2

    target = argv[1]
    smi = os.environ.get("NEUMAN_NVIDIA_SMI", "nvidia-smi")

    devices, why = _devices(smi)
    report = {
        "sampled_at": time.time(),
        # Distinguishes "no GPU on this machine" from "the sampler has not run
        # yet", which the server otherwise cannot tell apart from a missing file.
        "available": bool(devices),
        # And *why* there is none, when there is none. A panel saying "no GPU
        # detected" on a machine with a 3090 in it is worse than one saying
        # "Driver/library version mismatch", which is a sentence an operator can act
        # on.
        "unavailable_because": "" if devices else why,
        "devices": devices,
        "processes": _processes(smi) if devices else [],
    }

    # Temp-then-rename: the server may read at any instant, and `os.replace` is
    # atomic on the same filesystem, so a reader sees either the old sample or the
    # new one and never a truncated file.
    temporary = f"{target}.new"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(report, handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(temporary, 0o644)
    os.replace(temporary, target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
