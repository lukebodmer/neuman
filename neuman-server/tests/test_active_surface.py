"""The working set: what the account has open, in every window (D63).

`GET /api/active` is the rail's read. Its membership, its order and its unread
flag are all facts about the account rather than about one browser document, so
two windows — and two devices — draw the same list; only the word `open` is the
window's own.

The store's SQL is modelled by the fake here (the server's suite fakes the
connection; the real statement runs in the appliance VM test), so these assert
the *contract* the route rests on: `read_at` and activity both keep a row, the
order is the person's last input rather than agent progress, the idle clock runs
from when the turn ended, and a reply is unseen until the watermark passes it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from surface import build_surface

COOKIE = "neuman_session"


@pytest.fixture
def surface(monkeypatch, tmp_path):
    return build_surface(monkeypatch, tmp_path)


@pytest.fixture
def client(surface):
    with surface.client() as running:
        yield running


def sign_in(surface, client, name: str = "alice") -> str:
    token, csrf = surface.login(name)
    client.cookies.set(COOKIE, token)
    return csrf


def seed(surface, *, age: timedelta, account: str = "alice", read: timedelta | None = None):
    """A session created `age` ago, optionally looked at `read` ago."""

    row = surface.agent_sessions.seed(account_id=f"acct-{account}")
    row.created_at = datetime.now(UTC) - age
    row.last_activity = row.created_at
    if read is not None:
        row.read_at = datetime.now(UTC) - read
    return row


def listed(client) -> list[dict]:
    return client.get("/api/active").json()["sessions"]


def test_activity_inside_the_window_keeps_a_session_in_the_set(surface, client):
    """A conversation used half an hour ago is in the working set; a day-old one is not.

    The window is the account's (`active_minutes`, 30 by default), and it is the
    same number every window reads — which is the whole point of the list being
    the server's.
    """

    sign_in(surface, client)
    recent = seed(surface, age=timedelta(minutes=10))
    stale = seed(surface, age=timedelta(days=1))

    ids = [row["id"] for row in listed(client)]
    assert recent.id in ids
    assert stale.id not in ids


def test_workspace_chats_are_not_active_rows_in_chat(surface, client):
    """D176: the Chat working set only carries ordinary conversations."""

    sign_in(surface, client)
    ordinary = seed(surface, age=timedelta(minutes=5))
    task_chat = seed(surface, age=timedelta(minutes=4))
    task_chat.task_id = "a" * 32
    security = seed(surface, age=timedelta(minutes=3))
    security.workspace = "security"
    security.workspace_machine = "ernest"

    all_ids = [row["id"] for row in listed(client)]
    assert {ordinary.id, task_chat.id, security.id} <= set(all_ids)

    chat = client.get("/api/active", params={"scope": "chat"}).json()["sessions"]
    assert [row["id"] for row in chat] == [ordinary.id]
    workspace = client.get(
        "/api/active",
        params={"scope": "workspace", "workspace": "security", "machine": "ernest"},
    ).json()["sessions"]
    assert [row["id"] for row in workspace] == [security.id]


def test_opening_a_session_keeps_it_in_the_set_without_lifting_it(surface, client):
    """Opening an old session adds it to the working set in place.

    `read_at` is a membership floor (you just looked at it) and the unread
    watermark, but it is not input: only sending a prompt moves a row (D63,
    amended by D175). An old conversation opened a minute ago therefore stays
    below one whose prompt was sent more recently.
    """

    sign_in(surface, client)
    worked = seed(surface, age=timedelta(minutes=20))
    worked.user_message_at = datetime.now(UTC) - timedelta(minutes=20)
    old = seed(surface, age=timedelta(days=1), read=timedelta(minutes=1))
    old.user_message_at = datetime.now(UTC) - timedelta(hours=3)

    rows = listed(client)
    assert [row["id"] for row in rows] == [worked.id, old.id], rows
    row = next(row for row in rows if row["id"] == old.id)
    assert row["state"] == "idle", row
    assert row["last_input"] == old.user_message_at.isoformat()


def test_the_order_follows_the_person_not_agent_activity(surface, client):
    """Tool and turn activity must not trade two sessions' places.

    A background session gets newer `last_activity` on every model step and tool
    call; the order is the newer of the person's last message and opening, so it
    stays below a session the person touched more recently until they touch it.
    """

    sign_in(surface, client)
    touched = seed(surface, age=timedelta(hours=1))
    touched.user_message_at = datetime.now(UTC) - timedelta(minutes=5)
    busy = seed(surface, age=timedelta(hours=2))
    busy.user_message_at = datetime.now(UTC) - timedelta(minutes=30)
    # Agent activity in the older-input session is the newest clock in the set.
    busy.last_activity = datetime.now(UTC)

    ids = [row["id"] for row in listed(client)]
    assert ids.index(touched.id) < ids.index(busy.id), ids


def test_sending_a_message_lifts_a_session(surface, client):
    """User input is the order key: a new `user_message` moves the row up."""

    sign_in(surface, client)
    newer_open = seed(surface, age=timedelta(minutes=10))
    newer_open.user_message_at = datetime.now(UTC) - timedelta(minutes=10)
    older = seed(surface, age=timedelta(hours=1))
    older.user_message_at = datetime.now(UTC) - timedelta(hours=1)

    assert listed(client)[0]["id"] == newer_open.id
    older.user_message_at = datetime.now(UTC)
    assert listed(client)[0]["id"] == older.id


def test_the_idle_clock_runs_from_when_the_turn_ended(surface, client):
    """A long-turn session stays active for the window after it finishes.

    Its last user message can be hours old while the turn ran; membership is
    still keyed on the last thing done (`last_activity`), which advances when the
    turn ends. The order key remains the old input, which is why the two clocks
    are separate.
    """

    sign_in(surface, client)
    row = seed(surface, age=timedelta(hours=3))
    row.user_message_at = datetime.now(UTC) - timedelta(hours=2)
    row.last_activity = datetime.now(UTC) - timedelta(minutes=5)

    found = next((item for item in listed(client) if item["id"] == row.id), None)
    assert found is not None, "the window should run from the end of the turn, not the message"
    assert found["last_input"] == row.user_message_at.isoformat()
    assert found["last_activity"] == row.last_activity.isoformat()
    assert found["idle_until"] == (row.last_activity + timedelta(minutes=30)).isoformat()


def test_a_reply_is_unseen_until_somebody_looks(surface, client):
    """`finished` is derived from the watermark, and the read route clears it.

    Email's rule, and the reason the watermark is a column: a reply read on one
    device stops being unread everywhere on the next poll, because the flag was
    never in the browser to begin with.
    """

    csrf = sign_in(surface, client)
    row = seed(surface, age=timedelta(minutes=5))
    row.replied_at = datetime.now(UTC)

    state = next(item for item in listed(client) if item["id"] == row.id)["state"]
    assert state == "finished"

    read = client.post(f"/api/sessions/{row.id}/read", json={}, headers={"x-csrf-token": csrf})
    assert read.status_code == 200, read.text

    state = next(item for item in listed(client) if item["id"] == row.id)["state"]
    assert state == "idle"


def test_a_reply_older_than_the_last_look_is_not_unread(surface, client):
    """The watermark is a comparison, not a flag: a looked-at reply is read.

    Without this, a stored boolean could pass the previous test while the
    comparison was inverted or missing.
    """

    sign_in(surface, client)
    row = seed(surface, age=timedelta(minutes=5))
    row.replied_at = datetime.now(UTC) - timedelta(minutes=4)
    row.read_at = datetime.now(UTC) - timedelta(minutes=1)

    state = next(item for item in listed(client) if item["id"] == row.id)["state"]
    assert state == "idle"


def test_marking_read_is_scoped_to_the_owner(surface, client):
    """One account cannot clear another's badge, and gets no hint that it exists."""

    sign_in(surface, client)
    row = seed(surface, age=timedelta(minutes=5), account="alice")

    bob_token, bob_csrf = surface.login("bob")
    client.cookies.set(COOKIE, bob_token)
    refused = client.post(
        f"/api/sessions/{row.id}/read", json={}, headers={"x-csrf-token": bob_csrf}
    )
    assert refused.status_code == 404
    assert row.read_at is None


def test_a_turn_running_survives_a_window_of_zero(surface, client):
    """A window of 0 keeps nothing — except work that is happening now.

    "0 closes a session as soon as you look away" cannot mean a running turn
    disappears from the rail: the registry is the one member of the set that the
    account's preference has no say over.
    """

    from test_ws_surface import _Unfinished

    from neuman_server.composition.app import RunningTurn

    surface.accounts.rows["alice"].active_minutes = 0
    sign_in(surface, client)
    row = seed(surface, age=timedelta(days=1))
    surface.services.turns[row.branch_id] = RunningTurn(
        account="alice",
        account_id="acct-alice",
        session_id=row.id,
        machine="ernest",
        inbox=surface.services.inbox_for(row.branch_id),
        task=_Unfinished(),
    )

    rows = listed(client)
    assert [item["id"] for item in rows] == [row.id], rows
    assert rows[0]["state"] == "running", rows
    assert rows[0]["machine"] == "ernest", rows
