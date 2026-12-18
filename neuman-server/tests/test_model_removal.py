"""Removing a model from the catalog removes its grants everywhere (D152)."""

from __future__ import annotations

import json

import pytest
from surface import CATALOG, build_surface
from test_http_surface import as_peer

from neuman_server.foundation.state import read_overlay, write_overlay


def _baseline() -> dict:
    models = json.loads(json.dumps(CATALOG))["models"]
    models["m2"] = {
        "provider": "test-provider",
        "provider_model": "provider/m2",
        "context_tokens": 100000,
    }
    return {
        "schema_version": 3,
        "defaults": {
            "tools": ["fs_read"],
            "files_read": ["/srv/eng"],
            "auto_accept": "safe",
            "models": ["m", "m2"],
        },
        "roles": {
            "viewer": {"models": ["m", "m2"], "files_read": ["/srv/eng"]},
            "other": {"tools": ["fs_read"]},
        },
        "users": [{"name": "alice", "roles": ["viewer"]}, {"name": "bob"}],
        "providers": CATALOG["providers"],
        "models": models,
    }


@pytest.fixture
def surface(monkeypatch, tmp_path):
    return build_surface(monkeypatch, tmp_path, baseline=_baseline())


@pytest.fixture
def client(surface):
    with surface.client() as running:
        yield running


@pytest.fixture
def operator(monkeypatch, surface, client):
    surface.accounts.groups["neuman-admin"].add("alice")
    as_peer(monkeypatch, client, 1001, "alice")
    return client


def test_removing_a_model_strips_roles_defaults_and_overlays(surface, operator):
    overlay_dir = surface.services.settings.overlay_dir
    write_overlay(overlay_dir, "alice", {"models": ["m2", "m"], "max_iterations": 10})
    write_overlay(overlay_dir, "carol", {"models": ["m2"]})
    write_overlay(overlay_dir, "bob", {"files_read": ["/srv/eng"]})

    current = operator.get("/admin/baseline").json()["baseline"]
    document = json.loads(json.dumps(current))
    del document["models"]["m2"]

    response = operator.put("/admin/baseline", json={"baseline": document, "base": current})
    assert response.status_code == 200, response.text
    saved = response.json()["baseline"]

    assert saved["models"].keys() == {"m"}
    assert saved["defaults"]["models"] == ["m"]
    assert saved["roles"]["viewer"]["models"] == ["m"]
    assert saved["roles"]["viewer"]["files_read"] == ["/srv/eng"]
    assert saved["roles"]["other"] == {"tools": ["fs_read"]}

    assert read_overlay(overlay_dir, "alice") == {"models": ["m"], "max_iterations": 10}
    # An overlay list replaces the layers below; emptying it must not drop the
    # field and widen the account to whatever its roles grant.
    assert read_overlay(overlay_dir, "carol") == {"models": []}
    assert read_overlay(overlay_dir, "bob") == {"files_read": ["/srv/eng"]}

    assert surface.services.baseline["roles"]["viewer"]["models"] == ["m"]
    audit = surface.audit.rows[-1]
    assert audit.action == "settings.baseline_set"
    assert audit.payload["models_removed"] == ["m2"]
    assert audit.payload["overlays_pruned"] == ["alice", "carol"]


def test_a_stale_baseline_write_does_not_prune_an_overlay(surface, operator):
    overlay_dir = surface.services.settings.overlay_dir
    write_overlay(overlay_dir, "alice", {"models": ["m2"]})

    current = operator.get("/admin/baseline").json()["baseline"]
    document = json.loads(json.dumps(current))
    del document["models"]["m2"]

    stale = operator.put("/admin/baseline", json={"baseline": document, "base": {}})
    assert stale.status_code == 409
    assert read_overlay(overlay_dir, "alice") == {"models": ["m2"]}


def test_a_baseline_that_adds_a_model_prunes_nothing(surface, operator):
    overlay_dir = surface.services.settings.overlay_dir
    write_overlay(overlay_dir, "alice", {"models": ["m"]})

    current = operator.get("/admin/baseline").json()["baseline"]
    document = json.loads(json.dumps(current))
    document["models"]["m3"] = {
        "provider": "test-provider",
        "provider_model": "provider/m3",
        "context_tokens": 100000,
    }
    document["roles"]["viewer"]["models"].append("m3")

    response = operator.put("/admin/baseline", json={"baseline": document, "base": current})
    assert response.status_code == 200, response.text
    assert read_overlay(overlay_dir, "alice") == {"models": ["m"]}
    assert response.json()["baseline"]["roles"]["viewer"]["models"] == ["m", "m2", "m3"]
