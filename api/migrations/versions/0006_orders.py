"""Orders: customers, tailoring and printing orders, items, payments, status history, files.

Revision ID: 0006_orders
Revises: 0005_stock_options
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0006_orders"
down_revision: str | None = "0005_stock_options"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

now = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("phone", sa.String(15)),
        sa.Column("address", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
    )
    op.create_index("customers_phone_key", "customers", ["phone"], unique=True, postgresql_where=sa.text("phone IS NOT NULL"))

    op.create_table(
        "orders",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("type", sa.String(10), nullable=False),
        sa.Column("customer_id", sa.Integer, sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="new"),
        sa.Column("due_date", sa.Date),
        sa.Column("total", sa.Numeric(10, 2)),
        sa.Column("colour", sa.String(80)),
        sa.Column("notes", sa.Text),
        sa.Column("measurements", JSONB),
        sa.Column("measure_unit", sa.String(2), nullable=False, server_default="in"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("type IN ('tailoring', 'printing')", name="orders_type_check"),
        sa.CheckConstraint(
            "status IN ('new', 'measuring', 'stitching', 'design', 'printing', 'ready', 'delivered')",
            name="orders_status_check",
        ),
        sa.CheckConstraint("total IS NULL OR total >= 0", name="orders_total_check"),
        sa.CheckConstraint("measure_unit IN ('in', 'cm')", name="orders_unit_check"),
    )
    op.create_index("orders_type_status_idx", "orders", ["type", "status"])
    op.create_index("orders_due_date_idx", "orders", ["due_date"])
    op.create_index("orders_customer_idx", "orders", ["customer_id"])

    op.create_table(
        "order_items",
        sa.Column("order_id", sa.Integer, sa.ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("size_label", sa.String(12), primary_key=True),
        sa.Column("qty", sa.Integer, nullable=False),
        sa.CheckConstraint("qty > 0", name="order_items_qty_check"),
    )

    op.create_table(
        "order_payments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("order_id", sa.Integer, sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("note", sa.String(80)),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("amount > 0", name="order_payments_amount_check"),
    )
    op.create_index("order_payments_order_idx", "order_payments", ["order_id"])

    op.create_table(
        "order_status_history",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("order_id", sa.Integer, sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, server_default=now),
    )
    op.create_index("order_status_history_order_idx", "order_status_history", ["order_id"])

    op.create_table(
        "order_files",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("order_id", sa.Integer, sa.ForeignKey("orders.id", ondelete="CASCADE"), nullable=False),
        sa.Column("object_key", sa.String(200), nullable=False),
        sa.Column("thumb_key", sa.String(200), nullable=False),
        sa.Column("width", sa.Integer, nullable=False),
        sa.Column("height", sa.Integer, nullable=False),
        sa.Column("bytes", sa.Integer, nullable=False),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("removed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("order_files_order_idx", "order_files", ["order_id", "sort"])


def downgrade() -> None:
    op.drop_table("order_files")
    op.drop_table("order_status_history")
    op.drop_table("order_payments")
    op.drop_table("order_items")
    op.drop_table("orders")
    op.drop_table("customers")
