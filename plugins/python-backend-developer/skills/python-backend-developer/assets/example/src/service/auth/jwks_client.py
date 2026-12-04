"""Auth0's signing keys, fetched asynchronously and cached for the life of the process.

PyJWT ships `PyJWKClient`, but it fetches with `urllib` - a blocking call on the event loop, on
the request path. This client uses the process's `httpx.AsyncClient` instead, and adds the two
behaviours a resource server needs:

- **Lazy.** Nothing is fetched at startup, so the service boots while Auth0 is unreachable (the
  same reason the Kotlin service builds its decoder from a JWKS URI, not an issuer URI).
- **Rotation without amplification.** An unknown `kid` re-fetches the set - Auth0 rotated its
  keys - but at most once per `min_refresh_seconds`, and concurrent requests share one fetch.
  Without both, a burst of tokens with invented `kid`s becomes a burst of calls to Auth0.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from http import HTTPStatus

import httpx
from jwt import PyJWK
from jwt.exceptions import InvalidKeyError, PyJWKError
from pydantic import BaseModel, ConfigDict, ValidationError

from config.auth import AuthSettings
from error.exceptions import SystemException

log = logging.getLogger(__name__)


class JsonWebKey(BaseModel):
    """One entry of the set. Only the members used to pick a key are declared; the rest (`n`,
    `e`, `x5c`, ...) are kept as-is for PyJWT, which owns the cryptography."""

    model_config = ConfigDict(extra="allow", frozen=True)

    kid: str
    kty: str
    use: str | None = None


class JsonWebKeySet(BaseModel):
    keys: list[JsonWebKey]


def create_http_client(settings: AuthSettings) -> httpx.AsyncClient:
    """Its own pool and timeouts: a slow Auth0 must not starve the payment gateway's pool."""
    return httpx.AsyncClient(
        timeout=httpx.Timeout(
            connect=settings.connect_timeout,
            read=settings.read_timeout,
            write=settings.read_timeout,
            pool=settings.connect_timeout,
        ),
    )


class JwksClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        settings: AuthSettings,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._url = settings.jwks_endpoint
        self._min_refresh = settings.jwks_min_refresh_seconds
        self._monotonic = monotonic
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None
        self._lock = asyncio.Lock()

    async def key(self, kid: str) -> PyJWK | None:
        """The signing key with this id, or None if Auth0 does not publish one."""
        if kid in self._keys:
            return self._keys[kid]
        async with self._lock:
            # Another request may have refreshed the set while this one waited for the lock.
            if kid not in self._keys and self._may_refresh():
                await self._refresh()
        return self._keys.get(kid)

    def _may_refresh(self) -> bool:
        return self._fetched_at is None or self._monotonic() - self._fetched_at >= self._min_refresh

    async def _refresh(self) -> None:
        try:
            response = await self._http.get(self._url)
            response.raise_for_status()
            found = JsonWebKeySet.model_validate_json(response.content)
        except (httpx.HTTPError, ValidationError) as exc:
            # 503, not 401: the caller's token may be perfectly valid. Not caching the failure
            # means the next request retries, so recovery needs no restart.
            raise SystemException(
                "The identity provider's signing keys could not be fetched",
                {"url": self._url},
                HTTPStatus.SERVICE_UNAVAILABLE,
            ) from exc
        self._keys = self._usable(found)
        self._fetched_at = self._monotonic()
        log.info("Fetched %d signing key(s) from %s", len(self._keys), self._url)

    @staticmethod
    def _usable(found: JsonWebKeySet) -> dict[str, PyJWK]:
        keys: dict[str, PyJWK] = {}
        for jwk in found.keys:
            if jwk.kty != "RSA" or jwk.use not in {None, "sig"}:
                continue
            try:
                keys[jwk.kid] = PyJWK(jwk.model_dump(exclude_none=True), algorithm="RS256")
            except PyJWKError, InvalidKeyError:
                # PyJWK raises either, depending on what is wrong. One bad key in the set must
                # not take down verification with every other key.
                log.warning("Ignoring an unreadable signing key %s", jwk.kid)
        return keys
