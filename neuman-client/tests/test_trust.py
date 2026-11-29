"""The certificate a person is asked to trust, and the store it produces.

The TLS fetch itself needs a server and a real certificate; the unit here is the
decision around it: what is shown, what is written, and the rule that an http
address or an unreachable one never becomes a trust bundle.
"""

from __future__ import annotations

import os

import pytest

from neuman_client import trust
from neuman_client.trust import Certificate, TrustError


def _certificate() -> Certificate:
    return Certificate(
        pem="-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n",
        sha256="ab" * 32,
        subject="CN=nemo.lan",
        issuer="CN=nemo.lan",
        names=("DNS:nemo.lan", "IP Address:192.168.1.244"),
        not_before="Nov 25 03:19:48 2026 GMT",
        not_after="Nov 22 03:19:48 2036 GMT",
        fingerprint="AB:AB",
    )


def test_the_display_fingerprint_is_the_security_tool_shape():
    assert trust._display_fingerprint(bytes.fromhex("00ff10")) == "00:FF:10"


def test_a_subject_is_flattened_like_openssl_prints_it():
    parts = ((("commonName", "nemo.lan"),), (("organizationName", "Home"),))
    assert trust._name(parts) == "commonName=nemo.lan, organizationName=Home"


def test_the_bundle_keeps_the_public_roots_before_the_appliance(monkeypatch, tmp_path):
    roots = tmp_path / "roots.pem"
    roots.write_text("PUBLIC ROOTS\n", encoding="utf-8")
    monkeypatch.setattr(trust, "_default_roots", lambda: roots)

    text = trust.bundle_with_roots(_certificate().pem)

    assert text.startswith("PUBLIC ROOTS\n")
    assert text.endswith("-----END CERTIFICATE-----\n")


def test_writing_the_bundle_makes_this_process_use_it(monkeypatch, tmp_path):
    roots = tmp_path / "roots.pem"
    roots.write_text("PUBLIC ROOTS\n", encoding="utf-8")
    monkeypatch.setattr(trust, "_default_roots", lambda: roots)

    previous = os.environ.get("SSL_CERT_FILE")
    try:
        state = tmp_path / "client"
        state.mkdir()
        (state / "ca.pem").write_text("OLD\n", encoding="utf-8")
        (state / "ca.pem").chmod(0o644)
        path = trust.write_ca_bundle(state, _certificate())
        assert path == state / "ca.pem"
        assert path.stat().st_mode & 0o777 == 0o600
        assert "PUBLIC ROOTS" in path.read_text(encoding="utf-8")
        assert os.environ["SSL_CERT_FILE"] == str(path)
    finally:
        if previous is None:
            os.environ.pop("SSL_CERT_FILE", None)
        else:
            os.environ["SSL_CERT_FILE"] = previous


def test_a_missing_public_store_is_a_refusal_not_a_private_bundle(monkeypatch, tmp_path):
    monkeypatch.setattr(trust, "_default_roots", lambda: None)

    with pytest.raises(TrustError, match="public certificate store"):
        trust.bundle_with_roots(_certificate().pem)


def test_only_https_is_asked_for_a_certificate():
    with pytest.raises(TrustError, match="https"):
        trust.fetch_certificate("http://nemo.lan:8443")


def test_an_unreachable_host_is_a_named_refusal():
    with pytest.raises(TrustError, match="cannot read the certificate"):
        trust.fetch_certificate("https://127.0.0.1:1", timeout=0.2)
