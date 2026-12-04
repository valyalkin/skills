"""One request's worth of database work, with the service deciding when it commits."""

from sqlalchemy.ext.asyncio import AsyncSession

from repository.invoice.invoice_repository import InvoiceRepository


class UnitOfWork:
    """Repositories that share one session, and the commit that makes their writes durable.

    The **service** calls [commit]: it owns the transaction boundary, exactly as `@Transactional`
    on a Kotlin service does, while never importing SQLAlchemy. Nothing commits implicitly: a
    request that does not reach `commit()` leaves no trace, because the session rolls back when
    the request's `unit_of_work()` block exits.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self.invoices = InvoiceRepository(session)

    async def release(self) -> None:
        """End the read-only transaction so far and return the connection to the pool.

        Call it before a slow external call, so an upstream that takes seconds does not pin a
        pooled connection for those seconds. It **discards unflushed writes**, so only call it when
        nothing has been written yet. Anything read before is re-read on next access - which is
        what lets `InvoiceRepository.update` see a concurrent change and refuse.
        """
        await self._session.rollback()

    async def commit(self) -> None:
        # Every repository write flushes immediately and translates its own failures there, so
        # nothing is left for the commit to discover.
        await self._session.commit()
