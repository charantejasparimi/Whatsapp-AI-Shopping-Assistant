"""Customer requests ("leads") the WhatsApp assistant collected for the owner: orders,
interest in one product, and tailoring/printing service enquiries."""

import sqlalchemy as sa
from alembic import op

revision = "0011_whatsapp_requests"
down_revision = "0010_category_sizes"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "whatsapp_requests",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "contact_id",
            sa.Integer,
            sa.ForeignKey("whatsapp_test_contacts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("product_id", sa.Integer, sa.ForeignKey("models.id", ondelete="SET NULL"), nullable=True),
        sa.Column("colour_key", sa.String(30), nullable=True),
        sa.Column("size_label", sa.String(12), nullable=True),
        sa.Column("price", sa.Numeric(10, 2), nullable=True),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="new"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("kind IN ('order', 'interest', 'service')", name="whatsapp_requests_kind_check"),
        sa.CheckConstraint("status IN ('new', 'done')", name="whatsapp_requests_status_check"),
    )
    op.execute("CREATE INDEX whatsapp_requests_status_idx ON whatsapp_requests (status, created_at DESC)")


def downgrade():
    op.drop_index("whatsapp_requests_status_idx", table_name="whatsapp_requests")
    op.drop_table("whatsapp_requests")
