# Persistence and migrations

Only for a service that owns data. If it has nothing of its own to remember, it has no
database: see `without-database.md`.

SQLAlchemy 2 (asyncio) with asyncpg reads and writes; **Alembic owns the schema**. Nothing calls
`metadata.create_all()` — not the app, not the tests. Working code:
`../assets/example/src/repository/` and `../assets/example/src/migrations/`.

## The engine

```python
create_async_engine(
    str(settings.url),                 # postgresql+asyncpg://..., validated in DatabaseSettings
    pool_size=settings.pool_size,
    max_overflow=settings.max_overflow,
    pool_timeout=settings.pool_timeout,
    pool_pre_ping=True,                # a connection Postgres closed becomes a reconnect, not a 500
)
async_sessionmaker(engine, expire_on_commit=False)
```

`expire_on_commit=False` matters under asyncio: an expired attribute reloads lazily, and a lazy
load outside an awaited call is a `MissingGreenlet` error. The `Database` object is created in the
lifespan and disposed at shutdown — never at import time.

## Entities

They live in `repository/` and never leave it.

```python
class InvoiceEntity(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="amount_positive"),
        Index("ux_invoices_customer_amount_pending", "customer_id", "amount_cents",
              unique=True, postgresql_where=text("status = 'PENDING'")),
    )
    id: Mapped[UUID] = mapped_column("id", primary_key=True)
    amount_cents: Mapped[int] = mapped_column("amount_cents", BigInteger, nullable=False)
    status: Mapped[InvoiceStatus] = mapped_column(
        "status", Enum(InvoiceStatus, native_enum=False, length=16, create_constraint=False),
        nullable=False)
    created_at: Mapped[datetime] = mapped_column("created_at", DateTime(timezone=True), nullable=False)
    version: Mapped[int] = mapped_column("version", BigInteger, nullable=False, server_default="0")
```

- **Name every column.** The attribute name is not the schema; a Python rename must not become a
  production schema change.
- **Enums by name, as VARCHAR + CHECK**, never a native Postgres enum (adding a value cannot run
  inside a transaction) and never an ordinal.
- **`DateTime(timezone=True)`** always; domain models use `AwareDatetime`.
- **Declare constraints and indexes exactly as the migration creates them**, with the metadata's
  naming convention (`repository/database/base.py`). That is what makes `alembic check` meaningful.
- No relationships unless something needs them; if one does, load it explicitly
  (`selectinload`) — lazy loading is an error under asyncio.

## Repositories

```python
class InvoiceRepository:
    def __init__(self, session: AsyncSession) -> None: ...
    async def get(self, invoice_id: UUID) -> Invoice | None
    async def exists_pending(self, customer_id: UUID, amount_cents: int) -> bool
    async def list(self, status: InvoiceStatus | None, page: PageRequest) -> Page[Invoice]
    async def add(self, invoice: NewInvoice) -> Invoice
    async def update(self, invoice: Invoice) -> Invoice
    async def delete(self, invoice_id: UUID) -> None
```

- **Domain models in, domain models out.** `Invoice.model_validate(entity)` with
  `from_attributes=True` on the domain model.
- **Flush after every write.** A constraint violation then surfaces inside the service's call,
  where it can still become the right business exception — not at commit.
- **Translate, don't leak.** `IntegrityError` with SQLSTATE `23505` → `DuplicateRecordError(
  constraint_name)`. Any other integrity error (CHECK, NOT NULL) is re-raised: it is a bug, and
  must be a 500, never a 409 a client would act on. A test asserts that.
- No business rules, no commits.

## Unit of work and transactions

```python
class UnitOfWork:
    def __init__(self, session: AsyncSession) -> None:
        self.invoices = InvoiceRepository(session)
    async def commit(self) -> None
    async def release(self) -> None   # end the read transaction, return the connection
```

- `Database.unit_of_work()` opens one session per request (via the `unit_of_work` dependency);
  leaving the block rolls back anything uncommitted. **Nothing commits implicitly.**
- **The service commits.** It owns the boundary as `@Transactional` does in Kotlin, without
  importing SQLAlchemy. Reads never commit.
- **Never hold a transaction across an outbound call.** A slow upstream would otherwise pin a
  pooled connection for its whole duration. `release()` discards unflushed writes, so call it
  before writing. Releasing is about the pool only. It does nothing to stop the call happening
  twice; for that, see the next section.
- Pagination: `PageRequest(page, size)` in, `Page[T]` out, ordered by a unique tie-breaker
  (`created_at DESC, id`) so pages are stable.

## Outbound side effects: claim, call, confirm

An outbound call that changes something outside this service (a charge, an email, a refund, a
message to another service's write API) must happen **at most once per business operation**.
Optimistic locking alone does not give you that. A version check that runs *after* the call only
decides which request gets the 409, and by then the side effect has already happened twice.

Every such operation must be correct in these three scenarios, and each one needs a test:

| Scenario | What must hold |
| --- | --- |
| Two requests for the same operation run at the same time | The upstream sees **one** call. The loser gets 409 (or the winner's result) and causes no side effect |
| The operation races a conflicting one (pay vs. cancel, refund vs. delete) | The side effect never lands on a resource the other operation removed or changed. Whichever loses the claim fails **before** calling out |
| The call succeeds, then the local update or commit fails (stale row, DB blip, pod killed) | A retry does not repeat the side effect, and the record does not stay in a state that invites one |

The required shape:

1. **Claim.** Move the resource into an in-progress state (`PENDING → PAYING`) with the
   one-statement optimistic update, and **commit** that before calling out. Only the request
   whose claim succeeds goes on. A conflicting operation must refuse a resource in the
   in-progress state.
2. **Call with an idempotency key.** Send the upstream a key that is stable for the business
   operation, such as the resource id or a key stored on the row at claim time, never a fresh
   UUID per attempt (the `Idempotency-Key` header, or whatever the upstream's API names it). A
   retry after a crash then returns the original result instead of acting again. If the
   upstream has no idempotency support, write that down in the client's docstring and add a
   reconciliation path (look the operation up by your reference before you retry).
3. **Confirm.** Record the outcome (`PAYING → PAID`, store the upstream's reference) and commit.
   On a definite refusal from the upstream, move the resource back or to a failed state. On an
   ambiguous failure (timeout, 5xx), **leave it in progress**. The retry with the same key
   settles it. Never put it back to the state that allows a fresh call.

`release()` still goes between the claim's commit and the call, so the connection is not held
while waiting on the upstream.

> **The example does not do this yet.** `InvoiceService.pay` in `assets/example` reads, releases,
> charges, then runs the version check, and sends no idempotency key. It shows how to return the
> connection to the pool during the call, and nothing more. Do not copy its ordering. New
> code follows the claim/call/confirm shape above.

## Optimistic locking: one statement

```python
updated = await session.scalar(
    update(InvoiceEntity)
    .where(InvoiceEntity.id == invoice.id, InvoiceEntity.version == invoice.version)
    .values(status=invoice.status, version=InvoiceEntity.version + 1)
    .returning(InvoiceEntity)
    .execution_options(populate_existing=True)
)
if updated is None:
    raise StaleRecordError        # -> 409, "Re-read it and retry"
```

Not `version_id_col` with load-compare-flush: the identity map is weak, the repository keeps no
reference to the entity, so a later `session.get` re-reads and the check-then-write has a window.
One conditional `UPDATE … RETURNING` is atomic, and has one branch to test.

## Races the pre-check cannot win

```python
if await uow.invoices.exists_pending(customer_id, amount):
    raise _pending_exists(command)                    # the good error message
try:
    invoice = await uow.invoices.add(new)             # the partial unique index decides
    await uow.commit()
except DuplicateRecordError as exc:
    raise _pending_exists(command) from exc           # the loser gets the same 409
```

## Migrations

`src/migrations/versions/NNNN_<slug>.py`, created with
`uv run alembic revision --autogenerate --rev-id NNNN -m "..."` and then **read and edited**:
autogenerate misses server defaults on new columns, CHECK constraints and data backfills.

- **Beside the code** (`script_location = %(here)s/src/migrations`, `prepend_sys_path = src`),
  so they ship in the same image.
- **An applied migration is immutable.** Fix forward with a new one.
- **Additive and backwards compatible.** A new column has a default; a rename is add, backfill,
  later drop. The build currently deployed keeps working against the new schema, so "migrate"
  and "deploy" can happen in either order.
- **Run as a separate step** — `uv run alembic upgrade head` in a Kubernetes Job or init
  container, not in the app's startup. Several replicas racing to migrate is a bad morning.
- **Constraints in the database**, not only in pydantic. A CHECK holds whichever application writes.

`env.py` has two entry points: from the CLI it builds an async engine from `DATABASE_URL`
(through `DatabaseSettings`) and uses `asyncio.run`; from tests it is handed a sync connection in
`config.attributes["connection"]` via `AsyncConnection.run_sync`, so it runs on the suite's loop.
Every entity module must be imported there.

## `alembic check` is the schema validation

`tests/integration/test_persistence.py` runs `command.check` against the migrated container. Any
difference between the models and the migrations — an entity column with no migration, a changed
type, a missing index — fails the build. This is the Python counterpart of `ddl-auto: validate`.

## Never SQLite

Tests run Postgres 18 in a container. SQLite accepts SQL Postgres rejects and lacks partial
indexes, `timestamptz` semantics, `RETURNING` behaviour and asyncpg's error codes. A green suite on
it says nothing about the schema you deploy.
