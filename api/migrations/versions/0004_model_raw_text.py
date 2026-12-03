"""Keep the pasted WhatsApp post on the model.

Revision ID: 0004_model_raw_text
Revises: 0003_photos
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004_model_raw_text"
down_revision: str | None = "0003_photos"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("models", sa.Column("raw_text", sa.Text))


def downgrade() -> None:
    op.drop_column("models", "raw_text")
