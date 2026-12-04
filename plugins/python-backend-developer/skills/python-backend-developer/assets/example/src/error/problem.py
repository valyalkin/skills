"""Builds the one response shape this service produces for errors: RFC 9457 problem+json.

`type` is always `about:blank`. RFC 9457 defines that value for exactly this case - a problem
with no type of its own - and says `title` should then be the status's reason phrase. Clients
branch on `status`, on the field codes in `errors`, and on `details.reason`; never on `detail`.

Fields are copied in explicitly. Nothing reflects over an exception, so a message, a SQL fragment
or a class name cannot reach the client by accident.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from http import HTTPStatus

from starlette.requests import Request
from starlette.responses import Response

from error.exceptions import BusinessException, Details
from error.request_id import current_request_id
from model.api.problem import FieldViolation, ProblemDetail

PROBLEM_JSON = "application/problem+json"
PROBLEM_TYPE = "about:blank"

SAFE_SERVER_DETAIL = "The request could not be completed. Quote the traceId when reporting this."


class ProblemResponse(Response):
    media_type = PROBLEM_JSON


def problem(
    request: Request,
    status: int,
    detail: str,
    *,
    violations: list[FieldViolation] | None = None,
    details: Details | None = None,
    headers: Mapping[str, str] | None = None,
) -> ProblemResponse:
    body = ProblemDetail(
        type=PROBLEM_TYPE,
        title=reason_phrase(status),
        status=status,
        detail=detail,
        instance=request.url.path,
        timestamp=datetime.now(UTC),
        trace_id=current_request_id(),
        errors=violations or None,
        details=dict(details) if details else None,
    )
    return ProblemResponse(
        content=body.model_dump_json(exclude_none=True),
        status_code=status,
        headers=headers,
    )


def from_business_exception(request: Request, exception: BusinessException) -> ProblemResponse:
    """A 4xx the service raised itself. Its details are published: they describe the caller's own
    request back to them."""
    return problem(
        request,
        exception.status,
        exception.message,
        details=exception.details,
    )


def server_error(request: Request, status: int) -> ProblemResponse:
    """A 5xx never describes what actually broke: no message and no details. Both are logged
    against the traceId instead, which is all a caller needs in order to report it."""
    return problem(request, status, SAFE_SERVER_DETAIL)


def reason_phrase(status: int) -> str:
    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"
