"""Fallübergreifende Präventionsvorschläge des Grow Coach (Konzept §5.5/§7.3, WP-417).

Siehe `ai/prevention_models.py` für die Begründung.

Revision ID: 0065_coach_prevention_suggestion
Revises: 0064_coach_knowledge_statement
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0065_coach_prevention_suggestion"
down_revision: str | None = "0064_coach_knowledge_statement"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "coach_prevention_suggestion",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("suggestion", sa.Text(), nullable=False),
        sa.Column("based_on_case_ids", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("dismissed_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_coach_prevention_grow_code", "coach_prevention_suggestion", ["grow_id", "code"]
    )


def downgrade() -> None:
    op.drop_index("ix_coach_prevention_grow_code", table_name="coach_prevention_suggestion")
    op.drop_table("coach_prevention_suggestion")
