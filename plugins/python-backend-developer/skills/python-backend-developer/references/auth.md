# Auth0 as an OAuth2 resource server

Working code: `../assets/example/src/config/auth.py`, `src/service/auth/`,
`src/controller/security.py`, and the tests in `tests/unit/controller/test_security.py`.

The frontend owns the user session (see the `frontend-developer` skill: the Auth0 session lives in
a server-side cookie and the browser never holds a token). **This service validates a bearer token
on every protected request and trusts nothing else** — no session, no cookie, no header a caller
could set. It is the same contract as the Kotlin `backend-developer` skill: same claims, same
scopes, same 401/403 problems.

## Configuration

```python
class AuthSettings(BaseSettings):                 # config/auth.py, AUTH0_*
    issuer: HttpUrl                               # https://tenant.eu.auth0.com/
    audience: str                                 # the API identifier in Auth0 - required
    jwks_url: HttpUrl | None = None               # derived from the issuer when unset
    leeway_seconds: int = 30
    jwks_min_refresh_seconds: float = 60.0
    connect_timeout: float = 2.0
    read_timeout: float = 5.0
```

`issuer` is compared with `iss` exactly. Auth0's ends in `/`, and pydantic adds one to a bare
host, so both spellings work. `audience` has no default: without it the service would accept any
token the tenant issued for any other API.

## Verification: `service/auth/`

Auth0's key set is an outbound dependency like the payment gateway, so it lives in `service/`:

- **`jwks_client.py` — `JwksClient`.** Fetches the key set with the process's `httpx.AsyncClient`
  (its own pool and timeouts). Do not use PyJWT's `PyJWKClient`: it fetches with `urllib`, a
  blocking call on the event loop.
  - **Lazy:** nothing is fetched at startup, so the service boots while Auth0 is down.
  - **Cached** for the life of the process.
  - **Rotation without amplification:** an unknown `kid` re-fetches the set (Auth0 rotated its
    keys), at most once per `jwks_min_refresh_seconds`, and concurrent requests share one fetch
    behind an `asyncio.Lock`. Without both, tokens with invented `kid`s turn into calls to Auth0.
  - **A failed fetch is a 503 `SystemException`, never a 401.** The caller's token may be fine;
    blaming it sends them round a login loop. The failure is not cached, so recovery needs no
    restart.
  - **Unusable keys are skipped.** Keys that are not RSA, or are marked `use: enc`, are ignored.
    So is a key PyJWT cannot read, which raises `InvalidKeyError` as well as `PyJWKError`: catch
    both, or one bad key in the set breaks verification for all of them.
- **`token_verifier.py` — `TokenVerifier.verify(token) -> Principal`.**
  - **The algorithm is pinned to RS256**, in the header check and in `algorithms=`. Otherwise
    `alg: none`, or an HS256 token signed with the *public* key, gets in.
  - **Issuer, audience, `exp`/`nbf`/`iat`** are checked with `leeway`, and `exp`, `iat`, `iss`,
    `aud` and `sub` are all required.
  - **Claims are read through a pydantic model.** `scope` is the space-delimited string Auth0
    sends; any other shape is refused.
  - **The client learns only whether to refresh:** `details.reason` is `token-expired` or
    `invalid-token`. Which check failed is logged at INFO, never returned.

`Principal(subject, scopes)` is in `model/domain/principal.py`.

## Authorization: `Security` dependencies

```python
# controller/security.py
bearer = HTTPBearer(scheme_name="auth0", bearerFormat="JWT", auto_error=False)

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
        raise ForbiddenException("The bearer token does not grant this operation",
                                 {"reason": "insufficient-scope", "requiredScopes": missing})
    return principal

# controller/invoice/dependencies.py
CanRead = Security(authenticated, scopes=["invoices:read"])
CanWrite = Security(authenticated, scopes=["invoices:write"])

@router.post("", dependencies=[CanWrite, Depends(require_json)])
```

- **`Security`, not `Depends`:** it passes the scopes to the check *and* writes them into the
  OpenAPI security requirement, so the generated contract says which scope each operation needs.
- **`auto_error=False`.** FastAPI's own 401 is `{"detail": "Not authenticated"}`. A missing
  header, or a scheme other than Bearer, comes back as `None` and is raised here as a problem.
- **Order matters, and FastAPI makes it dependable.** Route-level `dependencies` run before the
  handler's parameters are resolved, and dependencies before the body is validated. So:
  - authentication comes before the 415 check;
  - neither opens a database session;
  - an anonymous caller gets a 401, never a 400 that describes the API's shape.
- **A handler that needs the caller** takes it as a parameter:
  `caller: Annotated[Principal, CanWrite]`.
- **Authorization sits on the route, not the service.** This differs from the Kotlin skill, which
  uses `@PreAuthorize` on service methods. In FastAPI the dependency graph *is* the entry point,
  and a scope check there is visible in OpenAPI and tested by the contract. If a second entry point
  appears (a queue consumer, a job), pass the `Principal` into the service and check there.
- **Public paths are opt-out by omission:** `/health/*`, `/openapi.json`, `/docs`. Since
  forgetting `Security` makes a route public, `test_openapi_contract.py` fails any `/api`
  operation without a security requirement and its 401/403 responses.

## 401 and 403 are problems too

`UnauthorizedException` (401) and `ForbiddenException` (403) are `BusinessException` subclasses,
so they go through the same handler and carry the same `traceId` and `X-Request-Id`. Every
middleware wraps the dependencies, so a rejected request is as traceable as any other. That is the
trap the Kotlin service has to work around with filter ordering.

A dedicated handler for `UnauthorizedException` adds the challenge RFC 9110 requires on a 401:

- `WWW-Authenticate: Bearer` when no token was presented;
- `WWW-Authenticate: Bearer error="invalid_token"` (RFC 6750) when one was presented and refused.

A 403 has no challenge: re-authenticating would not help.

## Testing

**Real signed tokens, the real verifier** (`tests/support/tokens.py`):
- An RSA key generated per test session.
- `token(scopes=, audience=, issuer=, subject=, expires_in=, kid=, signed_by_a_stranger=)`.
- Hostile tokens: `hs256_signed_with_the_public_key()`, `unsigned()` (`alg: none`) and
  `scope_as_a_list()`.

How the key set reaches the verifier:
- **Unit tests:** `tests/support/auth0.py` (`FakeAuth0`) serves it to the production `JwksClient`
  through an `httpx.MockTransport`. `offline_app` installs that verifier with
  `app.dependency_overrides[token_verifier]`, and it also counts fetches and can be made to fail.
- **Integration tests:** WireMock serves it at `AUTH0_JWKS_URL`.

Replacing the verifier with a stub proves only that the stub works: it would pass with the
audience check deleted. In the example, switching off the audience check, the issuer check, the
algorithm pin, the scope check, the refresh limit or the `WWW-Authenticate` handler each fails a
test (verified).

`test_security.py` covers:
- **401:** no token, another scheme, and nine refused token shapes.
- **Expiry:** an expired token gets `token-expired`.
- **Order:** authentication runs before validation and before the content-type check.
- **403:** a missing scope gets `insufficient-scope` with `requiredScopes`.
- **Public paths** answer without a token.
- **Auth0 unreachable** is a 503.

`test_jwks_client.py` covers laziness, caching, coalescing, the refresh limit, failures, and
skipped keys.

`make run` without `AUTH0_ISSUER` serves a local key set from WireMock and prints a token for it.
Never point a test at a tenant that holds real users.
