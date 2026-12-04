---
name: python-backend-developer
description: This skill should be used for any backend work on a Python + FastAPI service — when the user asks to "build a FastAPI service", "scaffold a Python backend", "add an endpoint", "add a router", "add a service", "add a repository", "add a SQLAlchemy model", "add an Alembic migration", "handle an error", "return a problem detail", "add pydantic settings", "add a dependency", "protect an endpoint", "validate Auth0 tokens", "require a scope", "write a Dockerfile", "containerize the service", "write an integration test", "set up testcontainers", "mock an HTTP API with WireMock", "set up uv", or to wire async SQLAlchemy, dependency injection, JWT authentication, configuration, ruff, mypy, coverage or CI for a Python API. It fixes the uv/pyproject setup, the package layout, dependency injection, Auth0 resource-server auth, the exception-to-problem+json contract, the persistence and migration rules, the container image, and the mandatory lint/type/test/coverage gates. It is not for Kotlin services — that is `backend-developer` — and not for frontend work, which is `frontend-developer`.
version: 0.1.0
---

# Python Backend Developer (FastAPI)

Build and extend async Python services on **FastAPI**, pydantic v2, pydantic-settings,
**SQLAlchemy 2 (asyncio) + asyncpg**, Alembic, httpx, PyJWT for Auth0 tokens. **Python 3.15**,
managed with **uv**, shipped as a slim non-root image. Tests on pytest with testcontainers
(Postgres) and a WireMock container for outbound HTTP.

The HTTP contract follows the Kotlin `backend-developer` skill's: camelCase JSON, the same paths,
the same page envelope and error members, the same Auth0 audience and scopes. A frontend built with `frontend-developer` works against
either. The frontend is a separate service; this one owns data, rules and the contract.

## Non-negotiables

- **uv, never pip.** `pyproject.toml` declares dependencies, `uv.lock` is committed, and every
  command runs through `uv run` in the project's `.venv`. No `requirements.txt`, no global
  installs, no `pip install`. Add with `uv add <pkg>` / `uv add --dev <pkg>`.
- **`src/` is the code, `tests/` sits beside it and mirrors it.** No package wrapper inside `src/`.
- **Dependency injection through FastAPI, everywhere it reaches.** Every object a handler uses
  comes from a provider (`Depends`/`Security`) with an `Annotated` alias (`UnitOfWorkDep`,
  `ClockDep`). Services take collaborators as constructor arguments and never build their own;
  only `resources()` reads `app.state`. Tests swap one object with `app.dependency_overrides`.
- **Every `/api` route requires an Auth0 token with a scope:** `dependencies=[CanWrite]`, a
  `Security(authenticated, scopes=[...])`. Signature (RS256 only), issuer, **audience** and
  expiry are checked; 401 and 403 are problems like any other error. A route without `Security`
  is public, and the OpenAPI contract test fails on it.
- **Async all the way.** `async def` endpoints, asyncpg, `AsyncSession`, `httpx.AsyncClient`. No
  `requests`, no `psycopg2`, no sync SQLAlchemy session, no blocking call in a handler. A library
  without an async API goes behind `anyio.to_thread.run_sync`, deliberately and visibly.
- **Pydantic for every shape, and every function fully typed.** Parameters and return types on
  every function, tests included (ruff `ANN`), checked by **`mypy --strict`** with the pydantic
  plugin. No `dict[str, Any]` crossing a function boundary — a shape gets a model. The only
  plain dicts are framework-mandated ones (FastAPI's `responses=`, the OpenAPI document), each
  confined to one module.
- **Every error is RFC 9457 `application/problem+json`** with `type: about:blank`, a `traceId`
  equal to the `X-Request-Id` header, and a JSON Pointer per offending field. No FastAPI default
  shape may escape — not `{"detail": ...}`, not a 422 validation list, not a plain-text 413.
- **A 5xx never describes itself.** Fixed safe detail to the client; message, details and
  traceback logged at ERROR against the same traceId.
- **An outbound side effect happens at most once.** A charge, refund, email or remote write is
  **claimed** first: the resource moves to an in-progress state, committed under the optimistic
  lock, before the call. The call carries an **idempotency key** that is stable for the
  operation, and the outcome is **confirmed** afterwards. A version check after the call is
  not enough. It has to survive two concurrent requests, a conflicting operation racing it,
  and a call that succeeds before the local commit fails. See `references/persistence.md`.
- **A database only when the service owns data.** Many services don't: gateways, aggregators,
  webhook receivers. Then there is no `repository/`, no migrations, no Postgres container — see
  `references/without-database.md`. When there is one, **Alembic owns the schema**: never
  `metadata.create_all()`, an applied migration is immutable, and tests run the real migrations
  against real Postgres — never SQLite.
- **Configuration is pydantic-settings, one file per concern** under `config/`, each with its own
  env prefix. Nothing environment-shaped has a default; bad config fails startup, naming the
  variable. Never `os.environ` outside `config/`.
- **Tests ship with the code**, unit *and* integration. Unit tests need nothing installed;
  integration tests need only Docker. Coverage is gated: 90% overall line+branch, plus an 80%
  line floor **per package**.
- **Every change leaves this green:**
  ```sh
  make check        # ruff check + ruff format --check + mypy --strict + pytest + coverage gates
  ```
  Run it before reporting the work finished.

## Where code goes

`src/` is the import root: the layers are top-level packages inside it, with no `src/<service>/`
wrapper, and **each layer is split into subpackages** by feature or concern.

```
src/
  main.py                 create_app(settings) + run()
  config/                 every pydantic-settings class, one file each (app, auth, database, ...)
  controller/
    <feature>/            <feature>_controller.py (router) + dependencies.py
    dependencies.py       the composition root: one provider + Annotated alias per object
    security.py           authenticated (Security): bearer token -> Principal, scope check
    openapi.py            problem_response(...) + corrections to the generated document
  model/
    domain/               frozen domain models, commands, Page[T]
    api/                  ApiModel wire models: requests, responses, ProblemDetail
  service/
    <feature>/            <feature>_service.py
    <upstream>/           <upstream>_client.py + the upstream's wire models
    auth/                 JwksClient (Auth0's keys, cached) + TokenVerifier
    clock.py
  repository/
    <feature>/            <feature>_entity.py + <feature>_repository.py
    database/             engine, unit of work, declarative base, persistence errors
  error/                  exceptions (Business/System), codes, handlers + backstop, problem
                          builder, request id, violations - every error concern in one place
  migrations/             Alembic env.py + versions/
tests/                    mirrors src/: unit/<layer>/<feature>/, integration/, support/
Dockerfile                multi-stage: uv builds the venv, python:3.15-slim-trixie runs it as uid 10001
```

| Package | Rules |
| --- | --- |
| `config/` | The only place the environment is read. One `BaseSettings` per concern per file, each with its own env prefix |
| `controller/<feature>/` | HTTP in/out: map request → command, call, map model → response. No rules, no `try`. Its `dependencies.py` provides the service and the scope requirements |
| `error/` | Every error concern, outside the layers: the exception tree services raise, and the single place an exception becomes a response |
| `model/domain/` | Frozen pydantic. **No aliases, no SQLAlchemy, no HTTP** |
| `model/api/` | camelCase aliases, `extra="ignore"`, frozen; `to_command()` / `from_model()` live here |
| `service/<feature>/` | The rules; owns the transaction (`await uow.commit()`); the only layer that raises `BusinessException` |
| `service/<upstream>/` | One outbound client; every failure becomes a `SystemException` |
| `repository/` | **The only package that imports `sqlalchemy`**; returns domain models, never entities |

Flow: repository (entity → domain model) → service (domain) → controller (domain → `model/api`).
An entity never leaves `repository/`; a request model never reaches `service/`. A file every
feature in a layer shares sits at that layer's root; anything feature-specific goes in the
feature's subpackage from the start. Never `utils/`, `helpers/`, `common/`.

Nothing is installed (`[tool.uv] package = false`); pytest, mypy, alembic, uvicorn and the
Makefile are each pointed at `src/` — see `references/structure.md`.

## The error contract

```json
{
  "type": "about:blank",
  "title": "Unprocessable Content",
  "status": 422,
  "detail": "Invoice 42 is PAID and cannot be paid again",
  "instance": "/api/v1/invoices/42/payment",
  "timestamp": "2026-10-24T09:15:00Z",
  "traceId": "4be0baf6ee174255",
  "details": { "reason": "not-payable", "invoiceId": "42", "status": "PAID" }
}
```

A validation failure carries `errors` instead: `[{"pointer": "#/amountCents", "field":
"amountCents", "code": "GreaterThan", "message": "Input should be greater than 0"}]`.

| Raise | Status | When |
| --- | --- | --- |
| `BusinessException` | 400 | The caller's request is wrong and it is not one of the below |
| `NotFoundException` | 404 | The addressed resource does not exist |
| `DuplicateException` | 409 | The write breaks a uniqueness rule |
| `UnprocessableEntityException` | 422 | Well formed, resource exists, a business rule refuses it |
| `SystemException` | 5xx | This service or a dependency failed; never the caller's fault |

Every exception takes **a message and an optional details mapping**, nothing else:

```python
raise NotFoundException(
    f"Invoice {invoice_id} was not found",
    {"resource": "invoice", "invoiceId": invoice_id},
)
```

The status is a class attribute (`__init_subclass__` rejects a non-4xx), so a raise site cannot
get it wrong. `Details` is `Mapping[str, Scalar | Sequence[Scalar]]`, so **mypy rejects a model
or an entity in the map** — the "scalars only" rule is a type error, not a convention. `type` is
always `about:blank` (RFC 9457's value for "no type of its own"), so **anything a client branches
on goes in `details`**, conventionally `reason`, or in `errors[].code` for a bad field. A 5xx's message and details are logged, never returned.
Chain causes with `raise SystemException(...) from exc`.

Services raise; controllers never catch. A rejected value is never echoed. Unknown request
properties are **ignored**, not rejected, so the client and this service release in either order.

## Workflow: add an endpoint

Steps 1, 2 and 4 apply only to a service with a database; without one, start at 3.

1. **Migration** — `uv run alembic revision --autogenerate --rev-id 000N -m "..."`, then *read and
   edit it*: additive, backwards compatible, constraint names explicit.
2. **Entity** in `repository/<feature>/`: every column named, enum stored by name, constraints and indexes
   declared exactly as the migration creates them.
3. **Domain model** in `model/domain/`: frozen, plus a command model for the input.
4. **Repository** in `repository/<feature>/`: takes and returns domain models, `flush()` after a write, translates
   `IntegrityError` into a repository error.
5. **Service** in `service/<feature>/`: the rules, the right `BusinessException` subclass per refusal, `await
   self._uow.commit()` after writing, `await self._uow.release()` before a slow outbound call.
   An outbound call with a side effect follows the order claim (commit), call with an
   idempotency key, confirm (commit). It never runs as read, call, then version-check.
6. **Wire models** in `model/api/`: `ApiModel`, `Field(...)` constraints and descriptions,
   `to_command()` / `from_model()`.
7. **Providers** in `controller/<feature>/dependencies.py`: the service, built from injected
   collaborators (`UnitOfWorkDep`, a client, `ClockDep`), and `CanRead`/`CanWrite` scope
   requirements.
8. **Router** in `controller/<feature>/`: `async def`, typed return, `status_code=` for non-200,
   `dependencies=[CanWrite, Depends(require_json)]` on writes (`CanRead` on reads), a
   `problem_response(...)` per error outcome.
9. **Tests**: service unit tests with an autospec'd repository (no DB); an integration test per
   outcome through `httpx.ASGITransport` against testcontainers Postgres, every outbound call
   stubbed in WireMock; a 403 case for a token without the scope; a new error shape gets a case
   in the error-contract test. An outbound side effect gets three more: concurrent duplicates,
   a racing conflicting operation, and a failure after the call succeeds. Each one asserts
   WireMock's request count and the idempotency key.
10. `make check`, then commit the regenerated `contracts/api.yaml`.

## Definition of done

- [ ] `make check` green: ruff, `mypy --strict`, all tests, both coverage gates.
- [ ] Every function annotated; no `Any`-typed dict crossing a boundary.
- [ ] Every collaborator injected through a provider; nothing constructs its own or reads `app.state`.
- [ ] Every new `/api` route declares `Security` with its scope; a test shows the 403 without it.
- [ ] Every new error path returns problem+json, names the field, and carries a `reason` when one
      status can mean more than one thing.
- [ ] No `sqlalchemy` import outside `repository/`; no entity outside it; no request model in `service/`.
- [ ] Endpoint documents each error response; `contracts/api.yaml` regenerated and committed.
- [ ] New config is a typed field in the right `config/` file (a new concern gets a new file), validated, no hidden default.
- [ ] Every outbound side effect is claimed before the call, sent with a stable idempotency key,
      and confirmed after it. Tests prove one upstream call under concurrency, under a racing
      conflicting operation, and when the local commit fails after the call.
- [ ] With a database: the migration is additive and `alembic check` (run by the tests) is clean.
- [ ] New dependencies added with `uv add` (runtime vs `--dev` chosen deliberately: dev ones never
      reach the image), and `uv.lock` committed.
- [ ] `make image` builds.

## References

| File | Read it when |
| --- | --- |
| `references/structure.md` | Laying out a project, or unsure where a file belongs |
| `references/errors.md` | Any error path, the handlers, the backstop, the problem contract |
| `references/persistence.md` | Entities, repositories, the unit of work, transactions, Alembic |
| `references/without-database.md` | The service owns no data: what to leave out of the example, and what changes |
| `references/api.md` | Routers, wire models, validation, dependency injection, the OpenAPI contract |
| `references/auth.md` | Auth0 tokens, scopes, 401/403, the key-set cache, testing with signed tokens |
| `references/configuration.md` | pydantic-settings, env prefixes, test configuration, Kubernetes |
| `references/testing.md` | Unit vs integration, testcontainers, WireMock, coverage gates |
| `references/tooling.md` | uv, pyproject, ruff, mypy, Makefile, hooks, CI, local run |
| `references/container.md` | The Dockerfile, keeping the image lean, running it hardened, migrations |

**`assets/example/` is a complete, verified reference service** — 136 tests, `make check` green,
run locally against containers, and its image run read-only and non-root against Postgres. Copy from it rather than reassembling these patterns from prose;
`assets/example/README.md` maps each file to its pattern and lists the traps that cost real time.
