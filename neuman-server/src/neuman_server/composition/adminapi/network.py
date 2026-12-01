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

**The cost.** An operator who opened this section meaning to change the address
has to leave the page, edit a file and restart the unit. The section's job is
to make that a two-minute edit with the right file named, not to pretend it is
a setting.
"""

from __future__ import annotations

import ipaddress
import socket
import struct
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .deps import services_of

if TYPE_CHECKING:  # pragma: no cover
    from starlette.requests import Request
    from starlette.responses import Response

__all__ = ["admin_network_routes"]


def admin_network_routes() -> list[Any]:
    from starlette.routing import Route

    return [Route("/admin/network", _network, methods=["GET"])]


# `SIOCGIFADDR` from <linux/sockios.h>. Spelled out because Python exposes no
# constant for it, and the alternative — shelling out to `ip` — is a binary the
# unit's sandbox does not put on PATH.
_SIOCGIFADDR = 0x8915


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


def _host_addresses() -> list[dict[str, Any]] | None:
    """This machine's own non-loopback addresses, by interface, or None.

    None rather than an empty list: "this machine has no addresses" and "the
    sandbox refused the call" would otherwise draw the same empty list, and the
    page would report the second as the first — the shape of N73, where a
    permission failure read as a fact about the GPU.
    """

    import fcntl

    try:
        names = sorted({name for _index, name in socket.if_nameindex()})
    except OSError:
        return None

    ipv6 = _ipv6_by_interface()
    rows: list[dict[str, Any]] = []
    for name in names:
        if name == "lo":
            continue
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
        if addresses:
            rows.append({"name": name, "addresses": sorted(addresses)})
    return rows


def _candidate_urls(
    bind: str,
    port: int,
    tls: bool,
    reach: str,
    addresses: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Where a client could point for this appliance, as far as this host knows.

    Candidates, not *the* URL: whether one of them resolves, is routable from the
    client's network, or survives a proxy or NAT is not a fact this process can
    have. The page says so beside the list.
    """

    if reach != "every-address":
        return [{"url": _url(bind, port, tls), "interface": None}]
    return [
        {"url": _url(address, port, tls), "interface": row["name"]}
        for row in addresses or []
        for address in row["addresses"]
    ]


def _problems(
    tls: bool, reach: str, addresses: list[dict[str, Any]] | None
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
    return problems


async def _network(request: Request) -> Response:
    """The session surface, the host's addresses, and where the settings live.

    Read-only by design (D68, D104). Everything here is derived from the running
    process's `Settings` or read from the host at request time; nothing is stored
    and nothing is written, so the answer is never stale and cannot disagree with
    what the server actually bound.
    """

    from starlette.responses import JSONResponse

    services = services_of(request)
    settings = services.settings
    tls = settings.tls_enabled
    reach = _reach(settings.bind)
    addresses = _host_addresses()

    return JSONResponse(
        {
            # D69: a value with no time on it is a rumour. This one is read now,
            # and the page draws the stamp so a tab left open says how old it is.
            "read_at": datetime.now(UTC).isoformat(),
            "hostname": socket.gethostname(),
            "surface": {
                "bind": settings.bind,
                "port": settings.port,
                "tls": tls,
                # "loopback", "every-address" or "one-address": the page turns
                # this into the sentence `bind` alone cannot be.
                "reach": reach,
            },
            "urls": _candidate_urls(settings.bind, settings.port, tls, reach, addresses),
            "interfaces": addresses,
            "problems": _problems(tls, reach, addresses),
            # Where these values come from, so the section can name the file
            # instead of implying it can change them. Two spellings because the
            # server must not know which installation it is on (D104), and the
            # restart because no change here takes effect without one.
            "deployment": {
                "restart": "systemctl restart neuman-server",
                "nixos": "services.neuman.bind / port / tls",
                "package": (
                    "NEUMAN_BIND / NEUMAN_PORT / NEUMAN_TLS_CERT / NEUMAN_TLS_KEY "
                    "in /etc/neuman/server.env"
                ),
            },
        }
    )
