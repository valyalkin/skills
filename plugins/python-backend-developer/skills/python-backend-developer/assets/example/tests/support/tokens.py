"""Real, signed access tokens for the tests, and the key set that verifies them.

Nothing in the verification path is replaced: unit tests serve this key set to the production
`JwksClient` through an `httpx.MockTransport`, integration tests serve it from WireMock. So the
signature check, the algorithm pin and the issuer/audience/expiry checks all run for real. A test
that overrides the verifier with a stub proves only that the stub works - it would still pass
with the audience check deleted.
"""

import hashlib
import hmac
import time

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from jwt.algorithms import RSAAlgorithm
from jwt.utils import base64url_encode
from pydantic import BaseModel

from service.auth.jwks_client import JsonWebKey, JsonWebKeySet

ISSUER = "https://test-issuer.example.com/"
AUDIENCE = "https://api.test.example.com"
JWKS_PATH = "/.well-known/jwks.json"
KEY_ID = "test-key-1"
READ = "invoices:read"
WRITE = "invoices:write"

_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class _Header(BaseModel):
    alg: str
    typ: str = "JWT"
    kid: str


class Claims(BaseModel):
    iss: str | None = ISSUER
    aud: str | None = AUDIENCE
    sub: str | None = "auth0|test-user"
    iat: int | None = None
    exp: int | None = None
    scope: str | list[str] | None = f"{READ} {WRITE}"


def key_set() -> JsonWebKeySet:
    """What the JWKS endpoint serves: public parts only."""
    public = RSAAlgorithm.to_jwk(_KEY.public_key(), as_dict=True)
    return JsonWebKeySet(
        keys=[JsonWebKey.model_validate({**public, "kid": KEY_ID, "use": "sig", "alg": "RS256"})]
    )


def token(
    *,
    scopes: list[str] | None = None,
    audience: str | None = AUDIENCE,
    issuer: str | None = ISSUER,
    subject: str | None = "auth0|test-user",
    expires_in: int = 3600,
    kid: str = KEY_ID,
    signed_by_a_stranger: bool = False,
) -> str:
    now = int(time.time())
    claims = Claims(
        iss=issuer,
        aud=audience,
        sub=subject,
        iat=now - 60,
        exp=now + expires_in,
        scope=" ".join(scopes) if scopes is not None else f"{READ} {WRITE}",
    )
    key = _OTHER_KEY if signed_by_a_stranger else _KEY
    return jwt.encode(
        claims.model_dump(exclude_none=True), key, algorithm="RS256", headers={"kid": kid}
    )


def expired() -> str:
    return token(expires_in=-3600)


def read_only() -> str:
    return token(scopes=[READ])


def scope_as_a_list() -> str:
    """Signed and otherwise valid, but `scope` is not the space-delimited string Auth0 sends."""
    now = int(time.time())
    claims = Claims(iat=now - 60, exp=now + 3600, scope=[READ, WRITE])
    return jwt.encode(
        claims.model_dump(exclude_none=True), _KEY, algorithm="RS256", headers={"kid": KEY_ID}
    )


def hs256_signed_with_the_public_key() -> str:
    """The classic algorithm-confusion attack: a verifier that lets the token choose the algorithm
    checks an HMAC against the (public) RSA key, which the attacker also has."""
    pem = _KEY.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
    now = int(time.time())
    header = _Header(alg="HS256", kid=KEY_ID).model_dump_json().encode()
    claims = Claims(iat=now, exp=now + 3600).model_dump_json(exclude_none=True).encode()
    # PyJWT refuses a PEM as an HMAC secret - its own guard against this attack - so the
    # signature is computed by hand.
    signing_input = base64url_encode(header) + b"." + base64url_encode(claims)
    signature = hmac.new(pem, signing_input, hashlib.sha256).digest()
    return (signing_input + b"." + base64url_encode(signature)).decode()


def unsigned() -> str:
    """`alg: none` - a token with no signature at all."""
    now = int(time.time())
    header = _Header(alg="none", kid=KEY_ID).model_dump_json().encode()
    claims = Claims(iat=now, exp=now + 3600).model_dump_json(exclude_none=True).encode()
    return (base64url_encode(header) + b"." + base64url_encode(claims) + b".").decode()


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}
