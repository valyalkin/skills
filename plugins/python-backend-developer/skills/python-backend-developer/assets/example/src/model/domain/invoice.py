"""The invoice domain: immutable pydantic models, free of HTTP and of SQLAlchemy.

Nothing here knows how an invoice is stored or how it is serialised on the wire. That is what lets
the service be unit-tested with a mocked repository and no database, and lets the JSON contract
change without touching a business rule.
"""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, PositiveInt


class InvoiceStatus(StrEnum):
    PENDING = "PENDING"
    PAID = "PAID"


class Invoice(BaseModel):
    model_config = ConfigDict(frozen=True, from_attributes=True)

    id: UUID
    customer_id: UUID
    amount_cents: PositiveInt
    status: InvoiceStatus
    created_at: AwareDatetime
    # Optimistic-locking version, owned by the repository. Carried so an update can say which
    # version it was based on.
    version: int

    @property
    def payable(self) -> bool:
        return self.status is InvoiceStatus.PENDING

    def paid(self) -> Invoice:
        return self.model_copy(update={"status": InvoiceStatus.PAID})


class CreateInvoice(BaseModel):
    """What the service needs to create an invoice: a domain input, never a request body."""

    model_config = ConfigDict(frozen=True)

    customer_id: UUID
    amount_cents: PositiveInt


class NewInvoice(BaseModel):
    """An invoice not yet stored, so it has no version."""

    model_config = ConfigDict(frozen=True)

    id: UUID
    customer_id: UUID
    amount_cents: PositiveInt
    status: InvoiceStatus
    created_at: datetime
