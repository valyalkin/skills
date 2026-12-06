"""The schema the migrations build, and the races only the database can decide."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

from model.domain.invoice import InvoiceStatus, NewInvoice
from repository.database.engine import Database
from repository.database.errors import DuplicateRecordError, StaleRecordError
from tests.support import migrations


async def test_the_models_match_the_migrations(engine: AsyncEngine) -> None:
    # `alembic check` autogenerates against the migrated schema; any difference - a column added to
    # an entity without a migration, a changed type, a missing index - fails here.
    await migrations.check(engine)


async def test_migrations_are_recorded_at_head(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        version = await connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert version == "0002"


async def test_the_database_enforces_what_the_entity_declares(engine: AsyncEngine) -> None:
    # Constraints live in the database, so they hold whichever application writes.
    async with engine.connect() as connection:
        with pytest.raises(IntegrityError, match="ck_invoices_amount_positive"):
            await connection.execute(
                text(
                    "INSERT INTO invoices (id, customer_id, amount_cents, created_at) "
                    "VALUES (:id, :customer, -1, now())"
                ),
                {"id": uuid4(), "customer": uuid4()},
            )


def new_invoice(customer_id: object = None) -> NewInvoice:
    return NewInvoice(
        id=uuid4(),
        customer_id=customer_id or uuid4(),  # type: ignore[arg-type]
        amount_cents=2500,
        status=InvoiceStatus.PENDING,
        created_at=datetime.now(UTC),
    )


async def test_the_partial_unique_index_decides_a_lost_race(database: Database) -> None:
    customer = uuid4()
    async with database.unit_of_work() as uow:
        await uow.invoices.add(new_invoice(customer))
        await uow.commit()

    # The service's pre-check would have passed for this request too; the index is what refuses.
    async with database.unit_of_work() as uow:
        with pytest.raises(DuplicateRecordError) as raised:
            await uow.invoices.add(new_invoice(customer))
    assert raised.value.constraint == "ux_invoices_customer_amount_pending"


async def test_a_concurrent_update_is_refused_not_lost(database: Database) -> None:
    async with database.unit_of_work() as uow:
        stored = await uow.invoices.add(new_invoice())
        await uow.commit()

    async with database.unit_of_work() as first, database.unit_of_work() as second:
        read_by_first = await first.invoices.get(stored.id)
        read_by_second = await second.invoices.get(stored.id)
        assert read_by_first is not None
        assert read_by_second is not None

        await first.invoices.update(read_by_first.paid())
        await first.commit()

        with pytest.raises(StaleRecordError):
            await second.invoices.update(read_by_second.paid())


async def test_an_update_based_on_an_old_version_is_refused(database: Database) -> None:
    async with database.unit_of_work() as uow:
        stored = await uow.invoices.add(new_invoice())
        await uow.commit()

    async with database.unit_of_work() as uow:
        with pytest.raises(StaleRecordError):
            await uow.invoices.update(stored.model_copy(update={"version": stored.version - 1}))


async def test_a_check_violation_is_not_reported_as_a_duplicate(database: Database) -> None:
    # model_construct skips validation, standing in for a bug that lets a bad value through. It
    # must surface as the bug it is (a 500), never as a 409 the client would act on.
    bad = NewInvoice.model_construct(**{**new_invoice().model_dump(), "amount_cents": -1})
    async with database.unit_of_work() as uow:
        with pytest.raises(IntegrityError, match="ck_invoices_amount_positive"):
            await uow.invoices.add(bad)
