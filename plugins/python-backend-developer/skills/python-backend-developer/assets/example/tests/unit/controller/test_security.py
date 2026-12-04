"""The resource-server contract, through the real app with real signed tokens - no Docker.

The verifier is the production one; only its key set arrives through a MockTransport instead of
from Auth0 (see `tests/support/auth0.py`). So each of these would fail if its check were deleted
- most importantly the audience check, the one most often missing.

Paths that fail before the database are used to show a token was accepted: a malformed invoice id
is a 400 for an authenticated caller and a 401 for anyone else.
"""

import httpx
import pytest

from tests.support import tokens
from tests.support.auth0 import FakeAuth0
from tests.support.problems import assert_problem

INVOICES = "/api/v1/invoices"
PAST_AUTH = f"{INVOICES}/not-a-uuid"  # 400 once authenticated, without touching the database


async def test_no_token_is_a_401_problem_that_says_how_to_authenticate(
    anonymous_client: httpx.AsyncClient,
) -> None:
    response = await anonymous_client.get(INVOICES)

    problem = assert_problem(response, 401)
    assert response.headers["www-authenticate"] == "Bearer"
    assert problem.details == {"reason": "missing-token"}


async def test_a_caller_s_request_id_survives_a_401(anonymous_client: httpx.AsyncClient) -> None:
    response = await anonymous_client.get(INVOICES, headers={"X-Request-Id": "caller-trace-7"})

    problem = assert_problem(response, 401)
    assert problem.trace_id == "caller-trace-7"


async def test_another_scheme_counts_as_no_token(anonymous_client: httpx.AsyncClient) -> None:
    response = await anonymous_client.get(INVOICES, headers={"Authorization": "Basic dTpw"})

    assert assert_problem(response, 401).details == {"reason": "missing-token"}


@pytest.mark.parametrize(
    "token",
    [
        pytest.param("not-a-jwt", id="not a JWT"),
        pytest.param(tokens.token(audience="https://api.someone-else.example.com"), id="audience"),
        pytest.param(tokens.token(audience=None), id="no audience"),
        pytest.param(tokens.token(issuer="https://evil.example.com/"), id="issuer"),
        pytest.param(tokens.token(subject=None), id="no subject"),
        pytest.param(tokens.token(signed_by_a_stranger=True), id="signature"),
        pytest.param(tokens.token(kid="a-key-nobody-published"), id="unknown key"),
        pytest.param(tokens.hs256_signed_with_the_public_key(), id="HS256 confusion"),
        pytest.param(tokens.unsigned(), id="alg none"),
        pytest.param(tokens.scope_as_a_list(), id="scope not a string"),
    ],
)
async def test_a_token_that_fails_any_check_is_refused(
    anonymous_client: httpx.AsyncClient, token: str
) -> None:
    response = await anonymous_client.get(PAST_AUTH, headers=tokens.bearer(token))

    problem = assert_problem(response, 401)
    assert problem.details == {"reason": "invalid-token"}
    # Which check failed is logged, not returned.
    assert problem.detail == "The bearer token is not valid"
    assert response.headers["www-authenticate"] == 'Bearer error="invalid_token"'


async def test_an_expired_token_says_so_so_the_client_refreshes(
    anonymous_client: httpx.AsyncClient,
) -> None:
    response = await anonymous_client.get(PAST_AUTH, headers=tokens.bearer(tokens.expired()))

    assert assert_problem(response, 401).details == {"reason": "token-expired"}


async def test_a_valid_token_gets_past_authentication(
    anonymous_client: httpx.AsyncClient,
) -> None:
    response = await anonymous_client.get(PAST_AUTH, headers=tokens.bearer(tokens.read_only()))

    assert_problem(response, 400)


async def test_authentication_runs_before_validation(anonymous_client: httpx.AsyncClient) -> None:
    # An anonymous caller learns nothing about the API's shape from validation errors.
    response = await anonymous_client.get(PAST_AUTH)

    assert_problem(response, 401)


async def test_authentication_runs_before_the_content_type_check(
    anonymous_client: httpx.AsyncClient,
) -> None:
    response = await anonymous_client.post(
        INVOICES, content="hello", headers={"Content-Type": "text/plain"}
    )

    assert_problem(response, 401)


async def test_a_token_without_the_write_scope_is_a_403_naming_the_scope(
    anonymous_client: httpx.AsyncClient,
) -> None:
    response = await anonymous_client.post(
        INVOICES, json={}, headers=tokens.bearer(tokens.read_only())
    )

    problem = assert_problem(response, 403)
    assert problem.details == {
        "reason": "insufficient-scope",
        "requiredScopes": ["invoices:write"],
    }
    # Re-authenticating would not help, so there is no challenge.
    assert "www-authenticate" not in response.headers


async def test_the_probes_and_the_api_document_need_no_token(
    anonymous_client: httpx.AsyncClient,
) -> None:
    assert (await anonymous_client.get("/health/live")).status_code == 200
    assert (await anonymous_client.get("/openapi.json")).status_code == 200


async def test_an_unreachable_auth0_is_a_503_not_a_401(
    anonymous_client: httpx.AsyncClient, auth0: FakeAuth0
) -> None:
    # The caller's token may be fine; blaming it would send them round a login loop. An unknown
    # key id forces a fetch even though the set is cached.
    auth0.unreachable = True
    try:
        response = await anonymous_client.get(
            PAST_AUTH, headers=tokens.bearer(tokens.token(kid="rotated-key"))
        )
    finally:
        auth0.unreachable = False

    problem = assert_problem(response, 503)
    assert problem.details is None
