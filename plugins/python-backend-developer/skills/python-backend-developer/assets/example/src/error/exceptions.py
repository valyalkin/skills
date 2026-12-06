"""The two exception families every rule in this service is expressed with.

A `BusinessException` is the caller's fault and always a 4xx; a `SystemException` is this service's
(or a dependency's) fault and always a 5xx. Each takes **a message and an optional details
mapping**, and nothing else:

```python
raise NotFoundException(
    f"Invoice {invoice_id} was not found",
    {"resource": "invoice", "invoiceId": invoice_id},
)
```

The message becomes the problem `detail` (prose, for a person). The mapping becomes `details`
(structured, for a client) on a 4xx, and is logged - never returned - on a 5xx. The status is a
property of the class, so a raise site cannot get it wrong, and there is no error-code enum for
every feature to edit.

Two rules for `details`. **Scalars only** - `Details` makes that a type
error rather than a convention, so mypy rejects a model or an ORM entity. And **nothing
secret**: assume the response lands in a log aggregator the caller does not control.
"""

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from http import HTTPStatus
from typing import ClassVar
from uuid import UUID

type Scalar = str | int | float | bool | Decimal | UUID | datetime | date | Enum
type DetailValue = Scalar | Sequence[Scalar]
type Details = Mapping[str, DetailValue]


class BusinessException(Exception):  # noqa: N818 - the name is the contract shared with Kotlin
    """A request the caller can fix. 400, unless a subclass says otherwise.

    Raise it from `service/` only. Controllers do not decide status codes and repositories know
    nothing about HTTP; this is the single channel through which a business rule becomes a
    response. A new 4xx is a new subclass with a `status` - checked when the class is defined.
    """

    status: ClassVar[HTTPStatus] = HTTPStatus.BAD_REQUEST

    def __init__(self, message: str, details: Details | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: Details = details or {}

    def __init_subclass__(cls) -> None:
        super().__init_subclass__()
        if not cls.status.is_client_error:
            msg = f"{cls.__name__} is a BusinessException, but its status {cls.status} is not 4xx"
            raise TypeError(msg)


class NotFoundException(BusinessException):
    """The addressed resource does not exist. 404."""

    status = HTTPStatus.NOT_FOUND


class DuplicateException(BusinessException):
    """The write would break a uniqueness rule. 409."""

    status = HTTPStatus.CONFLICT


class UnauthorizedException(BusinessException):
    """401: no credentials, or credentials this service cannot verify. Re-authenticating can fix
    it. The response carries `WWW-Authenticate: Bearer`, as RFC 9110 requires."""

    status = HTTPStatus.UNAUTHORIZED


class ForbiddenException(BusinessException):
    """403: the caller is known, and is not allowed to do this. Re-authenticating will not help."""

    status = HTTPStatus.FORBIDDEN


class UnprocessableEntityException(BusinessException):
    """Well formed, the resource exists, and a business rule refuses it. 422.

    The `type` of a 422 only says "unprocessable", so put a discriminator in `details` -
    `{"reason": "already-paid"}` - whenever more than one rule can produce this status.
    """

    status = HTTPStatus.UNPROCESSABLE_ENTITY


class SystemException(Exception):  # noqa: N818
    """This service or a dependency failed. Always 5xx, never the caller's fault.

    The message and the details are for the log. The response carries a fixed, safe detail and no
    `details` at all, correlated with the log line through the traceId. Chain the cause with
    `raise SystemException(...) from exc` - it is logged with the traceback.
    """

    def __init__(
        self,
        message: str,
        details: Details | None = None,
        status: HTTPStatus = HTTPStatus.INTERNAL_SERVER_ERROR,
    ) -> None:
        if not status.is_server_error:
            msg = f"SystemException describes a server failure, but was given {status}"
            raise ValueError(msg)
        super().__init__(message)
        self.message = message
        self.details: Details = details or {}
        self.status = status
