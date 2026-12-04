# Reference implementation

A complete, working slice of the architecture the `python-backend-developer` skill describes.
Everything here was run on Python 3.15: `make check` — ruff, `mypy --strict`, **136 tests** (unit +
integration) and both coverage gates — passes; `make run` was started and exercised over HTTP with
its printed token; and the image was built and run read-only, non-root, with every capability
dropped, against Postgres 18. Coverage is 99.8% line+branch, every package at 100% line.

It is the same invoices domain, and the **same HTTP contract**, as the Kotlin `backend-developer`
example: camelCase JSON, `/api/v1/invoices/{id}`, the same page envelope and the same problem
members (`type` is `about:blank` here), and the same Auth0 audience and scopes. The `frontend-developer` skill's generated client works against either.

```sh
make install     # uv sync --locked: creates .venv from uv.lock
make check       # the gate (Docker needed for the integration half)
make test-unit   # no Docker, no network, ~1s
make run         # the service on :8000; Postgres and a gateway stub in containers; prints a token
make image       # the production image
```

Requires uv 0.13 or newer (it provisions Python 3.15) and Docker. Replace the invoice feature with yours, and keep the shapes.

## What each file demonstrates

`src/` is the import root: the layers are top-level packages, each split into subpackages.

| File | Pattern |
| --- | --- |
| `pyproject.toml` | `package = false` (an app, nothing installed), runtime deps vs `dev`, ruff (ANN included), `mypy --strict` + pydantic plugin with `mypy_path = "src"`, pytest-asyncio session loop, coverage with `concurrency = ["greenlet"]` |
| `uv.lock` | Committed. `uv sync --locked` in CI fails if it disagrees with `pyproject.toml` |
| `Makefile` | `export PYTHONPATH := src`; `check`, `test-unit`, `run`, `serve`, `migrate`, `hooks` |
| `alembic.ini`, `src/migrations/env.py` | `script_location` under `src/`; env.py accepts a connection from the tests or builds its own async engine |
| `src/migrations/versions/0001_*`, `0002_*` | Sequential ids, additive and backwards compatible, a partial unique index as a business rule |
| `src/main.py` | `create_app(settings)`: middleware order, handlers, routers, the lifespan that creates `Resources`; `run()` with graceful shutdown |
| `src/config/app.py`, `database.py`, `payment_gateway.py` | One `BaseSettings` per file, each with its own env prefix; no default for anything environment-shaped |
| `src/config/auth.py` | `AUTH0_*`: issuer, the required audience, JWKS url derived from the issuer |
| `src/config/settings.py` | The aggregate: `Settings.load()` reads the environment, tests construct it directly |
| `src/config/logging.py` | Request id on every log line |
| `src/controller/invoice/invoice_controller.py` | Thin async handlers, `{id}` aliased to `invoice_id`, 201 + `Location`, an error response declared per outcome |
| `src/controller/invoice/dependencies.py` | The service built from injected collaborators; `CanRead` / `CanWrite` scope requirements |
| `src/controller/dependencies.py` | **The composition root**: one provider and `Annotated` alias per object; only `resources()` reads `app.state`; the 415 guard |
| `src/controller/security.py` | `authenticated` as a `Security` dependency: missing token → 401, missing scope → 403, scopes in OpenAPI |
| `src/controller/openapi.py` | `problem_response(...)`; problems documented as `application/problem+json`; FastAPI's phantom 422 removed |
| `src/controller/body_limit.py` | 413 as a problem, which FastAPI's own `max_body_size` cannot produce |
| `src/controller/health/health_controller.py` | Liveness that checks nothing; readiness that checks the database |
| `src/error/violations.py` | pydantic errors → `FieldViolation`: JSON Pointer, stable code, no echoed input |
| `src/error/problem.py` | The one place a problem response is built; the safe 5xx detail |
| `src/error/handlers.py` | Every handler, plus the backstop middleware that replaces an `Exception` handler |
| `src/error/request_id.py` | Pure-ASGI middleware: id in a contextvar, the response header and the problem body |
| `src/model/domain/invoice.py`, `page.py`, `principal.py` | Frozen domain models, no aliases, no SQLAlchemy |
| `src/model/api/*` | The wire contract: `ApiModel` (camelCase, ignore unknown, frozen), requests, responses, problem |
| `src/error/exceptions.py` | `BusinessException` (400) + 404/409/422 subclasses, `SystemException` (5xx), and the typed `Details` mapping — "scalars only" as a mypy error |
| `src/service/invoice/invoice_service.py` | Rules, the lost-race 409, `reason` keys in details. **Not** a model for outbound side effects: `pay` charges before its version check and sends no idempotency key - follow `references/persistence.md` ("Outbound side effects") instead |
| `src/service/auth/jwks_client.py` | Auth0's key set over async httpx: lazy, cached, refresh on an unknown `kid` at most once a minute, one fetch for concurrent callers, 503 on failure |
| `src/service/auth/token_verifier.py` | RS256 pinned; signature, issuer, audience, expiry; claims through pydantic; the caller learns only `token-expired` or `invalid-token` |
| `src/service/payment_gateway/payment_gateway_client.py` | httpx with explicit timeouts; every upstream failure → `SystemException(503)` |
| `src/repository/invoice/invoice_entity.py` | Explicit column names, enum stored by name, constraints declared to match the migration |
| `src/repository/invoice/invoice_repository.py` | Returns domain models only; flushes so failures surface in the service; optimistic lock as one `UPDATE … RETURNING` |
| `src/repository/database/unit_of_work.py` | The service owns commit, without importing SQLAlchemy; `release()` before a slow upstream call |
| `src/repository/database/engine.py`, `base.py`, `errors.py` | Engine and sessions; naming convention; persistence errors in the repository's own words |
| `tests/support/containers.py` | Postgres 18 and WireMock via testcontainers, random ports |
| `tests/support/wiremock.py` | A typed (pydantic) client for WireMock's admin API |
| `tests/support/settings.py` | The test configuration, never read from the environment |
| `tests/support/tokens.py` | Real RS256 tokens, the matching key set, and hostile ones (`alg: none`, HS256 with the public key) |
| `tests/support/auth0.py` | `FakeAuth0`: the key set over an `httpx.MockTransport`, counting fetches, failing on demand |
| `tests/support/failures.py` | Endpoints that fail on purpose, mounted only on test apps |
| `tests/conftest.py` | The offline app (no DB): `clock` and `token_verifier` swapped through `dependency_overrides`; authenticated and anonymous clients |
| `tests/integration/conftest.py` | One container pair per session, real migrations, truncate + WireMock reset per test |
| `tests/unit/error/test_error_contract.py` | **One real request per error shape**, asserting pointers, codes and non-leakage |
| `tests/unit/controller/test_security.py` | 401 for no token and nine refused tokens, `WWW-Authenticate`, 403 with `requiredScopes`, auth before validation, public probes, Auth0 down → 503 |
| `tests/unit/service/auth/test_jwks_client.py` | Laziness, caching, coalescing, the refresh limit, failures not cached, unusable keys skipped |
| `tests/integration/test_security.py` | The key set fetched over HTTP from WireMock; a refused write changes nothing |
| `tests/integration/test_persistence.py` | `alembic check`, DB constraints, the lost race, the lost update |
| `tests/unit/controller/test_openapi_contract.py` | Exports `contracts/api.yaml`; fails if an endpoint lacks its error responses, or an `/api` route lacks a security requirement |
| `Dockerfile`, `.dockerignore` | Multi-stage, `python:3.15-slim-trixie`, `uv sync --locked --no-dev`, bytecode precompiled, uid 10001, an allow-list context. 72 MB compressed |
| `scripts/dev.py` | Local run: the tests' containers, migrations, uvicorn with reload |
| `scripts/coverage_gate.py` | The per-package coverage floor |

## Findings baked into this code

Each cost real time while getting the suite green, and each is a line you would otherwise get wrong.

**An `Exception` handler is installed outside your middleware.** Starlette moves a handler for
`Exception` (or 500) into `ServerErrorMiddleware`, the outermost layer. The response then has no
`X-Request-Id`, the request-id contextvar has already been reset, and Starlette re-raises after
responding, so the server logs the traceback twice. The backstop is a pure-ASGI middleware inside
`RequestIdMiddleware` instead. Swapping their order fails a test (verified).

**`BaseHTTPMiddleware` breaks contextvars.** It runs the endpoint in a separate task, so a request
id set there is invisible inside the handler and in its log lines. Write pure ASGI middleware.

**FastAPI's `max_body_size` overwrites your 413.** Starlette installs it outside every user
middleware, and when it trips it replaces the application's response with plain-text "Content Too
Large" — no problem+json, no request id. `src/controller/body_limit.py` raises an `HTTPException`
from inside the body read instead, for both declared and chunked bodies. Switching back fails a
test (verified).

**FastAPI documents every validation failure as a 422 `HTTPValidationError`**, and documents
extra responses under `application/json` even when you send `application/problem+json`. A
generated client believes both. `src/controller/openapi.py` corrects the document.

**pydantic's type-error messages quote the input.** `uuid_parsing` says "found `n` at 1". Codes
ending in `_parsing`/`_type` get a rewritten message ("must be a valid UUID"); constraint messages
quote only the limit and pass through. Passing pydantic's text through fails three tests (verified).

**Coverage under-reports async SQLAlchemy.** Its asyncio layer runs on greenlets, and without
`concurrency = ["greenlet", "thread"]` coverage reports every line after an awaited query as
never executed. The first run here showed 78% for modules that were fully exercised.

**The identity map is weak.** A repository that returns pydantic models drops its reference to
the entity, so the next `session.get` re-reads the row rather than returning the cached object.
That makes "load, compare version, flush" racy in ways that are hard to test. Optimistic locking
is one `UPDATE … WHERE version = :read … RETURNING` instead: atomic, one branch, no window.
Removing the version condition fails two tests (verified).

**`alembic check` is the Python `ddl-auto: validate`.** It autogenerates against the migrated
schema and fails on any difference. It needs every entity module imported in `env.py`, the
constraint naming convention on the metadata, and partial indexes declared on the model with the
same `postgresql_where`. Removing the index from the entity fails it (verified).

**An alias generator needs `validate_by_name`** to construct a model by its Python field names.
Without it, `ChargeRequest(invoice_id=...)` fails at runtime; the backstop turned it into a clean
500, which is how it was found. mypy's pydantic plugin flags the response side
(`warn_required_dynamic_aliases`).

**FastAPI 0.165's telemetry is broken against opentelemetry-api 1.46** (`get_logger()` signature
change): every request fails with a `TypeError` inside FastAPI. `[tool.uv] constraint-dependencies`
pins `<1.46` until FastAPI catches up; the error-contract tests fail on the first request if the
pin is removed too early.

**testcontainers on Docker Desktop for macOS** needs
`TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE=/var/run/docker.sock`. The reaper bind-mounts the client's
socket path (`~/.docker/run/docker.sock`), which does not exist inside the VM. `tests/conftest.py`
sets it with `setdefault` before testcontainers is imported — it reads its configuration at
import time.

**Starlette's 405 `Allow` lists one route's methods,** not every method on the path, when two
routes share a path (`GET` and `POST /invoices`). The test pins the actual behaviour.

**`HTTPStatus(422).phrase` is "Unprocessable Content"** (RFC 9110), where Spring says
"Unprocessable Entity". `title` is for people; clients branch on `status` and `details.reason`.

**Alembic warns without `path_separator = os`,** and `filterwarnings = error` turns that into a
failed session fixture.

**PyJWT raises two unrelated exceptions for a bad key.** `PyJWK(...)` raises `PyJWKError` for some
problems and `InvalidKeyError` (not a subclass) for others, such as a short modulus. Catching only
the first meant one malformed key in Auth0's set would have made every request a 500. A test with
a broken key found it.

**`uvicorn[standard]` is mostly dev weight.** It adds watchfiles, websockets, pyyaml and
python-dotenv to the image. `uvicorn` + `uvloop` + `httptools` gives the same server, and
`watchfiles` moves to the dev group for `--reload`.

**Docker Desktop's proxy can refuse ghcr.io** while Docker Hub works, so `FROM
ghcr.io/astral-sh/uv` fails with a 403 on the token request. Anonymous access works from inside the
VM, so it is policy, not credentials. `make image UV_IMAGE=astral/uv:0.13` builds from the same image
on Docker Hub.

**On Python 3.14+, ruff formats `except (A, B):` as `except A, B:`** (PEP 758). Both are valid;
don't fight the formatter.

## Not included

Kubernetes manifests and a release workflow that pushes and scans the image; CI only builds it.
