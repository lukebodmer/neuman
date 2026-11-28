"""How the client reaches the core: one authenticated WebSocket.

The client logs in — through the UI it serves — and holds the session cookie
that login returned. That cookie authenticates a single WebSocket to `/client`,
and everything above this module reads like a conversation: send a message,
receive a message. The handshake, dispatches, results and cancellation all ride
the same socket.

The transport is deliberately just two calls. There is no URL building and no
protocol knowledge here; the daemon above owns the message vocabulary.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, Protocol

__all__ = [
    "Connection",
    "LinkClosed",
    "NoServer",
    "NoSession",
    "Transport",
    "WebSocketTransport",
    "client_url",
]

# One message. Generous, because a dispatch's stdout rides base64-encoded and is
# therefore ~4/3 its size.
MAX_MESSAGE_BYTES = 8 * 1024 * 1024

COOKIE = "neuman_session"


class NoServer(Exception):
    """No appliance address is known yet.

    A client installed from a `.pkg` starts before anyone has told it which
    appliance it belongs to, and its UI is where that answer is given. This is
    not a connection failure to back off from: the daemon waits for the login
    that stores one (D114).
    """


class NoSession(Exception):
    """The appliance is known, but this installation has no session for it yet."""


class LinkClosed(Exception):
    """The socket closed, with the code and reason the other end gave.

    The daemon needs the code to tell a refusal it must not retry (4406, and
    the older 4400 an appliance that predates the version payload still sends)
    from a connection that simply went away. `websockets` raises this itself;
    translating it here keeps the daemon free of the transport library and the
    protocol above the socket free of close codes.
    """

    def __init__(self, code: int | None, reason: str = "") -> None:
        super().__init__(
            f"connection closed ({code}): {reason}" if reason else f"connection closed ({code})"
        )
        self.code = code
        self.reason = reason


class Connection(Protocol):
    async def send(self, message: dict[str, Any]) -> None: ...

    async def recv(self) -> dict[str, Any]: ...

    async def close(self) -> None: ...


class Transport(Protocol):
    async def connect(self) -> Connection: ...


class _WebSocketConnection:
    def __init__(self, websocket: Any) -> None:
        self._websocket = websocket

    async def send(self, message: dict[str, Any]) -> None:
        await self._websocket.send(json.dumps(message, separators=(",", ":")))

    async def recv(self) -> dict[str, Any]:
        import websockets

        try:
            return json.loads(await self._websocket.recv())
        except websockets.exceptions.ConnectionClosed as error:
            raise LinkClosed(
                getattr(error, "code", None), getattr(error, "reason", "") or ""
            ) from error

    async def close(self) -> None:
        await self._websocket.close()


def client_url(server: str) -> str:
    """The core's `/client` socket, in the WebSocket scheme it is served under."""

    scheme = "wss" if server.startswith("https") else "ws"
    host = server.split("://", 1)[-1].rstrip("/")
    return f"{scheme}://{host}/client"


class WebSocketTransport:
    """A connection to the core's `/client` socket, as the logged-in account.

    The cookie is the whole credential. An expired one is refused by the core at
    the handshake (`4401`), which surfaces as a `websockets` handshake error and
    the daemon backs off — so a user who has logged out is a client that
    reconnects when they log in again, rather than one that hammers.

    The URL is a callable because a `.pkg` install has none until its own UI
    login stores one (D114): the daemon asks again on every connect rather than
    holding an address that did not exist when it started.
    """

    def __init__(
        self,
        *,
        url: str | Callable[[], str | None],
        cookie: Callable[[], str | None],
    ) -> None:
        self._url = url
        self._cookie = cookie

    async def connect(self) -> Connection:
        import websockets

        url = self._url() if callable(self._url) else self._url
        if not url:
            raise NoServer("no appliance address yet: sign in through the UI")
        cookie = self._cookie()
        if not cookie:
            # No stored session yet. The daemon waits for the login that stores
            # one rather than backing off from an answer that cannot change.
            raise NoSession("no session for the core: log in through the UI")

        websocket = await websockets.connect(
            url,
            additional_headers={"Cookie": f"{COOKIE}={cookie}"},
            max_size=MAX_MESSAGE_BYTES,
        )
        return _WebSocketConnection(websocket)
