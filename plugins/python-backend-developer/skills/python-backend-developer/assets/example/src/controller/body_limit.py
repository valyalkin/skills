"""Rejects an oversized request body with a 413 problem, before a handler buffers it.

Why not FastAPI's own `max_body_size`: Starlette installs that limit *outside* every user
middleware, and when it trips it replaces whatever the application answered with a plain-text
"Content Too Large" - no problem+json, no `X-Request-Id`, no traceId. This one sits inside
`RequestIdMiddleware` and raises an `HTTPException`, so the ordinary handler renders it.
"""

from http import HTTPStatus

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class BodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = Headers(scope=scope).get("content-length")
        declared_too_large = (
            declared is not None and declared.isdigit() and int(declared) > self.max_bytes
        )
        received = 0

        async def limited_receive() -> Message:
            # Raised from inside the endpoint's own body read, so the exception handlers see it.
            nonlocal received
            if declared_too_large:
                raise HTTPException(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                # A chunked body declares no length; count what actually arrives.
                if received > self.max_bytes:
                    raise HTTPException(HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
            return message

        await self.app(scope, limited_receive, send)
