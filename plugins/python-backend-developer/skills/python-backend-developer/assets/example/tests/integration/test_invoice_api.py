"""The invoice endpoints end to end: real Postgres, the payment gateway stubbed in WireMock.

Mocking at the network boundary - rather than replacing PaymentGatewayClient - means the client's
URL building, serialisation, timeouts and error mapping are under test too.
"""

import json
from uuid import UUID, uuid4

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.support.problems import assert_problem
from tests.support.wiremock import Fault, RequestPattern, ResponseDefinition, WireMock

INVOICES = "/api/v1/invoices"
CHARGES = RequestPattern(method="POST", url_path="/charges")


async def create(
    client: httpx.AsyncClient, amount_cents: int = 2500, customer: UUID | None = None
) -> dict[str, object]:
    response = await client.post(
        INVOICES, json={"customerId": str(customer or uuid4()), "amountCents": amount_cents}
    )
    assert response.status_code == 201, response.text
    body: dict[str, object] = response.json()
    return body


async def status_in_db(engine: AsyncEngine, invoice_id: object) -> str | None:
    async with engine.connect() as connection:
        found = await connection.scalar(
            text("SELECT status FROM invoices WHERE id = :id"), {"id": invoice_id}
        )
    return None if found is None else str(found)


# --------------------------------------------------------------------------------- happy paths


async def test_create_answers_201_with_location_and_camel_case(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    customer = uuid4()
    response = await client.post(INVOICES, json={"customerId": str(customer), "amountCents": 2500})

    assert response.status_code == 201
    body = response.json()
    assert response.headers["location"] == f"{INVOICES}/{body['id']}"
    assert body == {
        "id": body["id"],
        "customerId": str(customer),
        "amountCents": 2500,
        "status": "PENDING",
        "createdAt": "2026-10-23T09:15:00Z",
    }
    assert await status_in_db(engine, UUID(body["id"])) == "PENDING"


async def test_get_returns_the_stored_invoice(client: httpx.AsyncClient) -> None:
    created = await create(client)

    response = await client.get(f"{INVOICES}/{created['id']}")

    assert (response.status_code, response.json()) == (200, created)


async def test_list_pages_and_filters(client: httpx.AsyncClient, wiremock: WireMock) -> None:
    for amount in (100, 200, 300):
        await create(client, amount)
    paid = await create(client, 400)
    await wiremock.stub(CHARGES, ResponseDefinition(json_body={"chargeId": "ch_1"}))
    await client.post(f"{INVOICES}/{paid['id']}/payment")

    first = (await client.get(INVOICES, params={"size": 2})).json()
    pending = (await client.get(INVOICES, params={"status": "PENDING"})).json()

    assert (first["page"], first["size"], first["totalElements"], first["totalPages"]) == (
        0,
        2,
        4,
        2,
    )
    assert len(first["content"]) == 2
    assert {item["amountCents"] for item in pending["content"]} == {100, 200, 300}


async def test_cancel_deletes_a_pending_invoice(
    client: httpx.AsyncClient, engine: AsyncEngine
) -> None:
    created = await create(client)

    response = await client.delete(f"{INVOICES}/{created['id']}")

    assert (response.status_code, response.content) == (204, b"")
    assert await status_in_db(engine, UUID(str(created["id"]))) is None


async def test_pay_charges_the_gateway_and_marks_paid(
    client: httpx.AsyncClient, wiremock: WireMock, engine: AsyncEngine
) -> None:
    created = await create(client, 2500)
    await wiremock.stub(CHARGES, ResponseDefinition(json_body={"chargeId": "ch_123"}))

    response = await client.post(f"{INVOICES}/{created['id']}/payment")

    assert (response.status_code, response.json()["status"]) == (200, "PAID")
    (charge,) = await wiremock.find(CHARGES)
    assert json.loads(charge.body) == {"invoiceId": created["id"], "amountCents": 2500}
    assert await status_in_db(engine, UUID(str(created["id"]))) == "PAID"


# ------------------------------------------------------------------------ business rule errors


async def test_an_unknown_invoice_is_404_naming_the_resource(client: httpx.AsyncClient) -> None:
    missing = uuid4()

    response = await client.get(f"{INVOICES}/{missing}")

    problem = assert_problem(response, 404)
    assert response.json()["details"] == {"resource": "invoice", "invoiceId": str(missing)}
    assert problem.detail == f"Invoice {missing} was not found"


async def test_a_second_pending_invoice_is_409_with_a_reason(client: httpx.AsyncClient) -> None:
    customer = uuid4()
    await create(client, 2500, customer)

    response = await client.post(INVOICES, json={"customerId": str(customer), "amountCents": 2500})

    assert_problem(response, 409)
    assert response.json()["details"] == {
        "reason": "pending-invoice-exists",
        "customerId": str(customer),
        "amountCents": 2500,
    }


async def test_paying_twice_is_422_and_charges_once(
    client: httpx.AsyncClient, wiremock: WireMock
) -> None:
    created = await create(client)
    await wiremock.stub(CHARGES, ResponseDefinition(json_body={"chargeId": "ch_1"}))
    await client.post(f"{INVOICES}/{created['id']}/payment")

    response = await client.post(f"{INVOICES}/{created['id']}/payment")

    assert_problem(response, 422)
    details = response.json()["details"]
    assert (details["reason"], details["status"]) == ("not-payable", "PAID")
    assert await wiremock.count(CHARGES) == 1


async def test_cancelling_a_paid_invoice_is_422_already_paid(
    client: httpx.AsyncClient, wiremock: WireMock
) -> None:
    created = await create(client)
    await wiremock.stub(CHARGES, ResponseDefinition(json_body={"chargeId": "ch_1"}))
    await client.post(f"{INVOICES}/{created['id']}/payment")

    response = await client.delete(f"{INVOICES}/{created['id']}")

    assert_problem(response, 422)
    assert response.json()["details"]["reason"] == "already-paid"


# ------------------------------------------------------------------------ the upstream failing


async def assert_gateway_failure_is_503(
    client: httpx.AsyncClient,
    engine: AsyncEngine,
    response_definition: ResponseDefinition,
    wiremock: WireMock,
) -> None:
    created = await create(client)
    await wiremock.stub(CHARGES, response_definition)

    response = await client.post(f"{INVOICES}/{created['id']}/payment")

    problem = assert_problem(response, 503)
    # A 5xx describes this service's internals, which are not the caller's business.
    assert problem.details is None
    assert "gateway" not in problem.detail.lower()
    assert await status_in_db(engine, UUID(str(created["id"]))) == "PENDING"


async def test_a_gateway_error_is_503_and_the_invoice_stays_pending(
    client: httpx.AsyncClient, engine: AsyncEngine, wiremock: WireMock
) -> None:
    await assert_gateway_failure_is_503(
        client, engine, ResponseDefinition(status=500, json_body={"error": "db down"}), wiremock
    )


async def test_a_gateway_timeout_is_503(
    client: httpx.AsyncClient, engine: AsyncEngine, wiremock: WireMock
) -> None:
    slow = ResponseDefinition(json_body={"chargeId": "late"}, fixed_delay_milliseconds=2000)
    await assert_gateway_failure_is_503(client, engine, slow, wiremock)


async def test_a_dropped_connection_is_503(
    client: httpx.AsyncClient, engine: AsyncEngine, wiremock: WireMock
) -> None:
    reset = ResponseDefinition(fault=Fault.CONNECTION_RESET_BY_PEER)
    await assert_gateway_failure_is_503(client, engine, reset, wiremock)


async def test_an_unreadable_gateway_answer_is_503(
    client: httpx.AsyncClient, engine: AsyncEngine, wiremock: WireMock
) -> None:
    await assert_gateway_failure_is_503(
        client, engine, ResponseDefinition(json_body={"unexpected": True}), wiremock
    )


async def test_readiness_is_up_with_a_reachable_database(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/ready")

    assert (response.status_code, response.json()) == (200, {"status": "UP"})
