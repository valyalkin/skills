"""Questions about invoice rows, answered in domain models."""

from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from model.domain.invoice import Invoice, InvoiceStatus, NewInvoice
from model.domain.page import Page, PageRequest
from repository.database.errors import DuplicateRecordError, StaleRecordError
from repository.invoice.invoice_entity import InvoiceEntity

UNIQUE_VIOLATION = "23505"


class InvoiceRepository:
    """Takes and returns `model` types, so an entity never leaves this package.

    That is stricter than handing entities to the service, and it is what makes lazy loading
    outside a session - an error under asyncio - impossible by construction. No business rules
    here, and no commits: the unit of work owns those.

    Writes `flush` immediately, so a constraint violation surfaces inside the service's own call,
    where it can still become the right business exception - not at commit time.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, invoice_id: UUID) -> Invoice | None:
        entity = await self._session.get(InvoiceEntity, invoice_id)
        return None if entity is None else Invoice.model_validate(entity)

    async def exists_pending(self, customer_id: UUID, amount_cents: int) -> bool:
        query = select(
            select(InvoiceEntity.id)
            .where(
                InvoiceEntity.customer_id == customer_id,
                InvoiceEntity.amount_cents == amount_cents,
                InvoiceEntity.status == InvoiceStatus.PENDING,
            )
            .exists()
        )
        return bool(await self._session.scalar(query))

    async def list(self, status: InvoiceStatus | None, page: PageRequest) -> Page[Invoice]:
        filters = [] if status is None else [InvoiceEntity.status == status]
        total = await self._session.scalar(
            select(func.count()).select_from(InvoiceEntity).where(*filters)
        )
        rows = await self._session.scalars(
            select(InvoiceEntity)
            .where(*filters)
            # Newest first, with the id as a tie-breaker so paging is stable.
            .order_by(InvoiceEntity.created_at.desc(), InvoiceEntity.id)
            .offset(page.offset)
            .limit(page.size)
        )
        return Page[Invoice](
            items=[Invoice.model_validate(row) for row in rows],
            request=page,
            total=total or 0,
        )

    async def add(self, invoice: NewInvoice) -> Invoice:
        entity = InvoiceEntity(**invoice.model_dump(), version=1)
        self._session.add(entity)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            raise DuplicateRecordError(unique_violation(exc)) from exc
        return Invoice.model_validate(entity)

    async def update(self, invoice: Invoice) -> Invoice:
        """Write the mutable fields back, refusing if the row moved on since `invoice` was read.

        Optimistic locking as one statement: the `WHERE version = :read` and the increment happen
        atomically in Postgres, so there is no window between checking and writing. Zero rows back
        means another writer got there first - or the row is gone.
        """
        updated = await self._session.scalar(
            update(InvoiceEntity)
            .where(InvoiceEntity.id == invoice.id, InvoiceEntity.version == invoice.version)
            .values(status=invoice.status, version=InvoiceEntity.version + 1)
            .returning(InvoiceEntity)
            .execution_options(populate_existing=True)
        )
        if updated is None:
            raise StaleRecordError
        return Invoice.model_validate(updated)

    async def delete(self, invoice_id: UUID) -> None:
        await self._session.execute(delete(InvoiceEntity).where(InvoiceEntity.id == invoice_id))


def unique_violation(exc: IntegrityError) -> str | None:
    """The constraint name, if this is a unique violation; re-raise anything else.

    A CHECK or NOT NULL failure is a bug in this service, not a duplicate, so it must not be
    reported as one.
    """
    if getattr(exc.orig, "sqlstate", None) != UNIQUE_VIOLATION:
        raise exc
    cause = exc.orig.__cause__ if exc.orig is not None else None
    name = getattr(cause, "constraint_name", None)
    return name if isinstance(name, str) else None
