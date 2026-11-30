"""Reports: a person's window state, sent to the appliance's administrators.

The routes are exercised through the real Starlette app with the stores faked
(`surface.py`), because the properties that matter here are the ones in
`composition/http`: authentication, CSRF, ownership of the session a report
names, the envelope bounds, and the admin boundary on the inbox. The SQL is the
appliance VM test's job.
"""

from __future__ import annotations

import base64
import json

import pytest
from surface import ORIGIN, build_surface

COOKIE = "neuman_session"


@pytest.fixture
def surface(monkeypatch, tmp_path):
    return build_surface(monkeypatch, tmp_path)


@pytest.fixture
def client(surface):
    with surface.client() as running:
        yield running


def authenticate(surface, client, name: str = "alice") -> str:
    token, csrf = surface.login(name)
    client.cookies.set(COOKIE, token)
    return csrf


def _report(surface, client, **overrides):
    csrf = authenticate(surface, client)
    body = {
        "format": 1,
        "description": "The transcript stopped halfway through a reply.",
        "snapshot": {"format": 1, "session": {"branch": "abc"}},
        "session_id": None,
        "branch_id": None,
        "seq": None,
        "screenshot": None,
    }
    body.update(overrides)
    return client.post(
        "/api/reports",
        json=body,
        headers={"x-csrf-token": csrf, "origin": ORIGIN},
    )


def _png() -> str:
    """A byte string with a PNG signature and IHDR; the route never decodes more."""

    header = (
        b"\x89PNG\r\n\x1a\n"
        + (13).to_bytes(4, "big")
        + b"IHDR"
        + (1).to_bytes(4, "big")
        + (1).to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
        + b"\x00" * 4
    )
    return base64.b64encode(header).decode()


# -- filing -----------------------------------------------------------------


def test_a_report_is_stored_and_audited_without_its_content(surface, client):
    response = _report(surface, client, description="a word I do not want in the chain")
    assert response.status_code == 201
    assert response.json()["id"] in surface.reports.rows

    entry = next(row for row in surface.audit.rows if row.action == "report.filed")
    assert entry.actor == "alice"
    assert "a word I do not want" not in json.dumps(entry.payload)
    assert entry.payload["report_id"] == response.json()["id"]


def test_a_report_names_only_a_session_the_caller_can_see(surface, client):
    mine = surface.agent_sessions.seed(account_id="acct-alice")
    theirs = surface.agent_sessions.seed(account_id="acct-bob")

    ok = _report(
        surface,
        client,
        session_id=mine.id,
        branch_id=mine.branch_id,
        seq=7,
    )
    assert ok.status_code == 201
    assert surface.reports.rows[ok.json()["id"]]["session_id"] == mine.id

    refused = _report(
        surface,
        client,
        session_id=theirs.id,
        branch_id=theirs.branch_id,
    )
    assert refused.status_code == 404
    assert len(surface.reports.rows) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"format": 2},
        {"description": ""},
        {"description": "   "},
        {"snapshot": []},
        {"snapshot": {"x": "a" * 70_000}},
        {"screenshot": "not base64"},
        {"screenshot": base64.b64encode(b"not a png").decode()},
        {"branch_id": "abc"},
        {"seq": -1},
    ],
)
def test_a_bad_envelope_is_refused(surface, client, overrides):
    response = _report(surface, client, **overrides)
    assert response.status_code in (400, 413), response.text
    assert not surface.reports.rows


def test_a_report_needs_a_csrf_token(surface, client):
    authenticate(surface, client)
    response = client.post(
        "/api/reports",
        json={"format": 1, "description": "x", "snapshot": {}},
    )
    assert response.status_code == 403
    assert not surface.reports.rows


def test_an_unauthenticated_report_is_refused(client):
    response = client.post(
        "/api/reports", json={"format": 1, "description": "x", "snapshot": {}}
    )
    assert response.status_code in (401, 403)


def test_the_screenshot_is_stored_with_the_report(surface, client):
    response = _report(surface, client, screenshot=_png())
    assert response.status_code == 201
    report_id = response.json()["id"]
    assert report_id in surface.reports.pictures
    assert surface.reports.rows[report_id]["screenshot_sha256"] == "fake"


# -- the inbox --------------------------------------------------------------


def test_only_an_administrator_reads_the_inbox(surface, client):
    _report(surface, client)

    assert client.get("/api/admin/reports").status_code == 403

    authenticate(surface, client, "carol")
    listed = client.get("/api/admin/reports")
    assert listed.status_code == 200
    assert len(listed.json()["reports"]) == 1
    assert listed.json()["new"] == 1


def test_the_list_carries_no_snapshot_and_no_picture(surface, client):
    _report(surface, client, screenshot=_png())
    authenticate(surface, client, "carol")
    report = client.get("/api/admin/reports").json()["reports"][0]
    assert "snapshot" not in report
    assert "content" not in report
    assert report["screenshot"] is True


def test_reading_a_report_marks_it_read_and_audits_it(surface, client):
    created = _report(surface, client).json()
    authenticate(surface, client, "carol")

    detail = client.get(f"/api/admin/reports/{created['id']}")
    assert detail.status_code == 200
    assert detail.json()["snapshot"]["format"] == 1
    assert detail.json()["read_at"] is not None
    assert surface.reports.rows[created["id"]]["read_at"] is not None

    entry = next(row for row in surface.audit.rows if row.action == "report.read")
    assert entry.actor == "carol"
    assert entry.payload["report_id"] == created["id"]
    assert "description" not in entry.payload


def test_the_screenshot_route_is_administrator_only(surface, client):
    created = _report(surface, client, screenshot=_png()).json()
    path = f"/api/admin/reports/{created['id']}/screenshot"

    assert client.get(path).status_code == 403

    authenticate(surface, client, "carol")
    picture = client.get(path)
    assert picture.status_code == 200
    assert picture.headers["content-type"] == "image/png"
    assert picture.content.startswith(b"\x89PNG")
    assert "attachment" in client.get(f"{path}?download=1").headers["content-disposition"]


def test_closing_and_deleting_are_audited(surface, client):
    created = _report(surface, client).json()
    csrf = authenticate(surface, client, "carol")

    closed = client.post(
        f"/api/admin/reports/{created['id']}/close",
        json={"note": "the client was old"},
        headers={"origin": ORIGIN, "x-csrf-token": csrf},
    )
    assert closed.status_code == 200
    assert surface.reports.rows[created["id"]]["closed_at"] is not None
    assert surface.reports.rows[created["id"]]["handled_by"] == "carol"

    assert client.get("/api/admin/reports?status=closed").json()["reports"]
    assert client.get("/api/admin/reports?status=open").json()["reports"] == []

    deleted = client.delete(
        f"/api/admin/reports/{created['id']}",
        headers={"origin": ORIGIN, "x-csrf-token": csrf},
    )
    assert deleted.status_code == 204
    assert created["id"] not in surface.reports.rows
    assert any(row.action == "report.close" for row in surface.audit.rows)
    assert any(row.action == "report.delete" for row in surface.audit.rows)


def test_a_new_report_is_an_attention_item(surface, client):
    _report(surface, client)
    authenticate(surface, client, "carol")
    overview = client.get("/api/admin/overview").json()
    assert any(item["tab"] == "reports" for item in overview["attention"])
