"""One real request per error shape that can be produced without a database.

Each asserts the status, the `type`, a traceId that matches `X-Request-Id`, the exact pointers and
codes, and the absence of tracebacks, SQL, library names and rejected values. Together with
`tests/integration/test_invoice_api.py` this is what makes "every error is a problem" a property of
the build rather than an intention.
"""

import json
from collections.abc import AsyncIterator

import httpx
import pytest

from tests.support.problems import assert_problem

INVOICES = "/api/v1/invoices"
CUSTOMER = "6f1c7d4e-0f4a-4f1a-9a8e-2b9d2a3c4d5e"


async def test_an_unhandled_bug_is_a_500_that_says_nothing(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.get("/test/failures/bug")

    problem = assert_problem(response, 500)
    assert problem.detail.startswith("The request could not be completed")
    assert problem.details is None


async def test_a_system_exception_publishes_neither_message_nor_details(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.get("/test/failures/system")

    assert_problem(response, 500)
    assert "details" not in response.json()
    assert "disk full" not in response.text


async def test_a_business_exception_publishes_its_message_and_details(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.get("/test/failures/business")

    problem = assert_problem(response, 400)
    assert problem.detail == "You asked for something impossible"
    assert problem.details == {"reason": "impossible"}
    assert problem.title == "Bad Request"
    assert problem.instance == "/test/failures/business"


async def test_a_stale_write_is_409_concurrent_modification(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.get("/test/failures/stale")

    assert_problem(response, 409)


async def test_an_untranslated_duplicate_is_409_without_the_constraint(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.get("/test/failures/duplicate")

    assert_problem(response, 409)
    assert "ux_secret_constraint" not in response.text


async def test_a_field_constraint_names_the_field(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.post(INVOICES, json={"customerId": CUSTOMER, "amountCents": -1})

    problem = assert_problem(response, 400)
    assert problem.detail == "1 field is invalid: amountCents"
    assert [v.model_dump() for v in problem.errors or []] == [
        {
            "pointer": "#/amountCents",
            "field": "amountCents",
            "code": "GreaterThan",
            "message": "Input should be greater than 0",
        }
    ]


async def test_missing_fields_are_each_required_by_name(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.post(INVOICES, json={})

    problem = assert_problem(response, 400)
    assert {(v.field, v.code) for v in problem.errors or []} == {
        ("customerId", "Required"),
        ("amountCents", "Required"),
    }


async def test_a_wrong_type_is_named_and_the_value_never_echoed(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.post(
        INVOICES, json={"customerId": CUSTOMER, "amountCents": "abc-SENSITIVE"}
    )

    problem = assert_problem(response, 400)
    (violation,) = problem.errors or []
    assert (violation.field, violation.code, violation.message) == (
        "amountCents",
        "TypeMismatch",
        "must be a valid integer",
    )
    assert "SENSITIVE" not in response.text


async def test_a_nested_field_gets_a_json_pointer(offline_client: httpx.AsyncClient) -> None:
    order = {"lines": [{"quantity": 1, "sku": "a"}, {"quantity": 0, "sku": ""}]}
    response = await offline_client.post("/test/failures/orders", json=order)

    problem = assert_problem(response, 400)
    assert sorted(v.pointer for v in problem.errors or []) == [
        "#/lines/1/quantity",
        "#/lines/1/sku",
    ]


async def test_malformed_json_is_400_without_the_parser_message(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.post(
        INVOICES, content=b"{not json", headers={"Content-Type": "application/json"}
    )

    problem = assert_problem(response, 400)
    assert problem.errors is None
    assert "Expecting" not in response.text


async def test_a_bad_path_parameter_is_named(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.get(f"{INVOICES}/not-a-uuid")

    problem = assert_problem(response, 400)
    (violation,) = problem.errors or []
    assert (violation.pointer, violation.code, violation.message) == (
        "#/id",
        "TypeMismatch",
        "must be a valid UUID",
    )
    assert "not-a-uuid" not in (problem.errors or [])[0].message


async def test_a_bad_query_value_is_named(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.get(INVOICES, params={"status": "LOST", "size": 0})

    problem = assert_problem(response, 400)
    assert {(v.field, v.code) for v in problem.errors or []} == {
        ("status", "TypeMismatch"),
        ("size", "GreaterThanEqual"),
    }


async def test_missing_query_param_and_header_are_required(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.get("/test/failures/params")

    problem = assert_problem(response, 400)
    assert {(v.field, v.code) for v in problem.errors or []} == {
        ("limit", "Required"),
        ("x-tenant", "Required"),
    }


async def test_an_unknown_property_is_accepted_not_rejected(
    offline_client: httpx.AsyncClient,
) -> None:
    # Tolerant reader: a client deployed ahead of this service must not get a 400. The request
    # still fails - on the amount, and only on the amount.
    body = {"customerId": CUSTOMER, "amountCents": 0, "discountPct": 10}
    response = await offline_client.post(INVOICES, json=body)

    problem = assert_problem(response, 400)
    assert [v.field for v in problem.errors or []] == ["amountCents"]


async def test_an_unknown_endpoint_is_404(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.get("/api/v1/nothing-here")

    problem = assert_problem(response, 404)
    assert problem.detail == "No endpoint GET /api/v1/nothing-here."


async def test_a_wrong_method_is_405_with_allow(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.put(INVOICES, json={})

    problem = assert_problem(response, 405)
    # Starlette reports the methods of the first route matching the path, not all of them.
    assert response.headers["allow"] == "GET"
    assert problem.detail == "PUT is not supported here. Supported: GET."


async def test_a_non_json_body_is_415(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.post(
        INVOICES, content=b"customerId=x", headers={"Content-Type": "text/plain"}
    )

    assert_problem(response, 415)


async def test_an_oversized_body_is_413(offline_client: httpx.AsyncClient) -> None:
    body = json.dumps({"customerId": CUSTOMER, "amountCents": 1, "padding": "x" * 10_000})
    response = await offline_client.post(
        INVOICES, content=body, headers={"Content-Type": "application/json"}
    )

    assert_problem(response, 413)


async def test_an_inbound_request_id_is_honoured(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.get(
        "/test/failures/business", headers={"X-Request-Id": "abc-123"}
    )

    assert response.headers["x-request-id"] == "abc-123"
    assert response.json()["traceId"] == "abc-123"


async def test_a_hostile_request_id_is_replaced(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.get(
        "/test/failures/business", headers={"X-Request-Id": "x\r\nInjected: yes"}
    )

    assert response.headers["x-request-id"] != "x\r\nInjected: yes"
    assert len(response.headers["x-request-id"]) == 16


async def test_readiness_is_503_when_the_database_is_unreachable(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.get("/health/ready")

    assert_problem(response, 503)


async def test_liveness_does_not_depend_on_the_database(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.get("/health/live")

    assert (response.status_code, response.json()) == (200, {"status": "UP"})


async def test_a_chunked_oversized_body_is_413(offline_client: httpx.AsyncClient) -> None:
    async def chunks() -> AsyncIterator[bytes]:
        yield b'{"customerId": "6f1c7d4e-0f4a-4f1a-9a8e-2b9d2a3c4d5e", "padding": "'
        for _ in range(10):
            yield b"x" * 1000
        yield b'"}'

    # No Content-Length: the limit has to count what actually arrives.
    response = await offline_client.post(
        INVOICES, content=chunks(), headers={"Content-Type": "application/json"}
    )

    assert_problem(response, 413)


async def test_another_framework_4xx_keeps_its_status_but_not_its_text(
    offline_client: httpx.AsyncClient,
) -> None:
    response = await offline_client.get("/test/failures/http/418")

    problem = assert_problem(response, 418)
    assert problem.detail == "I'm a Teapot"
    assert "framework text" not in response.text


async def test_an_unknown_status_still_gets_a_title(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.get("/test/failures/http/499")

    problem = assert_problem(response, 499)
    assert (problem.title, problem.detail) == ("Error", "Error")


async def test_a_framework_5xx_is_a_safe_server_error(offline_client: httpx.AsyncClient) -> None:
    response = await offline_client.get("/test/failures/http/502")

    assert_problem(response, 502)
    assert "framework text" not in response.text


async def test_a_failure_after_the_response_started_is_not_disguised(
    offline_client: httpx.AsyncClient,
) -> None:
    # Half a response is already on the wire, so there is no status left to correct: the
    # backstop logs and re-raises, and the server aborts the connection.
    with pytest.raises(RuntimeError, match="failed mid-stream"):
        await offline_client.get("/test/failures/stream")
