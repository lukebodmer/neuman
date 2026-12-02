"""How much memory this machine can give a model, in both the kinds it can use.

`neuman-server` runs with `PrivateDevices=yes`, so it never asks a device (D30);
the GPU's memory reaches it through the sampler's file, which `adapters/gpu.py`
reads. System memory is not a device. `/proc/meminfo` is readable by the process
as it stands, and asking the sampler unit for it would widen the one unit that
holds the GPU to answer a question that unit is not the only source of.

The two are read together because a model too large for the card is not
necessarily too large for the machine: llama.cpp offloads layers to the CPU, so
the honest comparison is against the GPU's memory *and* this one (D133). With
the GPU alone the panel could only ever say "larger than the card", which is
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

    One figure per kind, because that is all the fit rule needs and all a panel
    can honestly draw: a model split across two cards is beyond what a single
    number says, and the largest is what this appliance has always reported. On
    one card, which is what the appliance is tested on, the figures are exact.

    Absent is None, never zero: a machine with no GPU sample may have a card in
    it, and a caller that reads 0 would refuse a load that would have worked.
    """

    devices = [device for device in sample.get("devices") or [] if isinstance(device, dict)]
    totals = [
        device["memory_total_mb"]
        for device in devices
        if isinstance(device.get("memory_total_mb"), int)
    ]
    free = [
        device["memory_total_mb"] - device["memory_used_mb"]
        for device in devices
        if isinstance(device.get("memory_total_mb"), int)
        and isinstance(device.get("memory_used_mb"), int)
    ]
    available = bool(sample.get("available")) and bool(totals)
    largest = max(devices, key=lambda device: device.get("memory_total_mb") or 0, default={})

    return {
        "name": largest.get("name") if available else None,
        "count": len(totals) if available else 0,
        "vram_total_mib": max(totals) if available else None,
        "vram_free_mib": max(free) if available and free else None,
        "ram_mib": ram_mib(),
        # The sampler's own reason, when there is no GPU figure. "no GPU" and
        # "the sampler has not run yet" are different sentences to an operator,
        # and the sampler already distinguishes them (N79).
        "unavailable_because": (
            "" if available else str(sample.get("unavailable_because") or "no GPU sample yet")
        ),
    }
