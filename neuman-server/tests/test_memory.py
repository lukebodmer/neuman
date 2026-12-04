"""What the sampler's device list becomes for the rest of the server.

The devices are the source; the totals are what the runtime can split across.
The old per-card names remain for one release because a 0.3.0 page reads them
and draws "largest of N", which stays true (D111).
"""

from __future__ import annotations

from neuman_server.adapters.memory import machine_memory


def _device(index: int, total: int, used: int) -> dict[str, object]:
    return {
        "index": index,
        "name": "Tesla V100-DGXS-32GB",
        "memory_total_mb": total,
        "memory_used_mb": used,
    }


def test_four_devices_are_one_aggregate_and_four_facts():
    machine = machine_memory(
        {
            "available": True,
            "devices": [
                _device(0, 32768, 1024),
                _device(1, 32768, 2048),
                _device(2, 32768, 3072),
                _device(3, 32768, 4096),
            ],
        }
    )

    assert machine["count"] == 4
    assert machine["total_mib"] == 131072
    assert machine["free_mib"] == 131072 - 10240
    assert machine["largest_mib"] == 32768
    assert [device["free_mib"] for device in machine["devices"]] == [
        31744,
        30720,
        29696,
        28672,
    ]
    # The 0.3.0 names stay the largest card's figures.
    assert machine["vram_total_mib"] == 32768
    assert machine["vram_free_mib"] == 31744


def test_a_partial_free_figure_is_unknown_not_an_underestimate():
    machine = machine_memory(
        {
            "available": True,
            "devices": [
                _device(0, 32768, 1024),
                {"index": 1, "name": "Tesla V100-DGXS-32GB", "memory_total_mb": 32768},
            ],
        }
    )

    assert machine["total_mib"] == 65536
    assert machine["free_mib"] is None
    # The legacy figure is still a true per-card number.
    assert machine["vram_free_mib"] == 31744


def test_no_sample_is_none_not_zero():
    machine = machine_memory({"available": False, "unavailable_because": "driver mismatch"})

    assert machine["count"] == 0
    assert machine["devices"] == []
    assert machine["total_mib"] is None
    assert machine["free_mib"] is None
    assert machine["vram_total_mib"] is None
    assert machine["unavailable_because"] == "driver mismatch"
