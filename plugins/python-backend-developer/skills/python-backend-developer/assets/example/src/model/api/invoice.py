"""The invoice wire contract, and the mapping to and from the domain."""

from typing import Self
from uuid import UUID

from pydantic import AwareDatetime, Field

from model.api.base import ApiModel
from model.domain.invoice import CreateInvoice, Invoice, InvoiceStatus

MAX_AMOUNT_CENTS = 100_000_000


class CreateInvoiceRequest(ApiModel):
    """A new invoice for a customer.

    Required fields have no default, so an absent one is reported by name with code `Required`.
    """

    customer_id: UUID = Field(
        description="Customer the invoice is raised against",
        examples=["6f1c7d4e-0f4a-4f1a-9a8e-2b9d2a3c4d5e"],
    )
    amount_cents: int = Field(
        gt=0,
        le=MAX_AMOUNT_CENTS,
        description="Amount in minor units (cents)",
        examples=[2500],
    )

    def to_command(self) -> CreateInvoice:
        return CreateInvoice(customer_id=self.customer_id, amount_cents=self.amount_cents)


class InvoiceResponse(ApiModel):
    """An invoice."""

    id: UUID
    customer_id: UUID
    amount_cents: int = Field(description="Amount in minor units (cents)", examples=[2500])
    status: InvoiceStatus
    created_at: AwareDatetime = Field(
        description="RFC 3339 instant, always UTC", examples=["2026-10-23T09:15:00Z"]
    )

    @classmethod
    def from_model(cls, invoice: Invoice) -> Self:
        return cls(
            id=invoice.id,
            customer_id=invoice.customer_id,
            amount_cents=invoice.amount_cents,
            status=invoice.status,
            created_at=invoice.created_at,
        )
