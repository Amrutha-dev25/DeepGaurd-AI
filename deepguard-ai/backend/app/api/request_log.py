"""One line for each request, in place of the web server's own, which prints whole addresses.

It names the pattern of the route and never the address: that holds case IDs, and can hold anything.
"""

import logging
import time
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core import logs

logger = logging.getLogger(__name__)

# Asked again and again while somebody waits. Only worth a line if something is wrong.
_QUIET = {"/health", "/livez", "/health/ready", "/readyz", "/api/v1/investigations/{case_id}"}


class RequestLog:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started, status = time.monotonic(), 0

        async def noting_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        with logs.context(request=uuid4().hex[:12]):
            try:
                await self.app(scope, receive, noting_send)
            except Exception:
                status = status or 500  # the web server reports the exception itself
                raise
            finally:
                fields = {"method": scope["method"], "status": status, "duration_ms": round((time.monotonic() - started) * 1000)}
                if route := getattr(scope.get("route"), "path", None):
                    fields["route"] = route
                if code := scope.get("deepguard_code"):  # why it was refused
                    fields["code"] = code
                quiet = status < 400 and (scope["method"] == "OPTIONS" or (scope["method"] == "GET" and route in _QUIET))
                level = (logging.ERROR if status >= 500 and status != 503 else logging.WARNING if status >= 400 or not status
                         else logging.DEBUG if quiet else logging.INFO)
                logger.log(level, "request", extra=dict(fields))
