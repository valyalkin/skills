"""How an invoice request gets its service, and which scopes its routes require."""

from typing import Annotated

from fastapi import Depends, Security

from controller.dependencies import ClockDep, PaymentGatewayDep, UnitOfWorkDep
from controller.security import authenticated
from service.invoice.invoice_service import InvoiceService

READ = "invoices:read"
WRITE = "invoices:write"

# For `dependencies=[...]` on a route: the check runs, the handler does not need the principal.
CanRead = Security(authenticated, scopes=[READ])
CanWrite = Security(authenticated, scopes=[WRITE])


def invoice_service(
    uow: UnitOfWorkDep, gateway: PaymentGatewayDep, clock: ClockDep
) -> InvoiceService:
    return InvoiceService(uow, gateway, clock)


InvoiceServiceDep = Annotated[InvoiceService, Depends(invoice_service)]
