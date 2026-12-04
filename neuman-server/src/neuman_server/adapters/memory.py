"""How much memory this machine can give a model, in both the kinds it can use.

`neuman-server` runs with `PrivateDevices=yes`, so it never asks a device (D30);
the GPUs' memory reaches it through the sampler's file, which `adapters/gpu.py`
reads. System memory is not a device. `/proc/meminfo` is readable by the process
as it stands, and asking the sampler unit for it would widen the one unit that
holds the GPUs to answer a question that unit is not the only source of.

The two are read together because a model too large for the cards is not
necessarily too large for the machine: llama.cpp offloads layers to the CPU, so
the honest comparison is against the cards' memory *and* this one (D133). With
the cards alone the panel could only ever say "larger than the cards", which is
true both of a 27B on an 8 GiB card that runs at a few tokens a second and of a
502 GB model that cannot run at all — the difference that decides whether
anything should be downloaded.
"""

from __future__ import annotations

from typing import Any

__all__ = ["machine_memory", "ram_mib"]


def ram_mib() -> int | None:
    """`MemTotal` in MiB, or None when there is no `/proc/meminfo` to read.

    Linux reports it in KiB under a `kB` label; the arithmetic here is MiB
    throughout, because that is what the GPU sample counts in.
    """

    try:
        with open("/proc/meminfo", encoding="ascii") as handle:
            for line in handle:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        return None
    return None


def machine_memory(sample: dict[str, Any]) -> dict[str, Any]:
    """The GPU sample and the system's memory, as one answer.

    The devices are the source. `total_mib` and `free_mib` are the aggregate
    the runtime can use when llama.cpp splits a model across every card it can
    see; `largest_mib` and `name` describe the largest card, and `devices`
    carries each one so a panel can show an uneven machine rather than hide it.

    The old `vram_total_mib`/`vram_free_mib` names remain for one release as
    the largest card's figures: a 0.3.0 administration page reads them and
    draws "largest of N", which stays true while it is still in the field
    (D111). New code reads `total_mib`, `free_mib` and `devices`.

    Absent is None, never zero: a machine with no GPU sample may have a card in
    it, and a caller that reads 0 would refuse a load that would have worked.
    """

    devices = [device for device in sample.get("devices") or [] if isinstance(device, dict)]
    reported: list[dict[str, Any]] = []
    for device in devices:
        total = device.get("memory_total_mb")
        if not isinstance(total, int):
            continue
        used = device.get("memory_used_mb")
        reported.append(
            {
                "index": device.get("index"),
                "name": device.get("name"),
                "total_mib": total,
                "used_mib": used if isinstance(used, int) else None,
                "free_mib": total - used if isinstance(used, int) else None,
            }
        )

    available = bool(sample.get("available")) and bool(reported)
    if not available:
        return {
            "name": None,
            "count": 0,
            "devices": [],
            "total_mib": None,
            "free_mib": None,
            "largest_mib": None,
            "vram_total_mib": None,
            "vram_free_mib": None,
            "ram_mib": ram_mib(),
            # The sampler's own reason, when there is no GPU figure. "no GPU" and
            # "the sampler has not run yet" are different sentences to an operator,
            # and the sampler already distinguishes them (N79).
            "unavailable_because": str(
                sample.get("unavailable_because") or "no GPU sample yet"
            ),
        }

    totals = [device["total_mib"] for device in reported]
    known_free = [device["free_mib"] for device in reported if device["free_mib"] is not None]
    all_free_known = len(known_free) == len(reported)
    largest = max(reported, key=lambda device: device["total_mib"])

    return {
        "name": largest["name"],
        "count": len(reported),
        "devices": reported,
        "total_mib": sum(totals),
        # A partial free figure would understate the room on a machine whose
        # other devices are fine; unknown is the honest answer, and the fit
        # rule falls back to the total rather than refusing on a number it
        # does not have.
        "free_mib": sum(known_free) if all_free_known else None,
        "largest_mib": max(totals),
        # Deprecated for one release: the largest card, as a 0.3.0 page expects.
        "vram_total_mib": max(totals),
        "vram_free_mib": max(known_free) if known_free else None,
        "ram_mib": ram_mib(),
        "unavailable_because": "",
    }
