# A service without a database

Not every service owns data. A gateway in front of other APIs, an aggregator, a webhook receiver,
or a stateless calculation needs no persistence. **Don't add a database because the example has
one.** Add Postgres the day the service has something of its own to remember, starting with the
first migration.

Everything else in the skill stays: the layout, uv, async, typing, dependency injection, Auth0,
the error contract, pydantic-settings, the test layers, the coverage gates and the image.

## What to leave out

Starting from `assets/example/`, delete or skip:

| Where | What |
| --- | --- |
| `pyproject.toml` | `sqlalchemy[asyncio]`, `asyncpg`, `alembic`; `testcontainers[postgres]` becomes `testcontainers`; coverage `concurrency = ["greenlet", "thread"]` (the greenlets are SQLAlchemy's); `"repository"` and `"migrations"` in ruff's `known-first-party`; the `src/migrations/*` coverage omit |
| `src/` | `repository/`, `migrations/`, `config/database.py`, and the `database` field of `Settings` |
| `src/controller/dependencies.py` | `database`, `unit_of_work` and their aliases; `database` on `Resources` |
| `src/main.py` | `Database(...)` and `database.dispose()` in the lifespan |
| `src/controller/health/health_controller.py` | The database ping in `ready()` (see readiness below) |
| `src/service/invoice/`, `src/controller/invoice/` | The example's feature is database-backed; yours replaces it, built on injected clients |
| `src/error/handlers.py` | The `StaleRecordError` and `DuplicateRecordError` handlers and their import. **Easy to miss:** it is shared error code, not part of any feature, yet it imports `repository.database.errors` |
| `src/model/domain/page.py` | Unless an upstream API pages its results to you |
| Root | `alembic.ini`, `make migrate`, and `!alembic.ini` in `.dockerignore` |
| `Dockerfile` | `COPY alembic.ini ./` |
| `scripts/dev.py` | The Postgres container, `DATABASE_URL` and `command.upgrade(...)` |
| `tests/support/` | `migrations.py`, `containers.postgres()`, the database URL in `make_settings` |
| `tests/integration/` | `test_persistence.py`; in `conftest.py` the Postgres fixture, the migration step and the `TRUNCATE` |

Then run `make check`. mypy names anything that still imports what is gone. Deleting
`repository/`, `migrations/` and `config/database.py` from the example, it flagged `settings.py`,
`controller/dependencies.py`, `main.py`, `error/handlers.py` and the invoice service (verified).
It does not flag `ready()` while `DatabaseDep` still exists, so change that one by hand.

## What changes

- **Services own no transaction.** Their collaborators are clients, injected the same way:
  `def quote_service(pricing: PricingClientDep, clock: ClockDep) -> QuoteService`. There is no
  `commit()` and no `release()`.
- **A conflict comes from the business rule, not a constraint.** `DuplicateException` is still
  raised when an upstream reports a duplicate. The 409 for a lost optimistic-lock race goes away
  with the repository errors.
- **Readiness checks the process, not its upstreams.** With no database to ping, `/health/ready`
  answers UP as long as the lifespan has run. Never make readiness call another service's API: if
  that one goes down, every pod of this one leaves the rotation, and the outage cascades.
  Upstream failures surface per request as 503 problems instead.
- **Integration tests need only WireMock:** one container per session, reset before each test,
  every outbound call stubbed, the Auth0 key set included. They are still the layer that proves
  the wiring: settings, the lifespan's clients and real HTTP.
- **The image is smaller and the deployment simpler.** No migration Job, no database Secret, no
  `DATABASE_*` variables.
- **The layer rules still hold.** `repository/` simply does not exist. Don't create an empty one
  "for later", and don't put an in-memory store there: state held in process memory is lost on
  every restart and differs between replicas. If the service needs to remember something, it
  needs a database.

## Adding a database later

Copy `repository/database/`, `config/database.py`, `migrations/` and `alembic.ini` back from the
example, add the dependencies with `uv add`, and restore the providers, the lifespan lines, the
two handlers and the Postgres fixtures. Then follow `persistence.md` from the first migration.
