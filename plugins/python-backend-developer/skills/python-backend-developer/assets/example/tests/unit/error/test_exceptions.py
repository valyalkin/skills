from http import HTTPStatus

import pytest

from error.exceptions import (
    BusinessException,
    DuplicateException,
    NotFoundException,
    SystemException,
    UnprocessableEntityException,
)


@pytest.mark.parametrize(
    ("exception_type", "status"),
    [
        (BusinessException, HTTPStatus.BAD_REQUEST),
        (NotFoundException, HTTPStatus.NOT_FOUND),
        (DuplicateException, HTTPStatus.CONFLICT),
        (UnprocessableEntityException, HTTPStatus.UNPROCESSABLE_ENTITY),
    ],
)
def test_the_status_is_a_property_of_the_type(
    exception_type: type[BusinessException], status: HTTPStatus
) -> None:
    raised = exception_type("message", {"reason": "x"})
    assert (raised.status, raised.message, raised.details) == (status, "message", {"reason": "x"})


def test_details_default_to_empty() -> None:
    assert NotFoundException("gone").details == {}


def test_a_business_exception_subclass_must_be_4xx() -> None:
    with pytest.raises(TypeError, match="not 4xx"):

        class Broken(BusinessException):  # pyright: ignore[reportUnusedClass]
            status = HTTPStatus.BAD_GATEWAY


def test_a_new_4xx_is_one_subclass() -> None:
    class Gone(BusinessException):
        status = HTTPStatus.GONE

    assert Gone("expired").status is HTTPStatus.GONE


def test_system_exception_defaults_to_500() -> None:
    assert SystemException("boom").status is HTTPStatus.INTERNAL_SERVER_ERROR


def test_system_exception_refuses_a_client_status() -> None:
    with pytest.raises(ValueError, match="server failure"):
        SystemException("boom", status=HTTPStatus.NOT_FOUND)
