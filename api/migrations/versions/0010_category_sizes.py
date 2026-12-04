"""Per clothing type size buttons chosen by the owner (e.g. S-3XL, or waist 28-40)."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0010_category_sizes"
down_revision = "0009_whatsapp_agent"
branch_labels = None
depends_on = None


def upgrade():
    # NULL = automatic (the app picks letters or waist numbers from the name).
    op.add_column("stock_options", sa.Column("sizes", JSONB, nullable=True))


def downgrade():
    op.drop_column("stock_options", "sizes")
