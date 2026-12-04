"""Turns a bearer token into a `Principal`, or refuses it with a 401.

Everything a resource server must check, in one place: the signature against Auth0's published
key, the algorithm (RS256 only, so neither `none` nor an HS256 token signed with the public key
gets in), the issuer, **the audience**, and `exp`/`nbf`/`iat`. The audience is the check most
often missing; without it this service accepts any token its tenant issued for any other API.

What went wrong is logged; the caller learns only whether to refresh (`token-expired`) or not
(`invalid-token`). Telling an attacker which check failed helps nobody else.
"""

import logging

import jwt
from pydantic import BaseModel, ConfigDict, ValidationError

from config.auth import AuthSettings
from error.exceptions import UnauthorizedException
from model.domain.principal import Principal
from service.auth.jwks_client import JwksClient

log = logging.getLogger(__name__)

ALGORITHM = "RS256"
REQUIRED_CLAIMS = ["exp", "iat", "iss", "aud", "sub"]


class _Claims(BaseModel):
    """The claims this service reads, once PyJWT has verified them."""

    model_config = ConfigDict(extra="ignore", frozen=True)

    sub: str
    # Auth0 grants scopes as one space-delimited string.
    scope: str = ""


class TokenVerifier:
    def __init__(self, jwks: JwksClient, settings: AuthSettings) -> None:
        self._jwks = jwks
        self._issuer = str(settings.issuer)
        self._audience = settings.audience
        self._leeway = settings.leeway_seconds

    async def verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
        except jwt.InvalidTokenError as exc:
            raise _invalid("not a JWT") from exc
        kid = header.get("kid")
        if header.get("alg") != ALGORITHM or not isinstance(kid, str):
            raise _invalid(f"alg={header.get('alg')!r} kid={kid!r}")

        key = await self._jwks.key(kid)
        if key is None:
            raise _invalid(f"no published key {kid!r}")

        try:
            claims = jwt.decode(
                token,
                key.key,
                algorithms=[ALGORITHM],
                audience=self._audience,
                issuer=self._issuer,
                leeway=self._leeway,
                options={"require": REQUIRED_CLAIMS},
            )
        except jwt.ExpiredSignatureError as exc:
            raise UnauthorizedException(
                "The bearer token has expired", {"reason": "token-expired"}
            ) from exc
        except jwt.InvalidTokenError as exc:
            raise _invalid(str(exc)) from exc

        try:
            verified = _Claims.model_validate(claims)
        except ValidationError as exc:
            raise _invalid("unexpected claim types") from exc
        return Principal(subject=verified.sub, scopes=frozenset(verified.scope.split()))


def _invalid(why: str) -> UnauthorizedException:
    log.info("Rejected a bearer token: %s", why)
    return UnauthorizedException("The bearer token is not valid", {"reason": "invalid-token"})
