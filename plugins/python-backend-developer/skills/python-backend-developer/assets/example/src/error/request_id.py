"""Gives every request an id, and makes it the same value in three places.

The log lines for the request (via `config/logging.py`), the `X-Request-Id` response header, and
the `traceId` on any problem response. That is what makes a 500 reportable: the caller quotes the
traceId and it finds the traceback.

This is a **pure ASGI** middleware, deliberately not `BaseHTTPMiddleware`: the latter runs the
endpoint in a separate task, so a context variable set here would not be visible inside it.
"""

import re
import uuid
from contextvars import ContextVar

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADER = "X-Request-Id"
UNKNOWN = "unknown"

# An inbound id is honoured so a trace survives across services - but only if it looks like an
# id. Anything else would be an injection vector into every log line for the request.
_ACCEPTABLE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_request_id: ContextVar[str] = ContextVar("request_id", default=UNKNOWN)


def current_request_id() -> str:
    return _request_id.get()


def new_request_id() -> str:
    return uuid.uuid4().hex[:16]


class RequestIdMiddleware:
    """Outermost of this service's middleware, so every response - errors included - carries it."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        inbound = _inbound(scope)
        request_id = inbound if inbound and _ACCEPTABLE.match(inbound) else new_request_id()
        token = _request_id.set(request_id)

        async def send_with_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            _request_id.reset(token)


def _inbound(scope: Scope) -> str | None:
    wanted = HEADER.lower().encode("latin-1")
    for name, value in scope["headers"]:
        if name == wanted:
            return bytes(value).decode("latin-1")
    return None
