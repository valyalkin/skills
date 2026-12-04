"""Who is calling, as established by a verified access token."""

from pydantic import BaseModel, ConfigDict


class Principal(BaseModel):
    model_config = ConfigDict(frozen=True)

    # Auth0's `sub`: `auth0|...` for a user, `<client-id>@clients` for a machine-to-machine client.
    subject: str
    scopes: frozenset[str]

    def missing(self, required: list[str]) -> list[str]:
        """The required scopes this principal was not granted, sorted for a stable response."""
        return sorted(set(required) - self.scopes)
