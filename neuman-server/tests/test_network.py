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

import dataclasses

import pytest
from surface import build_surface
from test_http_surface import as_peer

from neuman_server.composition.adminapi import network

# A self-signed test certificate, valid until 2036, with one DNS name and one
# IP address. Public test data: the key was discarded when it was generated.
TEST_CERT = """-----BEGIN CERTIFICATE-----
MIIDLjCCAhagAwIBAgIUNdNfU9swcF94WUOoVgFu6UrlxocwDQYJKoZIhvcNAQEL
BQAwFzEVMBMGA1UEAwwMdGVzdC5leGFtcGxlMB4XDTI2MTIwMTIxNTQ0NVoXDTM2
MTEyODIxNTQ0NVowFzEVMBMGA1UEAwwMdGVzdC5leGFtcGxlMIIBIjANBgkqhkiG
9w0BAQEFAAOCAQ8AMIIBCgKCAQEAm0m8WrUiS2ref/vWmROHWvnkDU90QAM02itE
ZrsD4S6Or5JAKPQdr/7gIz2rivMOkBWJoHERgQScKsOeQbfEMDy+rRZu7P5SAaVz
wYPInLU3RL9kXnuBRs9SOSDVPlIJss6MyUcsnT5VrPu5p7giU0ZopPB6YIDXi6+U
jtVMKRq1oQ+Kc9IdGcxpvLwk4VxttqeArbsOWbAY/gNWwjT3V+y/REKqxbROfOn2
5lj1Bo+DOFk1iVb9iO3oKcOiMs0fIPo1p8V3oMCSkdq6OFyThcjTTG/8g52jTKAy
pE/ggv7XZ+TqPiW/Wmz7apIEUfPMysP8sFw7m1No+XQAfbqqcwIDAQABo3IwcDAd
BgNVHQ4EFgQUSO07UD/ZTdb3bn9WOhUzQamZrrswHwYDVR0jBBgwFoAUSO07UD/Z
Tdb3bn9WOhUzQamZrrswDwYDVR0TAQH/BAUwAwEB/zAdBgNVHREEFjAUggx0ZXN0
LmV4YW1wbGWHBAoAAAUwDQYJKoZIhvcNAQELBQADggEBAFTm5ncivX14ZhhvhOEF
Cq8AHYE3zvwLzYnz4jEKzbmMZTQh3KqvOefe/37KCzhJZ9fi/Pwl/Kkn+Zw3MA7+
5IXVJDK148TXrvwqqIq5iGdNAFrIw7Z8P2q1a5etthwaYmxBhIK/4drwwKjV6aBa
tSvdJj8XoLqYpoG7kyMXvRd7TCNmRvx4G0cMDXhcS3U9AXMIOcZjFLJ4EP//tPky
toJzG1oOh1avOMwAPeu+WvEQwe8qD7o5hDWEc4V9fjKKkxLIDw0XYacj28tSOFry
/nsCGp8njZgBJHcWXdGu+DyJ8ZEUH+BrdONyUgHhwlv++IdrwyHXGOvBuierKGrp
FOI=
-----END CERTIFICATE-----
"""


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


@pytest.mark.parametrize(
    ("bind", "family"),
    [
        ("127.0.0.1", "ipv4"),
        ("::1", "ipv6"),
        ("0.0.0.0", "ipv4"),
        ("::", "ipv6"),
        ("10.0.0.5", "ipv4"),
        ("fd00::5", "ipv6"),
        # A name has no family until it resolves, and this process does not
        # resolve it.
        ("localhost", None),
        ("neuman.internal", None),
    ],
)
def test_family(bind, family):
    assert network._family(bind) == family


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
    # `0.0.0.0` is IPv4 only: the IPv6 address is not a candidate, because the
    # socket would not answer on it.
    assert network._candidate_urls("0.0.0.0", 8443, False, "every-address", interfaces) == [
        {"url": "http://10.0.0.5:8443", "interface": "eth0"}
    ]
    assert network._candidate_urls("::", 8443, False, "every-address", interfaces) == [
        {"url": "http://[fd00::5]:8443", "interface": "eth0"}
    ]


def test_a_certificate_names_the_addresses_it_covers_and_adds_its_names():
    interfaces = [{"name": "eth0", "addresses": ["10.0.0.5", "192.168.1.20"]}]
    names = ["DNS:nemo.lan", "IP:10.0.0.5"]
    assert network._candidate_urls(
        "0.0.0.0", 8443, True, "every-address", interfaces, names
    ) == [
        {"url": "https://10.0.0.5:8443", "interface": "eth0", "certificate": True},
        {
            "url": "https://192.168.1.20:8443",
            "interface": "eth0",
            "certificate": False,
        },
        {
            "url": "https://nemo.lan:8443",
            "interface": None,
            "name": True,
            "certificate": True,
        },
    ]


def test_a_declared_public_name_is_the_first_candidate_and_appears_once():
    """The answer to "what do I put in the client" comes first (D130).

    The certificate also carries the name, so the old code would have appended
    a second row for it. One row, marked preferred, is the whole point.
    """

    interfaces = [{"name": "eth0", "addresses": ["10.0.0.5"]}]
    names = ["DNS:nemo.lan", "IP:10.0.0.5"]
    rows = network._candidate_urls(
        "0.0.0.0", 8443, True, "every-address", interfaces, names, "nemo.lan"
    )
    assert rows[0] == {
        "url": "https://nemo.lan:8443",
        "interface": None,
        "certificate": True,
        "preferred": True,
    }
    assert [row["url"] for row in rows].count("https://nemo.lan:8443") == 1
    assert sum(1 for row in rows if row.get("preferred")) == 1


def test_a_public_name_that_is_an_interface_address_keeps_its_interface():
    interfaces = [{"name": "eth0", "addresses": ["10.0.0.5"]}]
    assert network._candidate_urls(
        "0.0.0.0", 8443, False, "every-address", interfaces, None, "10.0.0.5"
    ) == [{"url": "http://10.0.0.5:8443", "interface": "eth0", "preferred": True}]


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
    def refuse(path):
        raise OSError("no sysfs")

    monkeypatch.setattr(network.os, "listdir", refuse)
    assert network._host_addresses() is None


def test_an_ipv4_every_address_listener_names_the_ipv6_it_cannot_reach():
    interfaces = [{"name": "eth0", "addresses": ["10.0.0.5", "fd00::5"]}]
    items = network._problems(True, "every-address", interfaces, family="ipv4")
    assert any("IPv6" in item["text"] for item in items), items
    # A host with no IPv6 address has nothing to warn about, and `::` is the
    # other family: its IPv4 caveat belongs in the reach sentence, not here.
    assert (
        network._problems(
            True, "every-address", [{"name": "eth0", "addresses": ["10.0.0.5"]}], family="ipv4"
        )
        == []
    )
    assert network._problems(True, "every-address", interfaces, family="ipv6") == []


def test_a_certificate_near_expiry_is_a_warning():
    cert = {"days_left": 12, "not_after": "Dec 13 00:00:00 2026 GMT"}
    items = network._problems(True, "loopback", [], certificate=cert)
    assert len(items) == 1 and items[0]["level"] == "warn"
    assert "12 days" in items[0]["text"]
    assert "Dec 13" in items[0]["text"]
    assert network._problems(True, "loopback", [], certificate={"days_left": 90}) == []


def test_an_expired_certificate_is_an_error():
    items = network._problems(
        True, "loopback", [], certificate={"days_left": -3, "not_after": "x"}
    )
    assert len(items) == 1 and items[0]["level"] == "error"
    assert "expired 3 days ago" in items[0]["text"]


def test_an_unreadable_certificate_is_reported_as_such():
    items = network._problems(True, "loopback", [], certificate={"error": "unreadable"})
    assert len(items) == 1 and "could not read" in items[0]["text"]


def test_a_published_name_the_certificate_does_not_carry_is_an_error():
    """The one mismatch the page can prove: the port is open and the client refuses."""

    items = network._problems(
        True,
        "one-address",
        [],
        certificate={"names": ["DNS:other.example"], "days_left": 90},
        public_name="nemo.lan",
    )
    assert any(item["level"] == "error" for item in items), items
    assert any("nemo.lan" in item["text"] for item in items)


def test_a_published_name_the_certificate_carries_is_not_a_finding():
    items = network._problems(
        True,
        "one-address",
        [],
        certificate={"names": ["DNS:nemo.lan"], "days_left": 90},
        public_name="nemo.lan",
    )
    assert items == []


def test_a_published_name_without_tls_does_not_invent_a_certificate_finding():
    items = network._problems(False, "loopback", [], public_name="nemo.lan")
    assert items == []


# -- what the host says about the path -------------------------------------------------


def test_the_certificate_is_read_with_its_names_and_expiry(tmp_path):
    path = tmp_path / "test.pem"
    path.write_text(TEST_CERT, encoding="ascii")
    cert = network._certificate(path)
    assert cert["subject"] == "commonName=test.example"
    assert cert["issuer"] == "commonName=test.example"
    assert cert["self_signed"] is True
    assert "DNS:test.example" in cert["names"]
    assert "IP:10.0.0.5" in cert["names"]
    assert cert["days_left"] > 0
    assert len(cert["fingerprint"].split(":")) == 32


def test_an_unreadable_certificate_says_so(tmp_path):
    assert network._certificate(None) is None
    assert network._certificate(tmp_path / "missing.pem") == {"error": "unreadable"}
    bad = tmp_path / "bad.pem"
    bad.write_text("not a certificate", encoding="ascii")
    assert network._certificate(bad) == {"error": "unreadable"}


def test_the_default_route_is_the_lowest_metric_gateway():
    text = (
        "Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\tMTU\tWindow\tIRTT\n"
        "eth0\t00000000\t0101A8C0\t0003\t0\t0\t600\t00000000\t0\t0\t0\n"
        "eth1\t00000000\t0102A8C0\t0003\t0\t0\t100\t00000000\t0\t0\t0\n"
        "eth0\t0001A8C0\t00000000\t0001\t0\t0\t0\t00FFFFFF\t0\t0\t0\n"
    )
    assert network._parse_default_route(text) == "192.168.2.1 via eth1"
    assert network._parse_default_route("Iface\n") is None


def test_the_ipv6_default_route_names_a_link_local_gateway():
    text = (
        "00000000000000000000000000000000 00 00000000000000000000000000000000 00 "
        "fe800000000000009683c4fffeee730b 00000258 00000019 00000000 00000003 wlp4s0\n"
    )
    assert network._parse_default_route_v6(text) == ("fe80::9683:c4ff:feee:730b via wlp4s0")
    assert network._parse_default_route_v6("") is None


def test_the_resolver_is_the_nameservers_in_order():
    text = (
        "# Generated by resolvconf\n"
        "search lan\n"
        "nameserver 192.168.1.1\n"
        "nameserver fd3f:1486:350c::1\n"
        "nameserver 192.168.1.1\n"
    )
    assert network._parse_resolvers(text) == ["192.168.1.1", "fd3f:1486:350c::1"]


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
        "family": "ipv4",
    }
    assert body["urls"] == [{"url": "http://127.0.0.1:8443", "interface": None}]
    assert body["read_at"]
    assert body["hostname"]
    assert body["release"]
    assert body["public_name"] is None
    assert body["minimum_client"] == {"release": "0.1.1", "rpc": 2}
    assert body["certificate"] is None
    assert "host" in body
    assert body["problems"] == []


def test_the_section_reports_a_declared_public_name(monkeypatch, make):
    surface = make()
    surface.services.settings = dataclasses.replace(
        surface.services.settings, public_name="nemo.lan"
    )
    body = _network(monkeypatch, surface)
    assert body["public_name"] == "nemo.lan"
    # The test surface has no TLS, so there is no certificate to check the name
    # against — the name is still the first candidate, which is the whole point.
    assert body["urls"][0] == {
        "url": "http://nemo.lan:8443",
        "interface": None,
        "preferred": True,
    }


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


def test_the_machines_route_reports_what_the_page_draws(monkeypatch, make):
    """The row carries the facts the Machine page now shows, not only the notes."""

    surface = make()
    surface.services.execution.connected_names = ["alice"]
    with surface.client() as client:
        as_peer(monkeypatch, client, 1001, "alice")
        response = client.get("/admin/machines")
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["read_at"] and body["hostname"]
    assert body["minimum_client"] == {"release": "0.1.1", "rpc": 2}
    row = body["machines"][0]
    assert row["label"] == "ernest"
    assert row["account_name"] == "alice"
    assert row["home"] == "/home/alice"
    assert row["tools"] == []
    assert row["connected"] is True
    # The live hello wins over the stored row: the fake says 0.1.0 / rpc 1.
    assert row["release"] == "0.1.0"
    assert row["rpc"] == 1
    assert row["connected_s"] is None
