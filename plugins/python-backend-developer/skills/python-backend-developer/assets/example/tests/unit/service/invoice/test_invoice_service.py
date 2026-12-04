"""InvoiceService with a mocked unit of work: no database, no application, milliseconds."""

from unittest.mock import AsyncMock, Mock, create_autospec
from uuid import UUID, uuid4

import pytest

from error.exceptions import (
    DuplicateException,
    NotFoundException,
    UnprocessableEntityException,
)
from model.domain.invoice import CreateInvoice, Invoice, InvoiceStatus
from model.domain.page import Page, PageRequest
from repository.database.errors import DuplicateRecordError
from repository.database.unit_of_work import UnitOfWork
from repository.invoice.invoice_repository import InvoiceRepository
from service.invoice.invoice_service import InvoiceService
from service.payment_gateway.payment_gateway_client import PaymentGatewayClient
from tests.support.clock import NOW, FixedClock

INVOICE_ID = UUID("6f1c7d4e-0f4a-4f1a-9a8e-2b9d2a3c4d5e")
CUSTOMER_ID = UUID("0b6a3f2e-6a71-4c8e-9a52-4b8a8f2d1c10")


def invoice(status: InvoiceStatus = InvoiceStatus.PENDING) -> Invoice:
    return Invoice(
        id=INVOICE_ID,
        customer_id=CUSTOMER_ID,
        amount_cents=2500,
        status=status,
        created_at=NOW,
        version=1,
    )


class Fixture:
    def __init__(self) -> None:
        self.invoices = create_autospec(InvoiceRepository, instance=True)
        self.uow = Mock(spec=UnitOfWork)
        self.uow.invoices = self.invoices
        self.uow.commit = AsyncMock()
        self.uow.release = AsyncMock()
        self.gateway = create_autospec(PaymentGatewayClient, instance=True)
        self.service = InvoiceService(self.uow, self.gateway, FixedClock())


@pytest.fixture
def f() -> Fixture:
    return Fixture()


async def test_get_returns_the_invoice(f: Fixture) -> None:
    f.invoices.get.return_value = invoice()

    assert await f.service.get(INVOICE_ID) == invoice()


async def test_get_raises_not_found_with_the_resource_named(f: Fixture) -> None:
    f.invoices.get.return_value = None

    with pytest.raises(NotFoundException) as raised:
        await f.service.get(INVOICE_ID)

    # The details are what a client branches on, so they are the part worth pinning.
    assert raised.value.details == {"resource": "invoice", "invoiceId": INVOICE_ID}
    assert raised.value.message == f"Invoice {INVOICE_ID} was not found"


async def test_list_passes_the_filter_and_page_through(f: Fixture) -> None:
    page = Page[Invoice](items=[invoice()], request=PageRequest(page=1, size=10), total=11)
    f.invoices.list.return_value = page

    assert await f.service.list(InvoiceStatus.PAID, PageRequest(page=1, size=10)) == page
    f.invoices.list.assert_awaited_once_with(InvoiceStatus.PAID, PageRequest(page=1, size=10))


async def test_create_stores_a_pending_invoice_stamped_by_the_clock(f: Fixture) -> None:
    f.invoices.exists_pending.return_value = False
    f.invoices.add.return_value = invoice()

    created = await f.service.create(CreateInvoice(customer_id=CUSTOMER_ID, amount_cents=2500))

    assert created == invoice()
    stored = f.invoices.add.await_args.args[0]
    assert (stored.status, stored.created_at, stored.amount_cents) == (
        InvoiceStatus.PENDING,
        NOW,
        2500,
    )
    f.uow.commit.assert_awaited_once()


async def test_create_refuses_a_second_pending_invoice_with_409(f: Fixture) -> None:
    f.invoices.exists_pending.return_value = True

    with pytest.raises(DuplicateException) as raised:
        await f.service.create(CreateInvoice(customer_id=CUSTOMER_ID, amount_cents=2500))

    assert raised.value.details["reason"] == "pending-invoice-exists"
    f.invoices.add.assert_not_awaited()
    f.uow.commit.assert_not_awaited()


async def test_create_turns_a_lost_race_into_the_same_409(f: Fixture) -> None:
    f.invoices.exists_pending.return_value = False
    f.invoices.add.side_effect = DuplicateRecordError("ux_invoices_customer_amount_pending")

    with pytest.raises(DuplicateException) as raised:
        await f.service.create(CreateInvoice(customer_id=CUSTOMER_ID, amount_cents=2500))

    assert raised.value.details["reason"] == "pending-invoice-exists"
    assert isinstance(raised.value.__cause__, DuplicateRecordError)


async def test_cancel_deletes_a_pending_invoice(f: Fixture) -> None:
    f.invoices.get.return_value = invoice()

    await f.service.cancel(INVOICE_ID)

    f.invoices.delete.assert_awaited_once_with(INVOICE_ID)
    f.uow.commit.assert_awaited_once()


async def test_cancel_refuses_a_paid_invoice_with_422_and_a_reason(f: Fixture) -> None:
    f.invoices.get.return_value = invoice(InvoiceStatus.PAID)

    with pytest.raises(UnprocessableEntityException) as raised:
        await f.service.cancel(INVOICE_ID)

    assert raised.value.details == {
        "reason": "already-paid",
        "invoiceId": INVOICE_ID,
        "status": InvoiceStatus.PAID,
    }
    f.invoices.delete.assert_not_awaited()


async def test_pay_charges_then_marks_paid(f: Fixture) -> None:
    f.invoices.get.return_value = invoice()
    f.invoices.update.return_value = invoice(InvoiceStatus.PAID)
    f.gateway.charge.return_value = "ch_1"

    paid = await f.service.pay(INVOICE_ID)

    assert paid.status is InvoiceStatus.PAID
    f.gateway.charge.assert_awaited_once_with(INVOICE_ID, 2500)
    f.invoices.update.assert_awaited_once_with(invoice(InvoiceStatus.PAID))
    f.uow.commit.assert_awaited_once()


async def test_pay_releases_the_connection_before_calling_the_gateway(f: Fixture) -> None:
    order: list[str] = []

    async def release() -> None:
        order.append("release")

    async def charge(*_: object) -> str:
        order.append("charge")
        return "ch_1"

    f.invoices.get.return_value = invoice()
    f.uow.release.side_effect = release
    f.gateway.charge.side_effect = charge
    f.invoices.update.return_value = invoice(InvoiceStatus.PAID)

    await f.service.pay(INVOICE_ID)

    assert order == ["release", "charge"]


async def test_pay_refuses_a_paid_invoice_without_charging(f: Fixture) -> None:
    f.invoices.get.return_value = invoice(InvoiceStatus.PAID)

    with pytest.raises(UnprocessableEntityException) as raised:
        await f.service.pay(INVOICE_ID)

    assert raised.value.details["reason"] == "not-payable"
    # As valuable as the happy path: the customer was not charged and nothing was written.
    f.gateway.charge.assert_not_awaited()
    f.uow.commit.assert_not_awaited()


async def test_pay_of_an_unknown_invoice_is_404(f: Fixture) -> None:
    f.invoices.get.return_value = None

    with pytest.raises(NotFoundException):
        await f.service.pay(uuid4())
    f.gateway.charge.assert_not_awaited()
