from uuid import UUID

from model.api.invoice import CreateInvoiceRequest, InvoiceResponse
from model.api.page import PageResponse
from model.domain.invoice import CreateInvoice, Invoice, InvoiceStatus
from model.domain.page import Page, PageRequest
from tests.support.clock import NOW

CUSTOMER = UUID("0b6a3f2e-6a71-4c8e-9a52-4b8a8f2d1c10")
INVOICE = Invoice(
    id=UUID("6f1c7d4e-0f4a-4f1a-9a8e-2b9d2a3c4d5e"),
    customer_id=CUSTOMER,
    amount_cents=2500,
    status=InvoiceStatus.PENDING,
    created_at=NOW,
    version=1,
)


def test_a_request_reads_camel_case_and_becomes_a_command() -> None:
    request = CreateInvoiceRequest.model_validate({"customerId": str(CUSTOMER), "amountCents": 5})

    assert request.to_command() == CreateInvoice(customer_id=CUSTOMER, amount_cents=5)


def test_a_response_writes_camel_case_and_leaves_the_version_out() -> None:
    body = InvoiceResponse.from_model(INVOICE).model_dump(mode="json")

    assert body == {
        "id": "6f1c7d4e-0f4a-4f1a-9a8e-2b9d2a3c4d5e",
        "customerId": str(CUSTOMER),
        "amountCents": 2500,
        "status": "PENDING",
        "createdAt": "2026-10-23T09:15:00Z",
    }


def test_the_page_envelope_counts_pages() -> None:
    page = Page[Invoice](items=[INVOICE], request=PageRequest(page=2, size=10), total=21)

    body = PageResponse[InvoiceResponse].from_page(page, InvoiceResponse.from_model)

    assert (body.page, body.size, body.total_elements, body.total_pages) == (2, 10, 21, 3)
    assert body.model_dump()["totalElements"] == 21


def test_an_empty_page_has_no_pages() -> None:
    page = Page[Invoice](items=[], request=PageRequest(page=0, size=10), total=0)
    assert page.total_pages == 0


def test_paying_is_a_new_value() -> None:
    paid = INVOICE.paid()

    assert (paid.status, INVOICE.status) == (InvoiceStatus.PAID, InvoiceStatus.PENDING)
    assert INVOICE.payable
    assert not paid.payable
