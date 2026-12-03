"""Downloads: export jobs (stock list, catalogue, photos ZIP, orders list).

Revision ID: 0007_exports
Revises: 0006_orders
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0007_exports"
down_revision: str | None = "0006_orders"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "exports",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("params", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("lang", sa.String(2), nullable=False, server_default="en"),
        sa.Column("status", sa.String(10), nullable=False, server_default="queued"),
        sa.Column("object_key", sa.String(300)),
        sa.Column("filename", sa.String(200)),
        sa.Column("content_type", sa.String(100)),
        sa.Column("bytes", sa.Integer),
        sa.Column("error", sa.Text),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "kind IN ('stock_xlsx', 'stock_pdf', 'catalogue_pdf', 'photos_zip', 'orders_xlsx', 'orders_pdf')",
            name="exports_kind_check",
        ),
        sa.CheckConstraint("lang IN ('en', 'te')", name="exports_lang_check"),
        sa.CheckConstraint("status IN ('queued', 'running', 'done', 'failed')", name="exports_status_check"),
    )
    op.create_index("exports_created_at_idx", "exports", ["created_at"])


def downgrade() -> None:
    op.drop_table("exports")
