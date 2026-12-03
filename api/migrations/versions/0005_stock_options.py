"""Editable stock dropdowns and optional brands.

Revision ID: 0005_stock_options
Revises: 0004_model_raw_text
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_stock_options"
down_revision: str | None = "0004_model_raw_text"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEEDS = {
    "audience": [("Men", "పురుషులు"), ("Unisex", "అందరికీ")],
    "category": [
        ("Inners", "లోదుస్తులు"),
        ("Shirts", "షర్ట్లు"),
        ("T-shirts", "టీ షర్ట్లు"),
        ("Trousers", "ప్యాంట్లు"),
        ("Hoodies", "హూడీలు"),
        ("Tracks", "ట్రాక్ ప్యాంట్లు"),
        ("Shorts", "షార్ట్స్"),
        ("Raincoats", "రెయిన్‌కోట్లు"),
        ("Jeans", "జీన్స్"),
        ("Kurtas", "కుర్తాలు"),
        ("Jackets", "జాకెట్లు"),
        ("Sweatshirts", "స్వెట్‌షర్ట్లు"),
    ],
    "fabric": [
        ("Cotton", "కాటన్"),
        ("Polyester", "పాలిస్టర్"),
        ("Cotton blend", "కాటన్ మిశ్రమం"),
        ("Linen", "లినెన్"),
        ("Denim", "డెనిమ్"),
        ("Viscose", "విస్కోస్"),
        ("Fleece", "ఫ్లీస్"),
        ("Loop knit", "లూప్ నిట్"),
        ("Hosiery", "హోజరీ"),
        ("Nylon", "నైలాన్"),
        ("Lycra", "లైక్రా"),
    ],
}


def upgrade() -> None:
    op.create_table(
        "stock_options",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("name_en", sa.String(80), nullable=False),
        sa.Column("name_te", sa.String(80)),
        sa.Column("audience_id", sa.Integer, sa.ForeignKey("stock_options.id")),
        sa.Column("active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.CheckConstraint(
            "kind IN ('audience', 'category', 'fabric')",
            name="stock_options_kind_check",
        ),
        sa.CheckConstraint(
            "kind = 'category' OR audience_id IS NULL", name="stock_options_scope_check"
        ),
    )
    op.create_index(
        "stock_options_name_key",
        "stock_options",
        ["kind", sa.text("coalesce(audience_id, 0)"), sa.text("lower(name_en)")],
        unique=True,
    )
    options = sa.table(
        "stock_options",
        sa.column("kind", sa.String),
        sa.column("name_en", sa.String),
        sa.column("name_te", sa.String),
        sa.column("sort", sa.Integer),
    )
    op.bulk_insert(
        options,
        [
            {"kind": kind, "name_en": en, "name_te": te, "sort": i}
            for kind, values in SEEDS.items()
            for i, (en, te) in enumerate(values)
        ],
    )
    op.alter_column("models", "brand_id", existing_type=sa.Integer, nullable=True)
    for name in ("audience_id", "category_id"):
        op.add_column("models", sa.Column(name, sa.Integer))
        op.create_foreign_key(
            f"models_{name}_fkey", "models", "stock_options", [name], ["id"]
        )
        op.create_index(f"models_{name}_idx", "models", [name])


def downgrade() -> None:
    # Never discard or relabel unbranded stock to satisfy the old constraint.
    op.execute("""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM models WHERE brand_id IS NULL) THEN
            RAISE EXCEPTION 'Assign brands to unbranded stock before downgrading';
        END IF;
    END $$""")
    for name in ("category_id", "audience_id"):
        op.drop_index(f"models_{name}_idx", "models")
        op.drop_constraint(f"models_{name}_fkey", "models", type_="foreignkey")
        op.drop_column("models", name)
    op.alter_column("models", "brand_id", existing_type=sa.Integer, nullable=False)
    op.drop_index("stock_options_name_key", "stock_options")
    op.drop_table("stock_options")
