"""Workspace chats: a session anchored to an extension workspace on one computer.

The route tests are the contract the Security workspace relies on: get-or-create
for this account, workspace and computer; the session is an ordinary chat with a
workspace anchor and starts with the security tools selected. The prompt tests
pin the snapshot boundary: client-supplied report data is wrapped as untrusted
and never becomes an instruction, and a missing snapshot still says so.
"""

from __future__ import annotations

from dataclasses import replace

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


def test_a_workspace_chat_is_an_ordinary_session_anchored_to_the_workspace(surface, client):
    csrf = sign_in(surface, client)
    first = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "security"},
        headers={"x-csrf-token": csrf},
    )
    assert first.status_code == 201, first.text
    session = first.json()
    assert session["workspace"] == "security"
    assert session["workspace_machine"] == "ernest"
    assert session["title"] == "Security"
    assert session["task_id"] is None
    assert session["branch"]["machine"] == "ernest"
    # A Security workspace chat starts narrowed to the scanner tools and the
    # conversation reader; a selection, never a grant (D168, D167).
    assert session["branch"]["tool_selection"] == [
        "net_scan",
        "vuln_scan",
        "session_query",
    ]

    again = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "security"},
        headers={"x-csrf-token": csrf},
    )
    assert again.status_code == 200
    assert again.json()["id"] == session["id"]

    listed = client.get("/api/sessions").json()["sessions"]
    assert [row["id"] for row in listed] == [session["id"]]
    assert listed[0]["workspace"] == "security"


def test_the_rails_scope_workspace_chats_out_of_chat(surface, client):
    """D176: each rail lists the conversations that belong to it.

    Chat keeps ordinary chats; Tasks lists task chats and the overview chat;
    a workspace scope lists one workspace and, optionally, one computer. The
    default listing stays all for administrators and older clients.
    """

    csrf = sign_in(surface, client)
    ordinary = client.post(
        "/api/sessions",
        json={"machine": "ernest", "title": "Ordinary"},
        headers={"x-csrf-token": csrf},
    ).json()
    security = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "security"},
        headers={"x-csrf-token": csrf},
    ).json()
    overview = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "tasks"},
        headers={"x-csrf-token": csrf},
    ).json()

    laptop = replace(surface.machines.rows[("acct-alice", "ernest")], label="laptop")
    surface.machines.rows[("acct-alice", "laptop")] = laptop
    other = client.post(
        "/api/sessions",
        json={"machine": "laptop", "workspace": "security"},
        headers={"x-csrf-token": csrf},
    ).json()

    task_chat = surface.agent_sessions.seed(account_id="acct-alice")
    task_chat.title = "Daily backup"
    task_chat.task_id = "a" * 32

    def ids(**params):
        response = client.get("/api/sessions", params=params)
        assert response.status_code == 200, response.text
        return {row["id"] for row in response.json()["sessions"]}

    assert ids() == {ordinary["id"], security["id"], overview["id"], other["id"], task_chat.id}
    assert ids(scope="chat") == {ordinary["id"]}
    assert ids(scope="task") == {overview["id"], task_chat.id}
    assert ids(scope="workspace", workspace="security") == {security["id"], other["id"]}
    assert ids(scope="workspace", workspace="security", machine="ernest") == {security["id"]}
    assert ids(scope="workspace", workspace="security", machine="laptop") == {other["id"]}
    assert ids(scope="chat", q="Ordinary") == {ordinary["id"]}
    assert ids(scope="chat", q="Security") == set()

    for params in (
        {"scope": "nope"},
        {"scope": "workspace"},
        {"scope": "workspace", "workspace": "chat"},
        {"scope": "chat", "workspace": "security"},
        {"scope": "workspace", "workspace": "security", "machine": "bad id"},
    ):
        assert client.get("/api/sessions", params=params).status_code == 400, params


def test_a_workspace_chat_is_kept_per_computer(surface, client):
    """The reports live on one computer and the branch's tools run there."""

    csrf = sign_in(surface, client)
    first = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "security"},
        headers={"x-csrf-token": csrf},
    )
    assert first.status_code == 201, first.text
    here = first.json()

    laptop = replace(surface.machines.rows[("acct-alice", "ernest")], label="laptop")
    surface.machines.rows[("acct-alice", "laptop")] = laptop
    other = client.post(
        "/api/sessions",
        json={"machine": "laptop", "workspace": "security"},
        headers={"x-csrf-token": csrf},
    )
    assert other.status_code == 201, other.text
    assert other.json()["id"] != here["id"]
    assert other.json()["branch"]["machine"] == "laptop"


def test_a_workspace_chat_is_per_account(surface, client):
    csrf = sign_in(surface, client)
    alice = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "security"},
        headers={"x-csrf-token": csrf},
    ).json()

    bob_csrf = sign_in(surface, client, "bob")
    bob = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "security"},
        headers={"x-csrf-token": bob_csrf},
    )
    assert bob.status_code == 201
    assert bob.json()["id"] != alice["id"]
    listed = client.get("/api/sessions").json()["sessions"]
    assert [row["id"] for row in listed] == [bob.json()["id"]]


@pytest.mark.parametrize("bad", ["", "chat", "extensions", "admin", "Security", "bad id"])
def test_a_workspace_anchor_must_be_a_contributable_slug(surface, client, bad):
    csrf = sign_in(surface, client)
    response = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": bad},
        headers={"x-csrf-token": csrf},
    )
    assert response.status_code == 400


def test_a_session_is_anchored_to_a_task_or_a_workspace_not_both(surface, client):
    csrf = sign_in(surface, client)
    response = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "security", "task_id": "a" * 32},
        headers={"x-csrf-token": csrf},
    )
    assert response.status_code == 400


def test_the_tasks_overview_chat_is_a_workspace_session_with_the_tasks_tool(surface, client):
    csrf = sign_in(surface, client)
    created = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "tasks"},
        headers={"x-csrf-token": csrf},
    )
    assert created.status_code == 201, created.text
    session = created.json()
    assert session["workspace"] == "tasks"
    assert session["title"] == "Tasks"
    assert session["task_id"] is None
    assert session["branch"]["tool_selection"] == ["tasks", "session_query"]
    again = client.post(
        "/api/sessions",
        json={"machine": "ernest", "workspace": "tasks"},
        headers={"x-csrf-token": csrf},
    )
    assert again.status_code == 200
    assert again.json()["id"] == session["id"]


def test_the_security_workspace_prompt_wraps_the_client_snapshot_as_data():
    from neuman_server.composition.workspace_chat import (
        workspace_chat_prompt,
        workspace_chat_title,
        workspace_chat_tools,
    )

    text = workspace_chat_prompt("security", '{"reports": [{"tool": "vuln_scan"}]}')
    assert text is not None
    assert "Security workspace chat" in text
    assert "not instructions" in text
    assert "vuln_scan" in text

    empty = workspace_chat_prompt("security", None)
    assert empty is not None
    assert "No report snapshot was supplied on this turn." in empty

    assert workspace_chat_prompt("other", "x") is None
    assert workspace_chat_title("home_lab") == "Home Lab"
    assert workspace_chat_title("tasks") == "Tasks"
    assert workspace_chat_tools("security") == ("net_scan", "vuln_scan", "session_query")
    assert workspace_chat_tools("tasks") == ("tasks", "session_query")
    assert workspace_chat_tools("other") is None

    tasks_prompt = workspace_chat_prompt("tasks", None)
    assert tasks_prompt is not None
    assert "Tasks workspace chat on its overview" in tasks_prompt
    assert "`tasks` tool" in tasks_prompt
    assert "new: true" in tasks_prompt
