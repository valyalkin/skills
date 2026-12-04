"""Authentication end to end: the key set fetched over HTTP from WireMock, real Postgres behind.

The unit suite (`tests/unit/controller/test_security.py`) covers every refusal. These check that
the production wiring - settings, the lifespan's HTTP client, the cache - works against a real
endpoint, and that a refused write leaves no trace in the database.
"""

import uuid

import httpx

from tests.support import tokens
from tests.support.problems import assert_problem

INVOICES = "/api/v1/invoices"


async def test_a_valid_token_lists_invoices(client: httpx.AsyncClient) -> None:
    response = await client.get(INVOICES, headers=tokens.bearer(tokens.read_only()))

    assert response.status_code == 200, response.text


async def test_a_token_for_another_api_is_refused(client: httpx.AsyncClient) -> None:
    other_api = tokens.token(audience="https://api.someone-else.example.com")

    response = await client.get(INVOICES, headers=tokens.bearer(other_api))

    assert_problem(response, 401)


async def test_a_refused_write_changes_nothing(client: httpx.AsyncClient) -> None:
    body = {"customerId": str(uuid.uuid4()), "amountCents": 2500}

    refused = await client.post(INVOICES, json=body, headers=tokens.bearer(tokens.read_only()))

    assert_problem(refused, 403)
    assert (await client.get(INVOICES)).json()["totalElements"] == 0
