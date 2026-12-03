"""The readiness checklist: one route, the same facts the page already has.

The point of `doctor` is that a fresh appliance can be read top-down. These
tests prove the route is guarded like every other `/admin` path, that the
listener sentence is the one the settings actually describe, and that a
missing piece of the appliance is a `todo` with a fix rather than a silence.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from surface import build_surface
from test_http_surface import as_peer

import neuman_server.composition.adminapi.doctor as doctor


@pytest.fixture
def make(monkeypatch, tmp_path):
    def build():
        surface = build_surface(monkeypatch, tmp_path)
        surface.accounts.groups["neuman-admin"].add("alice")
        return surface

    return build


def _doctor(monkeypatch, surface, uid: int = 1001, name: str = "alice"):
    with surface.client() as client:
        as_peer(monkeypatch, client, uid, name)
        response = client.get("/admin/doctor")
        assert response.status_code == 200, response.text
        return response.json()


def _by_id(body):
    return {check["id"]: check for check in body["checks"]}


def _manifest(directory: Path, variant: str, path: str | None = None) -> None:
    """Write the manifest an installed neuman-llama-* package leaves behind."""

    directory.mkdir(parents=True, exist_ok=True)
    binary = directory / f"llama-server-{variant}"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    binary.chmod(0o755)
    document = {
        "package": f"neuman-llama-{variant}",
        "variant": variant,
        "upstream": "b12939",
        "cuda": "12.8" if variant == "cuda12" else None,
        "ptx": [],
        "sass": [],
        "path": path or str(binary),
    }
    (directory / f"llama-{variant}.json").write_text(json.dumps(document), encoding="utf-8")


def _sample(surface, devices: list[dict[str, object]], reason: str = "") -> None:
    Path(surface.services.gpu.sample_path).write_text(
        json.dumps(
            {
                "available": bool(devices),
                "devices": devices,
                "processes": [],
                "unavailable_because": "" if devices else reason,
            }
        ),
        encoding="utf-8",
    )


def test_doctor_is_a_checklist_with_one_status_per_check(monkeypatch, make):
    body = _doctor(monkeypatch, make())
    assert body["product"] == "neuman"
    assert body["role"] == "server"
    assert body["checks"], body
    statuses = {check["status"] for check in body["checks"]}
    assert statuses <= {"ok", "todo", "warn", "error", "info", "cannot"}


def test_a_loopback_appliance_says_so_without_calling_itself_unfinished(monkeypatch, make):
    checks = _by_id(_doctor(monkeypatch, make()))
    assert "loopback only" in checks["listen"]["summary"]
    # A local-only appliance is a complete configuration, not a todo. The
    # network line says what it would take to serve another computer.
    assert checks["network"]["status"] == "info"
    assert checks["tls"]["status"] == "info"


def test_no_roles_is_a_todo_with_the_page_that_fixes_it(monkeypatch, make):
    checks = _by_id(_doctor(monkeypatch, make()))
    assert checks["roles"]["status"] == "todo"
    assert "Roles" in checks["roles"]["fix"]


def test_a_loopback_listener_needs_no_firewall_rule(monkeypatch, make):
    checks = _by_id(_doctor(monkeypatch, make()))
    assert checks["firewall"]["status"] == "info"


def test_the_live_doctor_cannot_see_the_host_firewall_on_a_network_listener(monkeypatch, make):
    """`cannot` is an answer. A guessed firewall check is worse than none."""

    import dataclasses

    surface = make()
    settings = dataclasses.replace(surface.services.settings, bind="::")
    surface.services.settings = settings
    checks = _by_id(_doctor(monkeypatch, surface))
    assert checks["firewall"]["status"] == "cannot"
    assert "ufw status" in checks["firewall"]["fix"]


def test_the_doctor_route_is_guarded_like_every_admin_route(monkeypatch, make):
    with make().client() as client:
        # No peer credential: the guard refuses before the route.
        assert client.get("/admin/doctor").status_code in (401, 403)


def test_an_ipv6_bind_is_bracketed_in_the_listener_line(monkeypatch, make):
    """`::` and `:::8443` are different strings; the checklist says the first."""

    import dataclasses

    surface = make()
    settings = dataclasses.replace(surface.services.settings, bind="::")
    surface.services.settings = settings
    checks = _by_id(_doctor(monkeypatch, surface))
    assert checks["listen"]["summary"].startswith("[::]:8443")


def test_an_installed_cpu_engine_is_named_with_its_build(monkeypatch, make, tmp_path):
    share = tmp_path / "share"
    monkeypatch.setattr(doctor, "_LLAMA_MANIFEST_DIR", share)
    _manifest(share, "cpu")
    checks = _by_id(_doctor(monkeypatch, make()))
    assert checks["engine"]["status"] == "ok"
    assert "neuman-llama-cpu" in checks["engine"]["summary"]
    assert "b12939" in checks["engine"]["summary"]
    assert checks["runtime"]["status"] == "info"
    assert "engine is installed" in checks["runtime"]["summary"]


def test_a_cuda_engine_without_a_gpu_is_a_warning(monkeypatch, make, tmp_path):
    share = tmp_path / "share"
    monkeypatch.setattr(doctor, "_LLAMA_MANIFEST_DIR", share)
    _manifest(share, "cuda12")
    surface = make()
    _sample(surface, [], reason="no nvidia-smi on PATH")
    checks = _by_id(_doctor(monkeypatch, surface))
    assert checks["engine"]["status"] == "warn"
    assert "no GPU" in checks["engine"]["summary"]
    assert "driver" in checks["engine"]["fix"]


def test_a_cuda_engine_below_volta_is_a_warning(monkeypatch, make, tmp_path):
    share = tmp_path / "share"
    monkeypatch.setattr(doctor, "_LLAMA_MANIFEST_DIR", share)
    _manifest(share, "cuda12")
    surface = make()
    _sample(
        surface,
        [
            {
                "index": 0,
                "name": "GTX 1080",
                "memory_used_mb": 0,
                "memory_total_mb": 8192,
                "utilization_pct": 0,
                "driver_version": "535.0",
                "compute_cap": "6.1",
            }
        ],
    )
    checks = _by_id(_doctor(monkeypatch, surface))
    assert checks["engine"]["status"] == "warn"
    assert "6.1" in checks["engine"]["summary"]
    assert "cpu" in checks["engine"]["fix"]


def test_a_cuda_engine_on_a_v100_is_ok(monkeypatch, make, tmp_path):
    share = tmp_path / "share"
    monkeypatch.setattr(doctor, "_LLAMA_MANIFEST_DIR", share)
    _manifest(share, "cuda12")
    surface = make()
    _sample(
        surface,
        [
            {
                "index": 0,
                "name": "Tesla V100",
                "memory_used_mb": 0,
                "memory_total_mb": 32768,
                "utilization_pct": 0,
                "driver_version": "535.0",
                "compute_cap": "7.0",
            }
        ],
    )
    checks = _by_id(_doctor(monkeypatch, surface))
    assert checks["engine"]["status"] == "ok"
    assert "CUDA 12.8" in checks["engine"]["summary"]


def test_a_manifest_with_a_missing_server_is_an_error(monkeypatch, make, tmp_path):
    share = tmp_path / "share"
    monkeypatch.setattr(doctor, "_LLAMA_MANIFEST_DIR", share)
    _manifest(share, "cpu", path=str(share / "not-there"))
    checks = _by_id(_doctor(monkeypatch, make()))
    assert checks["engine"]["status"] == "error"
    assert "missing llama-server" in checks["engine"]["summary"]


def test_a_connected_client_is_named_with_its_shape_and_floor(monkeypatch, make):
    """The fleet answer is account@machine, release and shape — not a count."""

    surface = make()
    surface.services.execution.connected_names = ["alice"]
    checks = _by_id(_doctor(monkeypatch, surface))
    assert checks["clients"]["status"] == "warn"
    assert "alice@ernest" in checks["clients"]["summary"]
    assert "shape 1" in checks["clients"]["summary"]
    assert "below the floor" in checks["clients"]["detail"]
