# python-backend-developer

Builds async Python + FastAPI backends with one predictable shape. The Python counterpart of
[`backend-developer`](../backend-developer) (Kotlin): same layering ideas, same exception
concept, and the same HTTP contract, so one frontend works against either.

Targets **FastAPI 0.165, pydantic 2, SQLAlchemy 2.1 (asyncio) + asyncpg, Alembic, httpx**,
**Python 3.15**, managed with **uv**, shipped as a slim non-root image. Auth0 tokens validated
with PyJWT.

The opinionated parts:

- **uv only.** `pyproject.toml` + committed `uv.lock`, a project `.venv`, every command
  through `uv run`. No pip, no `requirements.txt`.
- **A fixed layout**: `src/` holds the layers directly — `controller`, `model`, `service`,
  `repository` — beside `config/` (one settings file per concern) and `error/` (every error
  concern), each layer split into subpackages per feature (`controller/invoice/`,
  `service/payment_gateway/`, `model/domain/` vs `model/api/`); `tests/` mirrors it.
  SQLAlchemy is imported only in `repository/`, which returns pydantic domain models — an entity
  never leaves it.
- **FastAPI dependency injection everywhere.** One provider and `Annotated` alias per object in a
  composition root; services get their collaborators injected and never build them; tests swap
  one object with `dependency_overrides`.
- **Auth0, as in the Kotlin skill.** Every `/api` route declares `Security(authenticated,
  scopes=[...])`; RS256 pinned, issuer, audience and expiry checked; the key set fetched async,
  cached and refreshed on rotation without letting forged `kid`s hammer Auth0; 401/403 are
  problems with a `WWW-Authenticate` challenge. Tested with real signed tokens, never a stub.
- **Async everywhere, typed everywhere.** Async endpoints and libraries; every function annotated
  (ruff `ANN`) and checked by `mypy --strict` with the pydantic plugin. Pydantic for every
  shape; no `dict[str, Any]` across a boundary.
- **The Kotlin skill's exception concept.** `BusinessException` (400) with `NotFound` (404),
  `Duplicate` (409), `UnprocessableEntity` (422), and `SystemException` (5xx), each taking a
  message and a details mapping — typed so mypy rejects anything but scalars. One set of handlers
  renders **RFC 9457 problem+json** with a traceId and a JSON Pointer per field, and a backstop
  middleware catches the rest (an `Exception` handler would run outside the request-id
  middleware).
- **pydantic-settings, one file per concern**, each with its own env prefix; nothing
  environment-shaped has a default. Tests build their own `Settings` and need no variables.
- **A database only when the service owns data.** Without one, there is no `repository/`, no
  migrations and no Postgres container, and the rest of the skill is unchanged. With one,
  **Alembic owns the schema**, and `alembic check` in the test suite is the schema validation.
- **Tests and gates are not optional.** Unit tests need nothing installed; integration tests need
  only Docker: testcontainers Postgres and a WireMock container for every outbound HTTP call.
  90% overall coverage plus 80% per package. One command: `make check`.
- **A lean, hardened image.** Multi-stage on `python:3.15-slim-trixie`: `uv sync --locked
  --no-dev`, bytecode precompiled, uid 10001, read-only root filesystem, graceful SIGTERM. 72 MB
  compressed.

## Skills

| Skill | Triggers on |
| --- | --- |
| `python-backend-developer` | "build a FastAPI service", "add an endpoint/router/repository", "add an Alembic migration", "return a problem detail", "add pydantic settings", "protect an endpoint", "validate Auth0 tokens", "write a Dockerfile", "set up testcontainers", "mock an HTTP API with WireMock", "set up uv", Python API scaffolding |

The skill body is a lean workflow; the detail lives in `references/` (structure, errors,
persistence, without-database, api, auth, configuration, testing, tooling, container), with a **complete verified
reference service** in `assets/example/` — 136 tests, `make check` green, run locally against
containers, and its image run hardened against Postgres. Its
README maps every file to its pattern and lists the traps found while getting it green.

Not yet covered: Kubernetes manifests and an image release/scan workflow.

## Install

```
/plugin marketplace add valyalkin/skills
/plugin install python-backend-developer@alex-skills
```
