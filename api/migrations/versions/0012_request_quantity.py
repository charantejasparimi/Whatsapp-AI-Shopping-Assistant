"""How many pieces a customer request is for (orders can be for more than one)."""

import sqlalchemy as sa
from alembic import op

revision = "0012_request_quantity"
down_revision = "0011_whatsapp_requests"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "whatsapp_requests",
        sa.Column("quantity", sa.Integer, nullable=False, server_default="1"),
    )
    op.create_check_constraint(
        "whatsapp_requests_quantity_check", "whatsapp_requests", "quantity BETWEEN 1 AND 10000"
    )


def downgrade():
    op.drop_constraint("whatsapp_requests_quantity_check", "whatsapp_requests", type_="check")
    op.drop_column("whatsapp_requests", "quantity")
