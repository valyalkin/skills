"""Auth0's JWKS endpoint for the unit tests: an `httpx.MockTransport` behind the real client.

The production `JwksClient` and `TokenVerifier` run unchanged; only the bytes on the wire are
local. Integration tests use WireMock for the same endpoint instead.
"""

import httpx

from config.auth import AuthSettings
from service.auth.jwks_client import JwksClient
from service.auth.token_verifier import TokenVerifier
from tests.support import tokens


class FakeAuth0:
    def __init__(self) -> None:
        self.fetches = 0
        # Set to make the endpoint fail: a status, or a transport error.
        self.status = 200
        self.unreachable = False
        self.body = tokens.key_set().model_dump_json(exclude_none=True)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.fetches += 1
        if self.unreachable:
            raise httpx.ConnectError("Auth0 is down", request=request)
        return httpx.Response(self.status, text=self.body)

    def http_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self._handle))

    def verifier(self, http: httpx.AsyncClient, settings: AuthSettings) -> TokenVerifier:
        return TokenVerifier(JwksClient(http, settings), settings)
