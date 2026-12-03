"""Owner-approved WhatsApp test contacts.

Revision ID: 0008_whatsapp_contacts
Revises: 0007_exports
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_whatsapp_contacts"
down_revision: str | None = "0007_exports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "whatsapp_test_contacts",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("phone", sa.String(16), nullable=False),
        sa.Column("name", sa.String(80)),
        sa.Column(
            "enabled", sa.Boolean, nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("phone", name="whatsapp_test_contacts_phone_key"),
        sa.CheckConstraint(
            "phone ~ '^\\+[1-9][0-9]{7,14}$'", name="whatsapp_test_contacts_phone_check"
        ),
    )


def downgrade() -> None:
    op.drop_table("whatsapp_test_contacts")
