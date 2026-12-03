"""Baseline: an empty starting point for the shop schema.

Revision ID: 0001_baseline
Revises:
Create Date: 2026-12-03

Phase 2 onwards adds tables (brands, models, colours, ...) in later revisions.
"""

from collections.abc import Sequence

revision: str = "0001_baseline"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
