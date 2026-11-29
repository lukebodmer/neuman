"""Trust a self-signed appliance certificate, once, with the person's consent.

macOS has two trust stores. The Keychain is what `curl` and Chrome use; the
bundled Python is OpenSSL, and `ssl.create_default_context()` reads OpenSSL's
default verify paths or `SSL_CERT_FILE`, not the Keychain. A deployment with a
self-signed appliance certificate therefore gets
`CERTIFICATE_VERIFY_FAILED` from the client even after the certificate looks
trusted in System Settings (N194).

This module does the two halves of the fix:

* fetch the certificate the appliance actually presents, without verifying it,
  and return enough of it for a person to decide — subject, names, validity and
  a SHA-256 fingerprint;
* write a PEM bundle of the public roots plus that certificate to
  `ca.pem` beside the client's session, and point `SSL_CERT_FILE` at it.

The trust is deliberately **not automatic**. Nothing is written until a caller
names the fingerprint it showed the person, and the certificate is fetched
again at that moment and compared: a certificate that changed between display
and consent is a refusal, not a new decision. This is the same shape as an SSH
host key, with a browser in front of it.

Only the leaf certificate is fetched. A self-signed appliance is both its own
leaf and root; a deployment behind a private CA should install that CA's
certificate into the bundle instead, which an administrator can do by writing
the same file.
"""

from __future__ import annotations

import hashlib
import os
import socket
import ssl
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

__all__ = [
    "CA_FILE",
    "Certificate",
    "TrustError",
    "bundle_with_roots",
    "fetch_certificate",
    "write_ca_bundle",
]

# Beside `session.json`. A file rather than the Keychain because the consumer is
# OpenSSL, not `securityd`; see the module docstring and N194.
CA_FILE = "ca.pem"


class TrustError(Exception):
    """The certificate could not be read, or the trust bundle could not be written."""


@dataclass(slots=True)
class Certificate:
    """What a person needs to decide whether this is the appliance they meant."""

    pem: str
    sha256: str
    subject: str
    issuer: str
    names: tuple[str, ...] = ()
    not_before: str = ""
    not_after: str = ""
    # The display form: upper-case, colon-separated, as `security` prints it.
    fingerprint: str = ""

    @property
    def short(self) -> dict[str, object]:
        """The fields the login card draws. The PEM and key material stay here."""

        return {
            "subject": self.subject,
            "issuer": self.issuer,
            "names": list(self.names),
            "not_before": self.not_before,
            "not_after": self.not_after,
            "sha256": self.sha256,
            "fingerprint": self.fingerprint,
        }


def _display_fingerprint(digest: bytes) -> str:
    return ":".join(f"{byte:02X}" for byte in digest)


def _name(parts: object) -> str:
    """A certificate name, flattened the way `openssl x509 -subject` prints it."""

    if not isinstance(parts, (tuple, list)):
        return ""
    pairs: list[str] = []
    for rdn in parts:
        if not isinstance(rdn, (tuple, list)):
            continue
        for item in rdn:
            if isinstance(item, (tuple, list)) and len(item) == 2:
                key, value = item
                pairs.append(f"{key}={value}")
    return ", ".join(pairs)


def _decode(pem: str) -> dict[str, object]:
    """The human fields of a PEM certificate, using the stdlib's own decoder.

    `ssl._ssl._test_decode_cert` is the function CPython's own tests use to read
    a certificate. It takes a path, hence the temporary file. A build without
    it still returns the fingerprint, which is the decision that matters; the
    rest is context.
    """

    decode = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if decode is None:
        return {}
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=True) as handle:
        handle.write(pem)
        handle.flush()
        try:
            data = decode(handle.name)
        except (OSError, ValueError, ssl.SSLError):
            return {}
    return data if isinstance(data, dict) else {}


def _names(data: dict[str, object]) -> tuple[str, ...]:
    value = data.get("subjectAltName")
    if not isinstance(value, (tuple, list)):
        return ()
    return tuple(f"{kind}:{name}" for kind, name in value if isinstance(kind, str))


def fetch_certificate(server: str, *, timeout: float = 10.0) -> Certificate:
    """Fetch the certificate `server` presents, without verifying it.

    The connection is intentionally unverified: the purpose is to show the
    person what is there and let them decide. It is never used to send a
    credential; only `POST /api/trust` writes a bundle, and only after a
    fingerprint match.
    """

    parts = urlsplit(server)
    if parts.scheme != "https":
        raise TrustError("a certificate is only fetched from an https address")
    host = parts.hostname
    if not host:
        raise TrustError("the appliance address has no host")
    port = parts.port or 443

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE

    try:
        with socket.create_connection((host, port), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=host) as tls:
                der = tls.getpeercert(binary_form=True)
    except (OSError, ssl.SSLError) as error:
        raise TrustError(f"cannot read the certificate from {server}: {error}") from error

    if not der:
        raise TrustError(f"{server} did not present a certificate")

    pem = ssl.DER_cert_to_PEM_cert(der)
    digest = hashlib.sha256(der).digest()
    data = _decode(pem)
    return Certificate(
        pem=pem,
        sha256=digest.hex(),
        subject=_name(data.get("subject")),
        issuer=_name(data.get("issuer")),
        names=_names(data),
        not_before=str(data.get("notBefore") or ""),
        not_after=str(data.get("notAfter") or ""),
        fingerprint=_display_fingerprint(digest),
    )


def _default_roots() -> Path | None:
    """A PEM file of public roots, from this Python's own store.

    `SSL_CERT_FILE` wins because it is what OpenSSL itself will read. The rest
    are the places a macOS or Linux Python keeps a bundle, ending with the
    certifi copy pip vendors, which the bundled interpreter always carries.
    """

    override = os.environ.get("SSL_CERT_FILE")
    if override and Path(override).is_file():
        return Path(override)

    paths = ssl.get_default_verify_paths()
    candidates = [
        paths.cafile,
        "/etc/ssl/cert.pem",
        "/etc/ssl/certs/ca-certificates.crt",
        "/etc/pki/tls/certs/ca-bundle.crt",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)

    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    bundled = (
        Path(sys.base_prefix)
        / "lib"
        / version
        / "site-packages"
        / "pip"
        / "_vendor"
        / "certifi"
        / "cacert.pem"
    )
    return bundled if bundled.is_file() else None


def bundle_with_roots(pem: str) -> str:
    """The public roots followed by `pem`, because `SSL_CERT_FILE` replaces them.

    Replacing the store rather than adding to it is the part that is easy to get
    wrong: a bundle containing only the appliance certificate lets the client
    reach the appliance and silently breaks `web_fetch` against the internet.
    """

    roots = _default_roots()
    if roots is None:
        raise TrustError(
            "no public certificate store was found; set SSL_CERT_FILE to a PEM "
            "bundle of the public roots and try again"
        )
    try:
        public = roots.read_text(encoding="utf-8", errors="replace")
    except OSError as error:
        raise TrustError(f"cannot read the public roots at {roots}: {error}") from error
    return f"{public.rstrip()}\n\n{pem.strip()}\n"


def write_ca_bundle(state_dir: Path, certificate: Certificate) -> Path:
    """Write `ca.pem` atomically and make this process's Python use it now.

    Setting the environment is what makes a login retry in the same process
    work: `ssl.create_default_context()` reads `SSL_CERT_FILE` when it builds a
    context, and every tool process the daemon starts inherits the environment.
    The file is written first, so a failure cannot leave the environment
    pointing at a half-written store.
    """

    path = state_dir / CA_FILE
    text = bundle_with_roots(certificate.pem)
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        # Write beside the target and replace it: a crash must not leave a
        # half-written store where the next login reads it.
        handle, temporary = tempfile.mkstemp(prefix=".ca-", dir=path.parent)
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
            os.fchmod(stream.fileno(), 0o600)
        os.replace(temporary, path)
        temporary = None
    except OSError as error:
        raise TrustError(f"cannot write {path}: {error}") from error
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                pass

    os.environ["SSL_CERT_FILE"] = str(path)
    return path
