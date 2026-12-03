"""What this appliance listens on: a report, not a setting.

The session surface's address, port and TLS are deployment settings. The NixOS
module writes them into the unit's environment, or `/etc/neuman/server.env` does
on the package, and the server reads them once at startup
(`foundation/config.py`). Nothing here writes any of it, and the reason is D68
and D104 rather than caution: the module owns what a restart changes, the
database owns what an operator changes while it runs, and a listen address is
the first kind. A page that wrote one would be a second copy of a value that
only takes effect after a restart it cannot perform — and the admin socket, the
one surface that could undo the mistake, goes down with the process that
restart kills.

What no route could answer before this one is the question a new deployment
starts with: is this appliance on the network at all, and at what address would
a client reach it. `bind` alone does not answer it, because `0.0.0.0:8443` is
not a URL. So this reads the host's own addresses beside it and says which of
them are reachable from elsewhere — and, separately, what it *cannot* know.

**What it deliberately does not do.** No reachability test: an outbound request
from the appliance to its own public name would leave the machine, measure the
wrong hop whenever a proxy is in front, and add an egress path
`docs/networking.md` does not have (outbound from a tool runs on the client,
D55). No firewall check: the firewall is the host's and `services.neuman` does
not own it, so a port that is bound and blocked is indistinguishable from one
that is not bound, from in here.

**What it reads beside the settings.** The host's interfaces and their state,
the default routes, the resolver the host would use, the certificate this
process loaded, and whether systemd says the clock is synchronized. All of them
are read at request time and none is stored: a page that cached them would be
the stale copy this route exists to avoid. The certificate is the public one the
process serves, read from its file rather than fetched back over TLS — the one
unverified connection in this system is the login card's display (D115), and a
second one here would need that decision amended, not merely a call.

**The cost.** An operator who opened this page meaning to change the address has
to leave it, edit a file and restart the unit. The page's job is to make that a
two-minute edit with the right file named, not to pretend it is a setting.
"""

from __future__ import annotations

import hashlib
import ipaddress
import os
import socket
import ssl
import struct
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ... import __version__
from ...adapters.clients import MIN_CLIENT_RELEASE, MIN_CLIENT_RPC_VERSION
from .deps import services_of

if TYPE_CHECKING:  # pragma: no cover
    from starlette.requests import Request
    from starlette.responses import Response

__all__ = ["admin_network_routes", "network_report"]


def admin_network_routes() -> list[Any]:
    from starlette.routing import Route

    return [Route("/admin/network", _network, methods=["GET"])]


# `SIOCGIFADDR` from <linux/sockios.h>. Spelled out because Python exposes no
# constant for it, and the alternative — shelling out to `ip` — is a binary the
# unit's sandbox does not put on PATH.
_SIOCGIFADDR = 0x8915

# `RTF_GATEWAY` from <linux/route.h>: the route goes through the gateway field
# rather than being an interface route.
_RTF_GATEWAY = 0x2


def _reach(bind: str) -> str:
    """Which of three things a listen address means.

    Three rather than the address itself, because the useful sentence is "this
    machine only" or "every address on it", and neither is in the string.
    """

    try:
        address = ipaddress.ip_address(bind.strip("[]"))
    except ValueError:
        # A name. `localhost` is the only one that is certainly loopback; any
        # other could resolve anywhere, and saying it is one address is truer
        # than guessing which.
        return "loopback" if bind == "localhost" else "one-address"
    if address.is_unspecified:
        return "every-address"
    if address.is_loopback:
        return "loopback"
    return "one-address"


def _family(bind: str) -> str | None:
    """`ipv4`, `ipv6`, or None when the bind is a name.

    `0.0.0.0` is every IPv4 address and `::` is every IPv6 one; they are not
    the same reach, and a candidate list that mixed them offered URLs the
    socket does not answer on (N203).
    """

    try:
        address = ipaddress.ip_address(bind.strip("[]"))
    except ValueError:
        return None
    return "ipv6" if address.version == 6 else "ipv4"


def _url(host: str, port: int, tls: bool) -> str:
    host = host.strip("[]")
    if ":" in host:
        host = f"[{host}]"
    return f"{'https' if tls else 'http'}://{host}:{port}"


def _ipv6_by_interface() -> dict[str, list[str]]:
    """IPv6 addresses from `/proc/net/if_inet6`, which is a file and not a socket.

    Linux has no `SIOCGIFADDR` for IPv6, and the unit's `RestrictAddressFamilies`
    does not include `AF_NETLINK`, so the obvious route (netlink, or `getifaddrs`
    built on it) is not one this process may count on.
    """

    try:
        lines = Path("/proc/net/if_inet6").read_text(encoding="ascii").splitlines()
    except OSError:
        return {}

    found: dict[str, list[str]] = {}
    for line in lines:
        fields = line.split()
        if len(fields) != 6:
            continue
        packed, _index, _prefix, scope, _flags, name = fields
        try:
            address = socket.inet_ntop(socket.AF_INET6, bytes.fromhex(packed))
        except (OSError, ValueError):
            continue
        # Scope `20` is link-local, and a link-local address is not a URL without
        # a zone id (`%eth0`) that a browser, curl and the client each read
        # differently. Left out rather than shown and copied wrong.
        if scope == "20" or ipaddress.ip_address(address).is_loopback:
            continue
        found.setdefault(name, []).append(address)
    return found


def _interface_names() -> list[str] | None:
    """This host's non-loopback interface names, from sysfs, or None.

    `socket.if_nameindex()` is the obvious call and is not usable here: glibc
    builds it on an `AF_NETLINK` socket, and the server unit's
    `RestrictAddressFamilies` excludes that family, so on every appliance it
    raised `EAFNOSUPPORT` — and the page drew that as "no addresses" (N203).
    Names are a directory listing; the addresses below are ioctls and a file.
    """

    try:
        names = sorted(os.listdir("/sys/class/net"))
    except OSError:
        return None
    return [name for name in names if name != "lo"]


def _operstate(name: str) -> str:
    """The interface's link state as sysfs reports it, or `unknown`.

    `up` does not prove a Wi-Fi interface is associated and `down` does not
    prove it has no address; it is one fact beside the addresses, not a verdict
    on reachability.
    """

    try:
        state = Path(f"/sys/class/net/{name}/operstate").read_text(encoding="ascii").strip()
    except OSError:
        return "unknown"
    return state or "unknown"


def _host_addresses() -> list[dict[str, Any]] | None:
    """This machine's non-loopback interfaces, or None when the read fails.

    None rather than an empty list: "this machine has no interfaces" and "the
    sandbox refused the read" would otherwise draw the same empty list, and the
    page would report the second as the first — the shape of N73, where a
    permission failure read as a fact about the GPU.

    A row is returned even when it has no address, because a link that is down
    is the answer to half of "is this appliance on the network at all".
    """

    import fcntl

    names = _interface_names()
    if names is None:
        return None

    ipv6 = _ipv6_by_interface()
    rows: list[dict[str, Any]] = []
    for name in names:
        addresses = list(ipv6.get(name, []))
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            packed = fcntl.ioctl(
                probe.fileno(), _SIOCGIFADDR, struct.pack("256s", name[:15].encode("ascii"))
            )
            # `ifreq` is `char ifr_name[16]` followed by the union whose
            # `sockaddr_in` holds the family (2 bytes), the port (2) and the
            # address (4) — so the address is bytes 20..24. A 256-byte buffer
            # rather than an exact `ifreq`, because the kernel copies a whole
            # `ifreq` in and out and its size is the platform's: a buffer larger
            # than it is safe where a smaller one faults.
            ipv4 = socket.inet_ntoa(packed[20:24])
            if not ipaddress.ip_address(ipv4).is_loopback:
                addresses.append(ipv4)
        except OSError:
            # An interface with no IPv4 address. Not a failure of the read: the
            # interface may hold only IPv6, which is above.
            pass
        finally:
            probe.close()
        rows.append({"name": name, "state": _operstate(name), "addresses": sorted(addresses)})
    return rows


def _parse_default_route(text: str) -> str | None:
    """The IPv4 default route in `/proc/net/route`, as one line, or None."""

    best: tuple[int, str] | None = None
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 8:
            continue
        iface, destination, gateway, flags, _ref, _use, metric = fields[:7]
        try:
            if destination != "00000000" or not (int(flags, 16) & _RTF_GATEWAY):
                continue
            route = f"{socket.inet_ntoa(struct.pack('<I', int(gateway, 16)))} via {iface}"
            score = int(metric)
        except (OSError, ValueError):
            continue
        if best is None or score < best[0]:
            best = (score, route)
    return best[1] if best else None


def _default_route() -> str | None:
    try:
        text = Path("/proc/net/route").read_text(encoding="ascii")
    except OSError:
        return None
    return _parse_default_route(text)


def _parse_default_route_v6(text: str) -> str | None:
    """The IPv6 default route in `/proc/net/ipv6_route`, as one line, or None.

    A link-local next hop is shown with its interface because it is not an
    address without one. This is a fact to compare, not a URL to copy.
    """

    best: tuple[int, str] | None = None
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 10:
            continue
        destination, prefix, next_hop, metric, iface = (
            fields[0],
            fields[1],
            fields[4],
            fields[5],
            fields[9],
        )
        if destination != "0" * 32 or prefix != "00" or iface == "lo":
            continue
        try:
            packed = bytes.fromhex(next_hop)
            gateway = socket.inet_ntop(socket.AF_INET6, packed) if len(packed) == 16 else "::"
            score = int(metric, 16)
        except (OSError, ValueError):
            continue
        route = f"{gateway} via {iface}" if gateway != "::" else f"on-link via {iface}"
        if best is None or score < best[0]:
            best = (score, route)
    return best[1] if best else None


def _default_route_v6() -> str | None:
    try:
        text = Path("/proc/net/ipv6_route").read_text(encoding="ascii")
    except OSError:
        return None
    return _parse_default_route_v6(text)


def _parse_resolvers(text: str) -> list[str]:
    """The nameservers in a `resolv.conf`, in the order the host would ask them."""

    found: list[str] = []
    for line in text.splitlines():
        fields = line.split()
        if len(fields) >= 2 and fields[0] == "nameserver" and fields[1] not in found:
            found.append(fields[1])
    return found


def _resolvers() -> list[str] | None:
    try:
        text = Path("/etc/resolv.conf").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return _parse_resolvers(text)


def _clock() -> str | None:
    """Whether systemd-timesyncd says the clock is synchronized, when it can say.

    A missing `/run/systemd/timesync` means another time service, or none, so
    the answer is unknown rather than "not synchronized". The cost: only
    timesyncd deployments get the line, and a clock can be wrong while the file
    says otherwise.
    """

    directory = Path("/run/systemd/timesync")
    if not directory.is_dir():
        return None
    return "synchronized" if (directory / "synchronized").exists() else "not synchronized"


def _host_facts() -> dict[str, Any]:
    """What the host itself can say about the path to it, without a probe."""

    return {
        "default_route": _default_route(),
        "default_route_v6": _default_route_v6(),
        "resolver": _resolvers(),
        "clock": _clock(),
    }


def _cert_name(parts: object) -> str:
    """A certificate name, flattened the way `openssl x509 -subject` prints it.

    The same flattening `trust.py` uses on the client, kept here rather than
    shared because the two halves install separately (D111) and a one-function
    import would be a package dependency for a display string.
    """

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


def _cert_names(data: dict[str, Any]) -> list[str]:
    """SANs in one spelling: `DNS:name` and `IP:address`.

    `ssl` reports the latter as `IP Address`, which is also what the client's
    trust display prints; the short form is what `_covered` compares against.
    """

    value = data.get("subjectAltName")
    if not isinstance(value, (tuple, list)):
        return []
    names: list[str] = []
    for item in value:
        if not (isinstance(item, (tuple, list)) and len(item) == 2):
            continue
        kind, name = item
        if not isinstance(kind, str):
            continue
        names.append(f"{'IP' if kind == 'IP Address' else kind}:{name}")
    return names


def _decode_cert(pem: str) -> dict[str, Any]:
    """The human fields of a PEM certificate, using the stdlib's own decoder.

    `ssl._ssl._test_decode_cert` is the function CPython's own tests use; the
    client's trust display already relies on it. A build without it still gets
    the fingerprint, which is the decision that matters; the rest is context.
    """

    decode = getattr(getattr(ssl, "_ssl", None), "_test_decode_cert", None)
    if decode is None:
        return {}
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=True) as handle:
            handle.write(pem)
            handle.flush()
            data = decode(handle.name)
    except (OSError, ValueError, ssl.SSLError):
        return {}
    return data if isinstance(data, dict) else {}


def _days_left(not_after: str) -> int | None:
    if not not_after:
        return None
    try:
        expires = ssl.cert_time_to_seconds(not_after)
    except ValueError:
        return None
    return int((expires - time.time()) // 86400)


def _certificate(path: Path | None) -> dict[str, Any] | None:
    """The public facts of the certificate this process serves, or None.

    Read from the configured file rather than fetched over the loopback: the
    file is what this process loaded, and a second unverified connection would
    need D115's "the login card is the only one" amended. A certificate a proxy
    terminates is not this file; that is why the client card says what this
    client dials.
    """

    if path is None:
        return None
    try:
        pem = path.read_text(encoding="ascii")
        der = ssl.PEM_cert_to_DER_cert(pem)
    except (OSError, ValueError):
        return {"error": "unreadable"}

    data = _decode_cert(pem)
    subject = _cert_name(data.get("subject"))
    issuer = _cert_name(data.get("issuer"))
    not_after = str(data.get("notAfter") or "")
    digest = hashlib.sha256(der).digest()
    return {
        "subject": subject,
        "issuer": issuer,
        "self_signed": bool(subject) and subject == issuer,
        "names": _cert_names(data),
        "not_before": str(data.get("notBefore") or ""),
        "not_after": not_after,
        "days_left": _days_left(not_after),
        "fingerprint": ":".join(f"{byte:02X}" for byte in digest),
    }


def _covered(host: str, names: list[str]) -> bool:
    """Whether a certificate names this host, as a DNS name or an IP address."""

    for item in names:
        kind, _, value = item.partition(":")
        if kind == "DNS" and host.rstrip(".").lower() == value.rstrip(".").lower():
            return True
        if kind == "IP":
            try:
                if ipaddress.ip_address(host) == ipaddress.ip_address(value):
                    return True
            except ValueError:
                continue
    return False


def _candidate_urls(
    bind: str,
    port: int,
    tls: bool,
    reach: str,
    addresses: list[dict[str, Any]] | None,
    certificate_names: list[str] | None = None,
    public_name: str | None = None,
) -> list[dict[str, Any]]:
    """Where a client could point for this appliance, as far as this host knows.

    Candidates, not *the* URL: whether one of them resolves, is routable from the
    client's network, or survives a proxy or NAT is not a fact this process can
    have. The page says so beside the list.

    `public_name` is the one candidate the deployment has chosen, and it goes
    first marked `preferred`. It is the answer to “what do I put in the client”;
    the rest of the list is what the operator has to judge. It is still not a
    promise — this process does not resolve it — which is why the page keeps
    saying so (D130).

    `certificate_names` turns the list into a check as well: an address the
    certificate does not name is one a verifying client refuses, however open
    the port. A DNS name from the certificate is added as a candidate because it
    is how a client usually reaches an appliance, and this process cannot
    resolve it to say which address it lands on.
    """

    family = _family(bind)

    def entry(host: str, interface: str | None, *, name: bool = False) -> dict[str, Any]:
        row: dict[str, Any] = {"url": _url(host, port, tls), "interface": interface}
        if name:
            row["name"] = True
        if certificate_names is not None:
            row["certificate"] = _covered(host, certificate_names)
        return row

    if reach == "every-address" and addresses is None:
        # The read failed; the page says so. Naming the certificate's names here
        # would make "the list below is empty because the read failed" false.
        return []

    rows: list[dict[str, Any]] = []
    if reach == "every-address":
        for interface in addresses or []:
            for address in interface["addresses"]:
                if family == "ipv4" and ":" in address:
                    continue
                if family == "ipv6" and ":" not in address:
                    continue
                rows.append(entry(address, interface["name"]))
    else:
        rows.append(entry(bind.strip("[]"), None))

    if public_name:
        url = _url(public_name, port, tls)
        existing = next((row for row in rows if row["url"] == url), None)
        if existing is None:
            existing = entry(public_name, None)
        else:
            # The declared name is also an address this host holds. Keep the
            # interface it was found on and only move it to the front.
            rows.remove(existing)
        existing["preferred"] = True
        rows.insert(0, existing)

    seen = {row["url"] for row in rows}
    for item in certificate_names or []:
        kind, _, value = item.partition(":")
        if kind != "DNS" or "*" in value:
            continue
        url = _url(value, port, tls)
        if url in seen:
            continue
        seen.add(url)
        rows.append(entry(value, None, name=True))
    return rows


def _problems(
    tls: bool,
    reach: str,
    addresses: list[dict[str, Any]] | None,
    *,
    family: str | None = None,
    certificate: dict[str, Any] | None = None,
    public_name: str | None = None,
) -> list[dict[str, str]]:
    """What is wrong now, in the operator's words, and nothing speculative."""

    problems: list[dict[str, str]] = []
    if not tls and reach != "loopback":
        problems.append(
            {
                "level": "warn",
                "text": (
                    "No TLS is configured and this appliance listens beyond loopback, "
                    "so that address serves plain HTTP. A Neuman client refuses to send "
                    "a password over http to anything but 127.0.0.1 — a client on "
                    "another machine needs TLS, or a proxy in front — and anything else "
                    "that speaks HTTP will send the password in clear."
                ),
            }
        )
    if reach == "every-address" and addresses is None:
        problems.append(
            {
                "level": "warn",
                "text": (
                    "This appliance listens on every address, and this process could "
                    "not read the machine's own addresses to name them — so the list "
                    "below is empty because the read failed, not because there is "
                    "nothing to reach it at. `ip -brief address` on the appliance "
                    "lists them."
                ),
            }
        )
    if (
        reach == "every-address"
        and family == "ipv4"
        and addresses
        and any(":" in address for row in addresses for address in row["addresses"])
    ):
        problems.append(
            {
                "level": "warn",
                "text": (
                    "This appliance listens on every IPv4 address, so the IPv6 "
                    "addresses on this host cannot be reached. Bind `::` to serve "
                    "IPv6, and IPv4 too if the kernel's dual-stack setting allows it."
                ),
            }
        )
    if tls and certificate:
        if certificate.get("error"):
            problems.append(
                {
                    "level": "warn",
                    "text": (
                        "TLS is configured, but this process could not read the "
                        "certificate at the configured path, so it cannot say what "
                        "clients will be asked to trust."
                    ),
                }
            )
        else:
            days = certificate.get("days_left")
            not_after = certificate.get("not_after") or "the configured date"
            if public_name and not _covered(public_name, certificate.get("names") or []):
                # The one mismatch the page can prove: a name the deployment
                # publishes and a certificate that does not carry it. A client
                # that dials the name verifies it against these, so the port
                # being open changes nothing.
                problems.append(
                    {
                        "level": "error",
                        "text": (
                            f"The certificate does not name {public_name}, so a client "
                            "that dials it will refuse the connection however open the "
                            "port is. Add it to the certificate's subject alternative "
                            "names, or publish a name the certificate already carries."
                        ),
                    }
                )
            if days is not None and days < 0:
                amount = abs(days)
                unit = "day" if amount == 1 else "days"
                problems.append(
                    {
                        "level": "error",
                        "text": (
                            f"The TLS certificate expired {amount} {unit} ago "
                            f"({not_after}). A client that verifies it will refuse the "
                            "connection."
                        ),
                    }
                )
            elif days == 0:
                problems.append(
                    {
                        "level": "warn",
                        "text": (
                            f"The TLS certificate expires today ({not_after}). Renew or "
                            "replace it before a client refuses the connection."
                        ),
                    }
                )
            elif days is not None and days <= 30:
                problems.append(
                    {
                        "level": "warn",
                        "text": (
                            f"The TLS certificate expires in {days} days ({not_after}). "
                            "Renew or replace it before then."
                        ),
                    }
                )
    return problems


def network_report(services: Any) -> dict[str, Any]:
    """The session surface, the host's addresses, and where the settings live.

    Read-only by design (D68, D104). Everything here is derived from the running
    process's `Settings` or read from the host at request time; nothing is stored
    and nothing is written, so the answer is never stale and cannot disagree with
    what the server actually bound.

    A function rather than the route body because `doctor` composes the same
    facts. One implementation means the page and the checklist cannot describe
    two different listeners.
    """

    settings = services.settings
    public_name = settings.public_name or None
    tls = settings.tls_enabled
    reach = _reach(settings.bind)
    family = _family(settings.bind)
    addresses = _host_addresses()
    certificate = _certificate(settings.tls_cert) if tls else None
    names = (
        certificate.get("names")
        if certificate is not None and not certificate.get("error")
        else None
    )

    return {
        # D69: a value with no time on it is a rumour. This one is read now,
        # and the page draws the stamp so a tab left open says how old it is.
        "read_at": datetime.now(UTC).isoformat(),
        "hostname": socket.gethostname(),
        "release": __version__,
        "minimum_client": {
            "release": MIN_CLIENT_RELEASE,
            "rpc": MIN_CLIENT_RPC_VERSION,
        },
        "surface": {
            "bind": settings.bind,
            "port": settings.port,
            "tls": tls,
            # "loopback", "every-address" or "one-address": the page turns
            # this into the sentence `bind` alone cannot be.
            "reach": reach,
            # Which family that reach is in. `0.0.0.0` and `::` both mean
            # "every address" and neither means the other's family (N203).
            "family": family,
        },
        # What this deployment says clients call it, or null when it has
        # not said. The page recommends this one URL and checks the
        # certificate against it; it does not stop offering the others,
        # because a name is a claim this process cannot resolve (D130).
        "public_name": public_name,
        "urls": _candidate_urls(
            settings.bind, settings.port, tls, reach, addresses, names, public_name
        ),
        "interfaces": addresses,
        "certificate": certificate,
        "host": _host_facts(),
        "problems": _problems(
            tls,
            reach,
            addresses,
            family=family,
            certificate=certificate,
            public_name=public_name,
        ),
        # Where these values come from, so the section can name the file
        # instead of implying it can change them. Two spellings because the
        # server must not know which installation it is on (D104), and the
        # restart because no change here takes effect without one.
        "deployment": {
            "restart": "systemctl restart neuman-server",
            "nixos": "services.neuman.publicName / bind / port / tls",
            "package": (
                "NEUMAN_PUBLIC_NAME / NEUMAN_BIND / NEUMAN_PORT / NEUMAN_TLS_CERT / "
                "NEUMAN_TLS_KEY in /etc/neuman/server.env"
            ),
            "firewall": {
                "nixos": "services.neuman.firewall.enable / allowedSources",
                "package": (
                    f"sudo neuman-setup --allow <source>, or open TCP {settings.port} "
                    "in this host's firewall"
                ),
            },
        },
    }


async def _network(request: Request) -> Response:
    from starlette.responses import JSONResponse

    return JSONResponse(network_report(services_of(request)))
