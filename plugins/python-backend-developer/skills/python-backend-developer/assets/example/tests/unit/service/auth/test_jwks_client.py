import asyncio
from collections.abc import AsyncIterator
from http import HTTPStatus

import httpx
import pytest

from config.auth import AuthSettings
from error.exceptions import SystemException
from service.auth.jwks_client import JwksClient
from tests.support import tokens
from tests.support.auth0 import FakeAuth0

MIN_REFRESH = 60.0


class FakeMonotonic:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def auth0() -> FakeAuth0:
    # Not the session one: each test counts its own fetches.
    return FakeAuth0()


@pytest.fixture
async def http(auth0: FakeAuth0) -> AsyncIterator[httpx.AsyncClient]:
    async with auth0.http_client() as client:
        yield client


@pytest.fixture
def monotonic() -> FakeMonotonic:
    return FakeMonotonic()


@pytest.fixture
def jwks(http: httpx.AsyncClient, monotonic: FakeMonotonic) -> JwksClient:
    settings = AuthSettings(
        issuer=tokens.ISSUER,  # type: ignore[arg-type]
        audience=tokens.AUDIENCE,
        jwks_min_refresh_seconds=MIN_REFRESH,
    )
    return JwksClient(http, settings, monotonic=monotonic)


async def test_nothing_is_fetched_until_a_key_is_needed(auth0: FakeAuth0, jwks: JwksClient) -> None:
    assert auth0.fetches == 0
    assert await jwks.key(tokens.KEY_ID) is not None
    assert auth0.fetches == 1


async def test_a_known_key_is_served_from_the_cache(auth0: FakeAuth0, jwks: JwksClient) -> None:
    for _ in range(5):
        await jwks.key(tokens.KEY_ID)

    assert auth0.fetches == 1


async def test_concurrent_requests_share_one_fetch(auth0: FakeAuth0, jwks: JwksClient) -> None:
    await asyncio.gather(*(jwks.key(tokens.KEY_ID) for _ in range(20)))

    assert auth0.fetches == 1


async def test_an_unknown_key_refetches_but_no_more_often_than_allowed(
    auth0: FakeAuth0, jwks: JwksClient, monotonic: FakeMonotonic
) -> None:
    await jwks.key(tokens.KEY_ID)
    # Invented key ids, as an attacker would send: no extra calls to Auth0 inside the window.
    for i in range(10):
        assert await jwks.key(f"made-up-{i}") is None
    assert auth0.fetches == 1

    monotonic.now += MIN_REFRESH
    await jwks.key("rotated-key")
    assert auth0.fetches == 2


@pytest.mark.parametrize("status", [HTTPStatus.INTERNAL_SERVER_ERROR, HTTPStatus.NOT_FOUND])
async def test_an_error_from_auth0_is_a_503(
    auth0: FakeAuth0, jwks: JwksClient, status: HTTPStatus
) -> None:
    auth0.status = status

    with pytest.raises(SystemException) as raised:
        await jwks.key(tokens.KEY_ID)
    assert raised.value.status is HTTPStatus.SERVICE_UNAVAILABLE


async def test_an_unreadable_key_set_is_a_503(auth0: FakeAuth0, jwks: JwksClient) -> None:
    auth0.body = "<html>maintenance</html>"

    with pytest.raises(SystemException):
        await jwks.key(tokens.KEY_ID)


async def test_a_failure_is_not_cached(auth0: FakeAuth0, jwks: JwksClient) -> None:
    auth0.unreachable = True
    with pytest.raises(SystemException):
        await jwks.key(tokens.KEY_ID)

    auth0.unreachable = False
    assert await jwks.key(tokens.KEY_ID) is not None


async def test_keys_that_cannot_sign_rs256_are_ignored(auth0: FakeAuth0, jwks: JwksClient) -> None:
    auth0.body = (
        '{"keys": ['
        '{"kid": "ec", "kty": "EC", "crv": "P-256", "x": "a", "y": "b"},'
        '{"kid": "enc", "kty": "RSA", "use": "enc", "n": "AQAB", "e": "AQAB"},'
        '{"kid": "broken", "kty": "RSA", "use": "sig", "n": "!!", "e": "!!"}'
        "]}"
    )

    for kid in ("ec", "enc", "broken"):
        assert await jwks.key(kid) is None
