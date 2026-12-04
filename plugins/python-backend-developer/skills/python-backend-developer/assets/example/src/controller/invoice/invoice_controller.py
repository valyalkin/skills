"""The /api/v1/invoices endpoints. No rules, no transactions, no try/except.

Each handler maps the request, calls the service, maps the result. Errors are not this module's
concern at all: the service raises and `error/handlers.py` renders.
"""

from http import HTTPStatus
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response

from controller.dependencies import require_json
from controller.invoice.dependencies import CanRead, CanWrite, InvoiceServiceDep
from controller.openapi import VALIDATION_FAILED, problem_response
from controller.security import AUTH_RESPONSES
from model.api.invoice import CreateInvoiceRequest, InvoiceResponse
from model.api.page import PageResponse
from model.domain.invoice import InvoiceStatus
from model.domain.page import PageRequest

BASE_PATH = "/api/v1/invoices"
MAX_PAGE_SIZE = 100

router = APIRouter(
    prefix=BASE_PATH, tags=["Invoices"], responses={400: VALIDATION_FAILED, **AUTH_RESPONSES}
)

NOT_FOUND = problem_response("No invoice with that id")

# `{id}` on the wire, as in the Kotlin service's contract; `invoice_id` in Python, where `id` would
# shadow the builtin.
InvoiceId = Annotated[UUID, Path(alias="id", description="The invoice id")]


@router.get(
    "/{id}",
    summary="Fetch one invoice",
    dependencies=[CanRead],
    responses={404: NOT_FOUND},
)
async def get_invoice(invoice_id: InvoiceId, invoices: InvoiceServiceDep) -> InvoiceResponse:
    return InvoiceResponse.from_model(await invoices.get(invoice_id))


@router.get("", summary="List invoices, newest first", dependencies=[CanRead])
async def list_invoices(
    invoices: InvoiceServiceDep,
    status: Annotated[
        InvoiceStatus | None, Query(description="Only invoices in this status")
    ] = None,
    page: Annotated[int, Query(ge=0, description="Zero-based page number")] = 0,
    size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 20,
) -> PageResponse[InvoiceResponse]:
    found = await invoices.list(status, PageRequest(page=page, size=size))
    return PageResponse[InvoiceResponse].from_page(found, InvoiceResponse.from_model)


@router.post(
    "",
    summary="Raise an invoice",
    status_code=HTTPStatus.CREATED,
    # Listed first, so they run first: authentication before the content-type check, and both
    # before the service's dependencies open a database session.
    dependencies=[CanWrite, Depends(require_json)],
    response_description="The invoice was created; Location names it",
    responses={
        409: problem_response(
            "A pending invoice already exists (details.reason: pending-invoice-exists)",
        ),
        415: problem_response("The body is not JSON"),
    },
)
async def create_invoice(
    request: CreateInvoiceRequest, invoices: InvoiceServiceDep, response: Response
) -> InvoiceResponse:
    created = InvoiceResponse.from_model(await invoices.create(request.to_command()))
    # A 201 owes the caller a Location header.
    response.headers["Location"] = f"{BASE_PATH}/{created.id}"
    return created


@router.delete(
    "/{id}",
    summary="Cancel an unpaid invoice",
    dependencies=[CanWrite],
    status_code=HTTPStatus.NO_CONTENT,
    responses={
        404: NOT_FOUND,
        422: problem_response(
            "The invoice is already paid (details.reason: already-paid)",
        ),
    },
)
async def cancel_invoice(invoice_id: InvoiceId, invoices: InvoiceServiceDep) -> None:
    await invoices.cancel(invoice_id)


@router.post(
    "/{id}/payment",
    summary="Pay an invoice",
    dependencies=[CanWrite],
    responses={
        404: NOT_FOUND,
        409: problem_response("The invoice changed while it was being paid"),
        422: problem_response(
            "The invoice is already paid (details.reason: not-payable)",
        ),
        503: problem_response("The payment gateway or Auth0 is unavailable"),
    },
)
async def pay_invoice(invoice_id: InvoiceId, invoices: InvoiceServiceDep) -> InvoiceResponse:
    return InvoiceResponse.from_model(await invoices.pay(invoice_id))
