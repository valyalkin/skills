"""The `invoices` table, as SQLAlchemy sees it. Never leaves this package."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, DateTime, Enum, Index, text
from sqlalchemy.orm import Mapped, mapped_column

from model.domain.invoice import InvoiceStatus
from repository.database.base import Base


class InvoiceEntity(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="amount_positive"),
        CheckConstraint("status IN ('PENDING', 'PAID')", name="status"),
        Index("ix_invoices_customer_id", "customer_id"),
        # One pending invoice per customer and amount: the business rule DuplicateException maps
        # onto when the service's pre-check loses a race and Postgres rejects the insert.
        Index(
            "ux_invoices_customer_amount_pending",
            "customer_id",
            "amount_cents",
            unique=True,
            postgresql_where=text("status = 'PENDING'"),
        ),
    )

    # Every column named explicitly, typed explicitly. The Python attribute name is not the
    # schema; a rename here must not become a production schema change.
    id: Mapped[UUID] = mapped_column("id", primary_key=True)
    customer_id: Mapped[UUID] = mapped_column("customer_id", nullable=False)
    amount_cents: Mapped[int] = mapped_column("amount_cents", BigInteger, nullable=False)
    status: Mapped[InvoiceStatus] = mapped_column(
        "status",
        # Stored by name, as a VARCHAR with a CHECK - never a native enum type (adding a value to
        # one is a migration that cannot run inside a transaction) and never an ordinal.
        Enum(InvoiceStatus, native_enum=False, length=16, create_constraint=False),
        nullable=False,
        server_default=InvoiceStatus.PENDING.value,
    )
    created_at: Mapped[datetime] = mapped_column(
        "created_at", DateTime(timezone=True), nullable=False
    )
    # Optimistic locking. InvoiceRepository.update writes `WHERE version = <what was read>` and
    # increments it in the same statement, so a concurrent writer makes it match zero rows.
    version: Mapped[int] = mapped_column("version", BigInteger, nullable=False, server_default="0")
