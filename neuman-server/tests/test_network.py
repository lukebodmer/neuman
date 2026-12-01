"""The Network section: what this appliance answers on, and what it cannot know.

The route is a read, so most of what needs proving is in the pure functions —
which address is loopback, which is every address, and what a listener with no
TLS beyond loopback means. The route test is there to prove the wiring: that the
guard covers it like every other `/admin` path, and that the answer is the
running process's settings rather than anything stored.

An unreadable interface list is tested by making the read fail, because the
failure that matters is the one that draws as a healthy empty list (N73).
"""

from __future__ import annotations

import socket

import pytest
from surface import build_surface
from test_http_surface import as_peer

from neuman_server.composition.adminapi import network


@pytest.fixture
def make(monkeypatch, tmp_path):
    def build():
        surface = build_surface(monkeypatch, tmp_path)
        surface.accounts.groups["neuman-admin"].add("alice")
        return surface

    return build


def _network(monkeypatch, surface, uid: int = 1001, name: str = "alice"):
    with surface.client() as client:
        as_peer(monkeypatch, client, uid, name)
        response = client.get("/admin/network")
        assert response.status_code == 200, response.text
        return response.json()


# -- what an address means ----------------------------------------------------------


@pytest.mark.parametrize(
    ("bind", "reach"),
    [
        ("127.0.0.1", "loopback"),
        # The whole of 127/8 is loopback, and an operator who binds .53 means the
        # same thing as one who binds .1.
        ("127.0.0.53", "loopback"),
        ("::1", "loopback"),
        ("[::1]", "loopback"),
        ("localhost", "loopback"),
        ("0.0.0.0", "every-address"),
        ("::", "every-address"),
        ("[::]", "every-address"),
        ("10.0.0.5", "one-address"),
        ("fd00::5", "one-address"),
        # A name other than localhost could resolve anywhere; claiming it is one
        # address is truer than guessing which.
        ("neuman.internal", "one-address"),
    ],
)
def test_reach(bind, reach):
    assert network._reach(bind) == reach


def test_a_url_brackets_an_ipv6_address_and_only_that():
    assert network._url("10.0.0.5", 8443, False) == "http://10.0.0.5:8443"
    assert network._url("::1", 8443, True) == "https://[::1]:8443"
    assert network._url("[::1]", 8443, True) == "https://[::1]:8443"


def test_candidates_are_the_address_itself_unless_it_is_every_address():
    interfaces = [{"name": "eth0", "addresses": ["10.0.0.5", "fd00::5"]}]
    assert network._candidate_urls("127.0.0.1", 8443, False, "loopback", interfaces) == [
        {"url": "http://127.0.0.1:8443", "interface": None}
    ]
    assert network._candidate_urls("10.0.0.5", 8443, True, "one-address", interfaces) == [
        {"url": "https://10.0.0.5:8443", "interface": None}
    ]
    assert network._candidate_urls("0.0.0.0", 8443, False, "every-address", interfaces) == [
        {"url": "http://10.0.0.5:8443", "interface": "eth0"},
        {"url": "http://[fd00::5]:8443", "interface": "eth0"},
    ]


# -- what is wrong now ---------------------------------------------------------------


def test_a_loopback_listener_without_tls_is_not_a_problem():
    """The demo image, and every same-machine install: http on loopback is the
    ordinary case, not a finding."""

    interfaces = [{"name": "eth0", "addresses": ["10.0.0.5"]}]
    assert network._problems(False, "loopback", interfaces) == []


def test_a_listener_beyond_loopback_without_tls_names_both_halves():
    interfaces = [{"name": "eth0", "addresses": ["10.0.0.5"]}]
    items = network._problems(False, "one-address", interfaces)
    assert len(items) == 1 and items[0]["level"] == "warn"
    text = items[0]["text"]
    # Both readers have to be told: the Neuman client refuses, anything else
    # does not — which is what makes the address a plaintext credential surface.
    assert "refuses to send a password" in text
    assert "in clear" in text


def test_tls_silences_it():
    interfaces = [{"name": "eth0", "addresses": ["10.0.0.5"]}]
    assert network._problems(True, "one-address", interfaces) == []


def test_an_unreadable_interface_list_says_the_read_failed_rather_than_nothing_is_there():
    items = network._problems(False, "every-address", None)
    assert any("could not read" in item["text"] for item in items), items
    # An empty list from a failed read must not be drawn as a host with no
    # addresses (N73).
    assert network._candidate_urls("0.0.0.0", 8443, False, "every-address", None) == []


def test_a_sandbox_that_refuses_the_interface_read_is_none_not_empty(monkeypatch):
    def refuse():
        raise OSError("AF_NETLINK")

    monkeypatch.setattr(socket, "if_nameindex", refuse)
    assert network._host_addresses() is None


# -- the route -----------------------------------------------------------------------


def test_the_section_reports_the_running_settings(monkeypatch, make):
    body = _network(monkeypatch, make())
    # The test surface's Settings: loopback, 8443, no TLS. Asserting against the
    # literal is deliberate — this route's job is to report *this process's*
    # address, and a test that read it back from the same object would agree
    # with any bug.
    assert body["surface"] == {
        "bind": "127.0.0.1",
        "port": 8443,
        "tls": False,
        "reach": "loopback",
    }
    assert body["urls"] == [{"url": "http://127.0.0.1:8443", "interface": None}]
    assert body["read_at"]
    assert body["hostname"]
    assert body["problems"] == []


def test_the_section_names_the_file_to_edit_and_the_restart(monkeypatch, make):
    """The cost of a read-only setting is a trip to a file; the page has to name it."""

    deployment = _network(monkeypatch, make())["deployment"]
    assert "services.neuman" in deployment["nixos"]
    assert "/etc/neuman/server.env" in deployment["package"]
    assert deployment["restart"] == "systemctl restart neuman-server"


def test_an_unreadable_interface_list_is_reported_as_null_and_says_so(monkeypatch, make):
    surface = make()
    monkeypatch.setattr(network, "_host_addresses", lambda: None)
    body = _network(monkeypatch, surface)
    assert body["interfaces"] is None
    # Loopback: the addresses do not matter, so a failed read is not a finding.
    assert body["problems"] == []

    monkeypatch.setattr(network, "_reach", lambda bind: "every-address")
    body = _network(monkeypatch, surface)
    assert any("could not read" in item["text"] for item in body["problems"])


def test_the_route_is_an_administrators_not_an_accounts(monkeypatch, make):
    with make().client() as client:
        as_peer(monkeypatch, client, 1002, "bob")
        assert client.get("/admin/network").status_code == 403


def test_the_route_refuses_a_request_with_no_peer_at_all(monkeypatch, make):
    with make().client() as client:
        assert client.get("/admin/network").status_code == 401
