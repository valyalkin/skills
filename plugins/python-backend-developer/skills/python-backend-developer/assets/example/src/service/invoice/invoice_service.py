"""All the invoice rules, and the only layer that decides an outcome is the caller's fault."""

from uuid import UUID, uuid4

from error.exceptions import (
    DuplicateException,
    NotFoundException,
    UnprocessableEntityException,
)
from model.domain.invoice import CreateInvoice, Invoice, InvoiceStatus, NewInvoice
from model.domain.page import Page, PageRequest
from repository.database.errors import DuplicateRecordError
from repository.database.unit_of_work import UnitOfWork
from service.clock import Clock
from service.payment_gateway.payment_gateway_client import PaymentGatewayClient


class InvoiceService:
    """Takes and returns `model` types, so nothing here depends on HTTP or on SQLAlchemy.

    The unit of work, the gateway and the clock are all injected, which is the whole reason the
    unit tests need no database and no application.
    """

    def __init__(self, uow: UnitOfWork, gateway: PaymentGatewayClient, clock: Clock) -> None:
        self._uow = uow
        self._gateway = gateway
        self._clock = clock

    async def get(self, invoice_id: UUID) -> Invoice:
        invoice = await self._uow.invoices.get(invoice_id)
        if invoice is None:
            raise _not_found(invoice_id)
        return invoice

    async def list(self, status: InvoiceStatus | None, page: PageRequest) -> Page[Invoice]:
        return await self._uow.invoices.list(status, page)

    async def create(self, command: CreateInvoice) -> Invoice:
        if await self._uow.invoices.exists_pending(command.customer_id, command.amount_cents):
            raise _pending_exists(command)
        try:
            invoice = await self._uow.invoices.add(
                NewInvoice(
                    id=uuid4(),
                    customer_id=command.customer_id,
                    amount_cents=command.amount_cents,
                    status=InvoiceStatus.PENDING,
                    created_at=self._clock.now(),
                )
            )
            await self._uow.commit()
        except DuplicateRecordError as exc:
            # The check above races: two concurrent requests both pass it and the partial unique
            # index decides. The loser gets the same 409 as if it had lost the check.
            raise _pending_exists(command) from exc
        return invoice

    async def cancel(self, invoice_id: UUID) -> None:
        invoice = await self.get(invoice_id)
        if invoice.status is InvoiceStatus.PAID:
            raise UnprocessableEntityException(
                f"Invoice {invoice_id} is already paid and cannot be cancelled",
                # Two rules produce a 422 on this resource, and the type only says
                # "unprocessable-entity", so the discriminator goes here.
                {"reason": "already-paid", "invoiceId": invoice_id, "status": invoice.status},
            )
        await self._uow.invoices.delete(invoice_id)
        await self._uow.commit()

    async def pay(self, invoice_id: UUID) -> Invoice:
        invoice = await self.get(invoice_id)
        if not invoice.payable:
            # Understood, well formed, and refused: 422, not 400.
            raise UnprocessableEntityException(
                f"Invoice {invoice_id} is {invoice.status} and cannot be paid again",
                {"reason": "not-payable", "invoiceId": invoice_id, "status": invoice.status},
            )
        # Never hold a transaction open across a call that cannot be rolled back and may be slow.
        await self._uow.release()
        await self._gateway.charge(invoice_id, invoice.amount_cents)
        paid = await self._uow.invoices.update(invoice.paid())
        await self._uow.commit()
        return paid


def _not_found(invoice_id: UUID) -> NotFoundException:
    """Raised from three places, so the message and the keys stay in one. The keys are API
    surface in the same way a field name is: a client reads `details.invoiceId`."""
    return NotFoundException(
        f"Invoice {invoice_id} was not found",
        {"resource": "invoice", "invoiceId": invoice_id},
    )


def _pending_exists(command: CreateInvoice) -> DuplicateException:
    return DuplicateException(
        f"Customer {command.customer_id} already has a pending invoice for {command.amount_cents}",
        {
            "reason": "pending-invoice-exists",
            "customerId": command.customer_id,
            "amountCents": command.amount_cents,
        },
    )
