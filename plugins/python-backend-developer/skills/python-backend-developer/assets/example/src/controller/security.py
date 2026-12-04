"""Authentication and authorization, as FastAPI security dependencies.

A route is protected by declaring the scopes it needs:

    @router.post("", dependencies=[Security(authenticated, scopes=["invoices:write"])])

or, when the handler wants to know who is calling, by taking the principal as a parameter:

    async def create(caller: Annotated[Principal, Security(authenticated, scopes=[...])]) -> ...

`Security` rather than `Depends` because it carries the scopes into both the check below and the
OpenAPI document. A route with neither is public - so `test_openapi_contract` fails any `/api`
operation that does not declare a security requirement.

Dependencies run before the request body is validated, so an anonymous caller learns nothing
about the shape of the API from validation errors: it gets a 401 first.
"""

from typing import Annotated, Any

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer, SecurityScopes

from controller.dependencies import TokenVerifierDep
from controller.openapi import problem_response
from error.exceptions import ForbiddenException, UnauthorizedException
from model.domain.principal import Principal

# auto_error=False: a missing or non-Bearer Authorization header comes back as None, so the 401 is
# raised below as a problem - FastAPI's own would be `{"detail": "Not authenticated"}`.
bearer = HTTPBearer(
    scheme_name="auth0",
    bearerFormat="JWT",
    description="An Auth0 access token issued for this API's audience",
    auto_error=False,
)


async def authenticated(
    security_scopes: SecurityScopes,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    verifier: TokenVerifierDep,
) -> Principal:
    if credentials is None:
        raise UnauthorizedException("A bearer token is required", {"reason": "missing-token"})
    principal = await verifier.verify(credentials.credentials)
    missing = principal.missing(security_scopes.scopes)
    if missing:
        raise ForbiddenException(
            "The bearer token does not grant this operation",
            {"reason": "insufficient-scope", "requiredScopes": missing},
        )
    return principal


AUTH_RESPONSES: dict[int | str, dict[str, Any]] = {
    401: problem_response("No bearer token, or one that is not valid (details.reason)"),
    403: problem_response("The token lacks a required scope (details.requiredScopes)"),
    503: problem_response("Auth0's signing keys could not be fetched"),
}
