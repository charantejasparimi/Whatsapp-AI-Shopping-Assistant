"""Bounded WhatsApp conversations and owner-controlled test settings."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0009_whatsapp_agent"
down_revision = "0008_whatsapp_contacts"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "whatsapp_agent_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "enabled", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "self_chat", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("id = 1", name="whatsapp_agent_settings_singleton"),
    )
    op.execute("INSERT INTO whatsapp_agent_settings (id) VALUES (1)")
    op.create_table(
        "whatsapp_conversations",
        sa.Column(
            "contact_id",
            sa.Integer,
            sa.ForeignKey("whatsapp_test_contacts.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("chat_jid", sa.String(100), nullable=False),
        sa.Column("state", sa.String(20), nullable=False, server_default="idle"),
        sa.Column("revision", sa.Integer, nullable=False, server_default="0"),
        sa.Column("last_customer_at", sa.DateTime(timezone=True)),
        sa.Column(
            "messages", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "seen_ids", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column(
            "context", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
    )


def downgrade():
    op.drop_table("whatsapp_conversations")
    op.drop_table("whatsapp_agent_settings")
