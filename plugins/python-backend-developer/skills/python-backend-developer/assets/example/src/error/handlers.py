"""The one place an exception becomes a response.

Two responsibilities beyond mapping:

- **Nothing escapes.** FastAPI's and Starlette's own exceptions are mapped explicitly, so no
  endpoint can answer in a shape other than problem+json. Anything unmapped is caught by
  `UnhandledExceptionMiddleware` - not by an `Exception` handler, for the reason given there.
- **Nothing leaks.** 4xx detail names fields, never values. 5xx detail is a fixed string, and the
  real cause is logged against the same traceId the client receives.
"""

import logging
from http import HTTPStatus

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from error import violations
from error.exceptions import BusinessException, Details, SystemException, UnauthorizedException
from error.problem import from_business_exception, problem, reason_phrase, server_error
from error.request_id import current_request_id
from model.api.problem import FieldViolation
from repository.database.errors import DuplicateRecordError, StaleRecordError

log = logging.getLogger(__name__)


def install_exception_handlers(app: FastAPI) -> None:
    """Register every handler. Starlette matches by MRO, so the `BusinessException` handler also
    covers `NotFoundException`, `DuplicateException`, and any subclass added later."""
    app.add_exception_handler(BusinessException, _business)  # type: ignore[arg-type]
    app.add_exception_handler(UnauthorizedException, _unauthorized)  # type: ignore[arg-type]
    app.add_exception_handler(SystemException, _system)  # type: ignore[arg-type]
    app.add_exception_handler(RequestValidationError, _validation)  # type: ignore[arg-type]
    app.add_exception_handler(HTTPException, _http)  # type: ignore[arg-type]
    app.add_exception_handler(StaleRecordError, _stale)  # type: ignore[arg-type]
    app.add_exception_handler(DuplicateRecordError, _duplicate_record)  # type: ignore[arg-type]


# ------------------------------------------------------------------- the service's own failures


async def _business(request: Request, exception: BusinessException) -> Response:
    log.warning(
        "%s on %s %s: %s %s",
        exception.status.value,
        request.method,
        request.url.path,
        exception.message,
        dict(exception.details),
    )
    return from_business_exception(request, exception)


async def _unauthorized(request: Request, exception: UnauthorizedException) -> Response:
    """A 401 must say how to authenticate (RFC 9110 11.6.1), and RFC 6750 adds why a token that
    was presented failed - which tells a client to refresh rather than retry."""
    response = await _business(request, exception)
    presented = exception.details.get("reason") != "missing-token"
    response.headers["WWW-Authenticate"] = 'Bearer error="invalid_token"' if presented else "Bearer"
    return response


async def _system(request: Request, exception: SystemException) -> Response:
    _log_server_failure(request, exception.status, exception.details, exception)
    return server_error(request, exception.status)


# --------------------------------------------------------------------------- request validation


async def _validation(request: Request, exception: RequestValidationError) -> Response:
    errors = exception.errors()
    if violations.is_malformed_json(errors):
        log.warning("400 malformed body on %s %s", request.method, request.url.path)
        return problem(
            request,
            HTTPStatus.BAD_REQUEST,
            "The request body is not valid JSON.",
        )
    found = violations.from_validation_errors(errors)
    log.warning(
        "400 validation failed on %s %s: %s",
        request.method,
        request.url.path,
        ", ".join(violation.field for violation in found),
    )
    return problem(
        request,
        HTTPStatus.BAD_REQUEST,
        _detail_for(found),
        violations=found,
    )


def _detail_for(found: list[FieldViolation]) -> str:
    """'2 fields are invalid: amountCents, customerId' - the names, never the values."""
    names = ", ".join(violation.field or "(body)" for violation in found)
    noun = "field is" if len(found) == 1 else "fields are"
    return f"{len(found)} {noun} invalid: {names}"


# ---------------------------------------------------------------------------- protocol failures


async def _http(request: Request, exception: HTTPException) -> Response:
    """Starlette's routing (404, 405), the body limit (413), and the content-type guard (415)."""
    status = exception.status_code
    if status >= 500:
        _log_server_failure(request, HTTPStatus(status), {}, exception)
        return server_error(request, status)

    headers = exception.headers
    match status:
        case HTTPStatus.NOT_FOUND:
            detail = f"No endpoint {request.method} {request.url.path}."
        case HTTPStatus.METHOD_NOT_ALLOWED:
            allowed = (headers or {}).get("Allow", "")
            detail = f"{request.method} is not supported here. Supported: {allowed}."
        case HTTPStatus.REQUEST_ENTITY_TOO_LARGE:
            detail = "The request body exceeds the maximum accepted size."
        case HTTPStatus.UNSUPPORTED_MEDIA_TYPE:
            detail = "This endpoint accepts application/json."
        case _:
            # Whatever Starlette or FastAPI put in `detail` is theirs, not part of this contract.
            detail = reason_phrase(status)
    log.warning("%s on %s %s", status, request.method, request.url.path)
    return problem(request, status, detail, headers=headers)


# ------------------------------------------------------------------------------- persistence


async def _stale(request: Request, exception: StaleRecordError) -> Response:
    log.warning("409 concurrent modification on %s %s", request.method, request.url.path)
    return problem(
        request,
        HTTPStatus.CONFLICT,
        "The resource was modified concurrently. Re-read it and retry.",
    )


async def _duplicate_record(request: Request, exception: DuplicateRecordError) -> Response:
    """A uniqueness violation the service did not translate. The constraint name and the values
    are in the exception, so they are logged and never returned."""
    log.warning(
        "409 unhandled duplicate on %s %s", request.method, request.url.path, exc_info=exception
    )
    return problem(
        request,
        HTTPStatus.CONFLICT,
        "The request conflicts with the current state of the resource.",
    )


# ------------------------------------------------------------------------------- the backstop


class UnhandledExceptionMiddleware:
    """Anything no handler claimed is a bug in this service, so it is a 500 problem.

    Why not `app.add_exception_handler(Exception, ...)`: Starlette moves a handler for
    `Exception` into `ServerErrorMiddleware`, the outermost layer - *outside* every user
    middleware. The response then misses the `X-Request-Id` header, the traceId has already been
    reset, and Starlette re-raises after responding so the server logs the traceback a second time.
    Catching here, inside `RequestIdMiddleware`, avoids all three.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception as exception:
            request = Request(scope)
            _log_server_failure(request, HTTPStatus.INTERNAL_SERVER_ERROR, {}, exception)
            if started:
                # Half a response is on the wire; there is nothing left to correct.
                raise
            response = server_error(request, HTTPStatus.INTERNAL_SERVER_ERROR)
            await response(scope, receive, send)


# ---------------------------------------------------------------------------------- helpers


def _log_server_failure(
    request: Request, status: HTTPStatus, details: Details, exception: BaseException
) -> None:
    """The only place a 5xx's context survives: the response carries neither message nor details."""
    log.error(
        "%s on %s %s (traceId=%s) details=%s",
        status.value,
        request.method,
        request.url.path,
        current_request_id(),
        dict(details),
        exc_info=exception,
    )
