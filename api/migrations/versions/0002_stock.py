"""Stock: brands, models, colours, sizes with quantities, and the movement log.

Revision ID: 0002_stock
Revises: 0001_baseline
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002_stock"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

now = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "brands",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name_en", sa.String(80), nullable=False),
        sa.Column("name_te", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
    )
    op.execute("CREATE UNIQUE INDEX brands_name_en_key ON brands (lower(name_en))")

    op.create_table(
        "models",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("brand_id", sa.Integer, sa.ForeignKey("brands.id"), nullable=False),
        sa.Column("code", sa.String(40)),
        sa.Column("title_en", sa.String(120), nullable=False),
        sa.Column("title_te", sa.String(120)),
        sa.Column("fabric", sa.String(80)),
        sa.Column("price", sa.Numeric(10, 2)),
        sa.Column("low_stock_threshold", sa.Integer, nullable=False, server_default="2"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("archived_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("price IS NULL OR price >= 0", name="models_price_check"),
        sa.CheckConstraint("low_stock_threshold >= 0", name="models_threshold_check"),
    )
    # One code per brand (case-insensitive); models without a code are allowed.
    op.execute("CREATE UNIQUE INDEX models_brand_code_key ON models (brand_id, upper(code)) WHERE code IS NOT NULL")
    op.create_index("models_brand_id_idx", "models", ["brand_id"])

    op.create_table(
        "colours",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("model_id", sa.Integer, sa.ForeignKey("models.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(30), nullable=False),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.UniqueConstraint("model_id", "key", name="colours_model_key"),
    )

    op.create_table(
        "colour_sizes",
        sa.Column("colour_id", sa.Integer, sa.ForeignKey("colours.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("size_label", sa.String(12), primary_key=True),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column("qty", sa.Integer, nullable=False, server_default="0"),
        sa.CheckConstraint("qty >= 0", name="colour_sizes_qty_check"),
    )

    op.create_table(
        "stock_movements",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("colour_id", sa.Integer, sa.ForeignKey("colours.id", ondelete="CASCADE"), nullable=False),
        sa.Column("size_label", sa.String(12), nullable=False),
        sa.Column("delta", sa.Integer, nullable=False),
        sa.Column("qty_after", sa.Integer, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
    )
    op.create_index("stock_movements_colour_idx", "stock_movements", ["colour_id", "created_at"])


def downgrade() -> None:
    op.drop_table("stock_movements")
    op.drop_table("colour_sizes")
    op.drop_table("colours")
    op.drop_table("models")
    op.drop_table("brands")
