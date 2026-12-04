"""Settings for validating Auth0 access tokens."""

from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict


class AuthSettings(BaseSettings):
    """`AUTH0_*` environment variables.

    `issuer` is compared with the token's `iss` exactly. Auth0's ends in a slash, and pydantic
    adds one to a bare host, so `https://tenant.eu.auth0.com` and `.../` both match.

    `audience` is the API identifier configured in Auth0 for this service. It is required: a
    token the tenant issued for any other API must not be accepted here.
    """

    model_config = SettingsConfigDict(env_prefix="AUTH0_", frozen=True, extra="ignore")

    issuer: HttpUrl
    audience: str = Field(min_length=1)
    # Derived from the issuer when unset - Auth0 always serves it there. Set for tests.
    jwks_url: HttpUrl | None = None
    # Clock skew tolerated on `exp`, `nbf` and `iat`.
    leeway_seconds: int = Field(default=30, ge=0, le=300)
    # A token signed by a key we have not seen triggers a re-fetch (Auth0 rotated its keys), but
    # at most this often - otherwise tokens with made-up `kid`s would let anyone hammer Auth0.
    jwks_min_refresh_seconds: float = Field(default=60.0, ge=0)
    connect_timeout: float = Field(default=2.0, gt=0)
    read_timeout: float = Field(default=5.0, gt=0)

    @property
    def jwks_endpoint(self) -> str:
        if self.jwks_url is not None:
            return str(self.jwks_url)
        return f"{self.issuer}.well-known/jwks.json"
