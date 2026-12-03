"""Photos per colour, and the uploads they come from.

Revision ID: 0003_photos
Revises: 0002_stock
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_photos"
down_revision: str | None = "0002_stock"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

now = sa.text("now()")


def upgrade() -> None:
    op.create_table(
        "uploads",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("object_key", sa.String(200), nullable=False, unique=True),
        sa.Column("content_type", sa.String(60), nullable=False),
        sa.Column("bytes", sa.Integer, nullable=False),
        sa.Column("status", sa.String(10), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.CheckConstraint("status IN ('pending', 'attached')", name="uploads_status_check"),
    )
    op.create_table(
        "photos",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("colour_id", sa.Integer, sa.ForeignKey("colours.id", ondelete="CASCADE"), nullable=False),
        sa.Column("object_key", sa.String(200), nullable=False),
        sa.Column("thumb_key", sa.String(200), nullable=False),
        sa.Column("width", sa.Integer, nullable=False),
        sa.Column("height", sa.Integer, nullable=False),
        sa.Column("bytes", sa.Integer, nullable=False),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column("source_collage_id", sa.Integer),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=now),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
    )
    op.create_index("photos_colour_idx", "photos", ["colour_id", "sort"])


def downgrade() -> None:
    op.drop_table("photos")
    op.drop_table("uploads")
