"""add invoice status

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-04

Additive and backwards compatible: the column has a default, so the previous build keeps working
against this schema while the rollout is in progress. That property is what makes the order of
"migrate" and "deploy" irrelevant.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "invoices",
        sa.Column("status", sa.String(length=16), server_default="PENDING", nullable=False),
    )
    op.create_check_constraint("ck_invoices_status", "invoices", "status IN ('PENDING', 'PAID')")
    # One open invoice per customer and amount: what DuplicateException maps onto when the
    # service's pre-check loses a race and Postgres rejects the insert.
    op.create_index(
        "ux_invoices_customer_amount_pending",
        "invoices",
        ["customer_id", "amount_cents"],
        unique=True,
        postgresql_where=sa.text("status = 'PENDING'"),
    )


def downgrade() -> None:
    op.drop_index("ux_invoices_customer_amount_pending", table_name="invoices")
    op.drop_constraint("ck_invoices_status", "invoices", type_="check")
    op.drop_column("invoices", "status")
