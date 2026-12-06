# Testing

Two layers, both mandatory, separated by directory. Under `tests/unit/` the tree mirrors `src/`
(`tests/unit/service/invoice/`, `tests/unit/error/`).


| Layer | Where | Needs | Covers |
| --- | --- | --- | --- |
| Unit | `tests/unit/` | nothing | services, mappings, violations, settings, **the whole error contract**, the OpenAPI contract |
| Integration | `tests/integration/` | Docker | endpoints against real Postgres, upstream calls against WireMock, schema, races |

```sh
make test-unit                   # uv run pytest -m "not integration" --no-cov   (~1s)
make test                        # everything + coverage + per-package gate
```

Integration tests are marked automatically (a `pytest_collection_modifyitems` hook in
`tests/conftest.py` marks everything under `tests/integration/`), and their container fixtures
are only instantiated when an integration test asks for them — a unit run never touches Docker.

## pytest setup

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
asyncio_default_fixture_loop_scope = "session"
asyncio_default_test_loop_scope = "session"
filterwarnings = ["error", ...]
```

One event loop for the session: the engine, the app and the containers are session-scoped, and
an asyncpg connection belongs to the loop that opened it. Warnings are errors; each ignore names
the third-party module it is for.

## Unit tests

The service takes a `UnitOfWork`, a client and a `Clock`, so it needs no app and no database:

```python
class Fixture:
    def __init__(self) -> None:
        self.invoices = create_autospec(InvoiceRepository, instance=True)
        self.uow = Mock(spec=UnitOfWork)
        self.uow.invoices = self.invoices
        self.uow.commit = AsyncMock()
        self.uow.release = AsyncMock()
        self.gateway = create_autospec(PaymentGatewayClient, instance=True)
        self.service = InvoiceService(self.uow, self.gateway, FixedClock())

async def test_pay_refuses_a_paid_invoice_without_charging(f: Fixture) -> None:
    f.invoices.get.return_value = invoice(InvoiceStatus.PAID)

    with pytest.raises(UnprocessableEntityException) as raised:
        await f.service.pay(INVOICE_ID)

    assert raised.value.details["reason"] == "not-payable"
    f.gateway.charge.assert_not_awaited()
    f.uow.commit.assert_not_awaited()
```

- `create_autospec(..., instance=True)` makes async methods `AsyncMock`s and rejects calls with
  the wrong signature — a plain `Mock` would accept anything.
- **Assert the details map**, not only the type; it is what a client branches on.
- `assert_not_awaited()` is as valuable as the happy path.
- Inject the clock; never assert "roughly now".
- Plain `assert`. No assertion library.

### The error contract runs as unit tests

`tests/conftest.py` provides `offline_app`: the real `create_app(make_settings())` plus the
`tests/support/failures.py` routes, with lifespan run by `asgi_lifespan.LifespanManager`, and an
`httpx.AsyncClient(transport=ASGITransport(app=...))`. Two dependencies are overridden, and
nothing else: `clock` (a `FixedClock`) and `token_verifier` (the real verifier, its key set served
by `FakeAuth0`'s MockTransport). `offline_client` sends a token with every scope;
`anonymous_client` sends none, for the authentication tests. Every path that fails before touching
Postgres — validation, routing, 405/413/415, the handlers, the backstop, readiness against an
unreachable database — is tested there, in milliseconds. `raise_app_exceptions` stays on, so
anything escaping the backstop fails the test.

### Swapping a dependency

Every seam is a FastAPI provider, so a test replaces exactly one object and leaves the rest real:

```python
app.dependency_overrides[clock] = FixedClock
app.dependency_overrides[token_verifier] = lambda: verifier   # built once, reused per request
```

Never monkeypatch a module attribute, and never add a `create_app` parameter per seam.

### Authentication is tested with real tokens

`tests/support/tokens.py` signs real RS256 tokens with a key generated per session, and builds
hostile ones (`alg: none`, HS256 signed with the public key, wrong audience, a stranger's key).
The production verifier checks them. See `auth.md` for what `test_security.py` and
`test_jwks_client.py` cover.

## Integration tests

```python
@pytest.fixture(scope="session")
def postgres_container() -> Iterator[PostgresContainer]:
    with containers.postgres() as container:        # postgres:18-alpine, driver="asyncpg"
        yield container

@pytest.fixture(scope="session")
async def app(postgres_container, wiremock) -> AsyncIterator[FastAPI]:
    settings = make_settings(database_url=..., gateway_url=wiremock.base_url,
                             jwks_url=f"{wiremock.base_url}{tokens.JWKS_PATH}")
    app = create_app(settings)
    app.dependency_overrides[clock] = FixedClock     # one seam, swapped through DI
    async with LifespanManager(app):
        await migrations.upgrade(engine_of(app))     # the real Alembic migrations
        yield app

@pytest.fixture(autouse=True)
async def clean_state(engine, wiremock) -> None:
    async with engine.begin() as connection:
        await connection.execute(text("TRUNCATE invoices"))
    await wiremock.reset()
    await wiremock.stub(RequestPattern(method="GET", url_path=tokens.JWKS_PATH),
                        ResponseDefinition(body=tokens.key_set().model_dump_json(exclude_none=True)))
```

The integration `client` sends a token with every scope, as the frontend's server-side calls
would; tests of refusals pass their own `Authorization` header.

- **One Postgres and one WireMock per session**, on random host ports. Never per test.
- **Truncate and reset before each test.** No test depends on another's leftovers.
- Requests go through `httpx.ASGITransport` — the full middleware stack, no socket.
- Assert against the database directly where it matters (`status_in_db`), not only the response.

### WireMock for every outbound HTTP call

Mock at the **network**, not by replacing the client class: URL building, serialisation,
timeouts and error mapping are then under test too. `tests/support/wiremock.py` is a typed
pydantic client for the admin API:

```python
await wiremock.stub(
    RequestPattern(method="POST", url_path="/charges"),
    ResponseDefinition(json_body={"chargeId": "ch_123"}),
)
(charge,) = await wiremock.find(CHARGES)
assert json.loads(charge.body) == {"invoiceId": ..., "amountCents": 2500}
```

Cover each upstream failure: an error status, `fixed_delay_milliseconds` beyond the read timeout,
`Fault.CONNECTION_RESET_BY_PEER`, and a 200 with an unexpected body. Each must be a 503 problem
with no details. A read-only call must leave the data unchanged. For a call with a side effect,
a definite refusal (a 4xx) moves the resource back or to a failed state. An ambiguous failure
(timeout, reset, 5xx, unreadable 200) leaves it **in progress**, because the upstream may have
acted (see `persistence.md`, "Outbound side effects").

### Side effects happen once

Every outbound call with a side effect gets these integration tests. Each one asserts
`len(await wiremock.find(...)) == 1` and that every request carried the same idempotency key:

- **Concurrent duplicates.** Fire the same operation twice with `asyncio.gather`, with a
  `fixed_delay_milliseconds` on the stub so the two overlap. One upstream call goes out; the
  other request gets 409 (or the winner's result).
- **A racing conflicting operation.** Run the operation alongside the one that conflicts with
  it (pay with cancel). Whichever loses fails before calling out, and no side effect lands on
  a removed or changed resource.
- **The call succeeds, the local write fails.** Stub success, make the confirm step fail (an
  `app.dependency_overrides` seam or a concurrent version bump), then retry. The retry sends the
  **same** idempotency key, and the resource never goes back to a state that allows a fresh call.

### Docker Desktop on macOS

`tests/conftest.py` does `os.environ.setdefault("TESTCONTAINERS_DOCKER_SOCKET_OVERRIDE",
"/var/run/docker.sock")` before testcontainers is imported. The reaper bind-mounts the client's
socket path, which on Docker Desktop is `~/.docker/run/docker.sock` and does not exist inside the
VM. The VM path is right for Docker Desktop, Colima and Linux CI.

## What the tests must cover

| Test | Asserts |
| --- | --- |
| `unit/service/<feature>/test_<feature>_service.py` | each rule, each refusal's details, what was *not* called |
| `unit/error/test_error_contract.py` | one request per error shape: status, `type: about:blank`, traceId = header, pointers, codes, no leaks |
| `unit/controller/test_openapi_contract.py` | exports `contracts/api.yaml`; error responses declared |
| `unit/config/test_settings.py` | prefixes bind; missing/invalid values fail naming the field |
| `integration/test_<thing>_api.py` | happy paths, persistence, the business 4xx, every upstream failure |
| `integration/test_persistence.py` | `alembic check`, DB constraints, the lost race, the lost update |

## Coverage

```toml
[tool.coverage.run]
branch = true
concurrency = ["greenlet", "thread"]     # SQLAlchemy asyncio runs on greenlets
[tool.coverage.report]
fail_under = 90
```

plus `scripts/coverage_gate.py`: **every package at least 80% line**. One global number hides a
new module at zero behind a well-tested neighbour.

Without `concurrency = ["greenlet", ...]` coverage stops tracing at the first greenlet switch and
reports every line after an awaited query as missed.

The only omissions are `main.py` (the uvicorn call) and `migrations/` (exercised by every
integration test). The numbers are a floor, not a target; a test that asserts nothing counts the
same as one that pins behaviour. If a branch is unreachable, delete it.

## Does the test actually hold?

After writing a test for a subtle rule, **break the production code and watch it go red**. In the
example, each of these was verified that way: dropping the partial index from the entity
(`alembic check` fails), dropping the version condition from the UPDATE (two tests fail),
registering the request-id middleware inside the backstop, passing pydantic's type-error message
through, and switching to FastAPI's `max_body_size`.

## What not to test

That FastAPI routes or pydantic validates; field-copying mappings beyond one round trip; log
lines; framework message text that changes between versions.
