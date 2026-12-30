"""Stops reading a request body as soon as it is larger than an upload may be.

The web framework stores the whole body in a temporary file before the route
runs, so a check inside the route is too late to protect the disk.
"""

from starlette.formparsers import MultiPartException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# Boundaries and part headers around the file itself.
MULTIPART_OVERHEAD = 64 * 1024


class _BodyTooLarge(MultiPartException):
    """A MultiPartException, so that the form parser closes its temporary files."""


class UploadSizeLimit:
    def __init__(self, app: ASGIApp, max_file_bytes: int, message: str) -> None:
        self.app = app
        self.max_body_bytes = max_file_bytes + MULTIPART_OVERHEAD
        self.message = message

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        refusal = JSONResponse({"detail": self.message}, status_code=400, headers={"Connection": "close"})
        declared = dict(scope["headers"]).get(b"content-length", b"")
        if declared.isdigit() and int(declared) > self.max_body_bytes:
            await refusal(scope, receive, send)
            return

        received = 0
        too_large = False
        response_started = False

        # The declared length can be missing or false, so the bytes are counted too.
        async def counted_receive() -> Message:
            nonlocal received, too_large
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_body_bytes:
                    too_large = True
                    raise _BodyTooLarge(self.message)
            return message

        # The framework turns the error into its own reply: ours replaces it.
        async def guarded_send(message: Message) -> None:
            nonlocal response_started
            if too_large and not response_started:
                return
            response_started = True
            await send(message)

        try:
            await self.app(scope, counted_receive, guarded_send)
        except _BodyTooLarge:
            pass
        if too_large and not response_started:
            await refusal(scope, receive, send)
