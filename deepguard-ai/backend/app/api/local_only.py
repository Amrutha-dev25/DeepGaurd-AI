"""Lets only this computer use the investigation API, and only pages that belong to the app.

There is no login, by decision: the app is for one person on their own computer. So each
request has to show that it was made here, and that no other website made it:

    connection   from this computer, and not passed on by a proxy or tunnel
    Host         a name of this computer. Stops a website whose name was pointed at 127.0.0.1
    Origin       a local page that the app knows, if a browser names one
    X-DeepGuard-Request   on everything that changes something. A browser lets another website
                 send this header only after asking, and the CORS settings answer no

It does not protect against other programs or other users of this computer: they can send any
header. It decides before the body is read: of a refused request, nothing is stored. /api/analyze is not covered: see docs/API.md.
"""

import ipaddress
import re
from collections.abc import Iterable
from urllib.parse import urlsplit

from anyio import move_on_after
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

PREFIX = "/api/v1"
CHANGE_HEADER = "X-DeepGuard-Request"

_LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}
_HOST = re.compile(r"(localhost|127\.0\.0\.1|\[::1\])(:[0-9]{1,5})?", re.IGNORECASE)
_PROXY_HEADERS = ("forwarded", "via", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip")
SILENCE_SECONDS = 5  # without new data from a client that was refused
_READING = {"GET", "HEAD", "OPTIONS"}


def local_origins(origins: Iterable[str]) -> frozenset[str]:
    """Those of the allowed origins that are pages on this computer. "*" is none."""
    return frozenset(o for o in origins if urlsplit(o).hostname in _LOCAL_NAMES)


def _is_this_computer(client: tuple[str, int] | None) -> bool:
    try:
        address = ipaddress.ip_address(client[0])
    except (TypeError, IndexError, ValueError):
        return False
    return (getattr(address, "ipv4_mapped", None) or address).is_loopback


def problem(scope: Scope, origins: frozenset[str]) -> tuple[str, str] | None:
    """Why this request is refused: a code and a sentence. None: it may pass."""
    headers = Headers(scope=scope)
    if not _is_this_computer(scope.get("client")) or any(name in headers for name in _PROXY_HEADERS):
        return "not_local", "Investigations can only be used on the computer that runs them."
    hosts = headers.getlist("host")
    if len(hosts) != 1 or not _HOST.fullmatch(hosts[0]):
        return "host_refused", "This address is not accepted. Use localhost or 127.0.0.1."
    sent_by = headers.getlist("origin")
    if sent_by:
        if len(sent_by) != 1 or sent_by[0] not in origins:
            return "origin_refused", "This page may not use the investigation API."
    elif headers.get("sec-fetch-site", "none") not in ("none", "same-origin"):
        return "origin_refused", "This page may not use the investigation API."
    if scope["method"] not in _READING and headers.get(CHANGE_HEADER) != "1":
        return "header_missing", f"This request needs the header {CHANGE_HEADER}: 1."
    return None


class LocalOnly:
    """`max_discarded_bytes`: how much of a refused upload is read and thrown away. More ends the connection."""

    def __init__(self, app: ASGIApp, origins: frozenset[str], max_discarded_bytes: int) -> None:
        self.app, self.origins, self.max_discarded_bytes = app, origins, max_discarded_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # "in", not "startswith": a path prefix set by a server must not lead around this.
        if scope["type"] not in ("http", "websocket") or PREFIX not in scope["path"]:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})  # there is none, and none may appear unguarded
            return

        async def private_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        if refused := problem(scope, self.origins):
            code, detail = refused
            scope["deepguard_code"] = code  # for the log
            answer = JSONResponse({"detail": detail, "code": code}, status_code=403, headers={"Connection": "close"})
            await private_send({"type": "http.response.start", "status": 403, "headers": answer.raw_headers})
            await private_send({"type": "http.response.body", "body": answer.body, "more_body": True})
            # The client has the whole answer now. But if the connection were closed while its upload
            # is unread, the system would reset it, and Windows would throw the answer away.
            await self._discard(receive)
            await private_send({"type": "http.response.body", "body": b"", "more_body": False})
            return
        await self.app(scope, receive, private_send)

    async def _discard(self, receive: Receive) -> None:
        """Read the rest of a refused request without keeping it, within limits."""
        left = self.max_discarded_bytes
        while left >= 0:
            message = None
            with move_on_after(SILENCE_SECONDS):
                message = await receive()
            if message is None or not message.get("more_body"):  # silent, gone or complete
                return
            left -= len(message.get("body", b""))
