"""Strukturiertes Anlagenwissen des Grow Coach, Stufe 4 (Konzept §8.4, WP-416).

Siehe `ai/knowledge_models.py` für die Begründung.

Revision ID: 0064_coach_knowledge_statement
Revises: 0063_coach_change_proposal
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0064_coach_knowledge_statement"
down_revision: str | None = "0063_coach_change_proposal"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_KIND_VALUES = (
    "TEMPORAL_PATTERN",
    "DEVICE_EFFECT",
    "SENSOR_DEVIATION",
    "CASE_PRECEDENT",
)


def upgrade() -> None:
    coach_knowledge_kind = postgresql.ENUM(
        *_KIND_VALUES, name="coach_knowledge_kind", create_type=False
    )
    coach_knowledge_kind.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "coach_knowledge_statement",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("kind", coach_knowledge_kind, nullable=False),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("data_basis", sa.Text(), nullable=False),
        sa.Column(
            "scope",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("uncertainty", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("last_confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("devalued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("devalued_reason", sa.Text(), nullable=True),
        sa.Column("correction_note", sa.Text(), nullable=True),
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
        "ix_coach_knowledge_grow_kind", "coach_knowledge_statement", ["grow_id", "kind"]
    )
    op.create_index(
        "ix_coach_knowledge_devalued", "coach_knowledge_statement", ["grow_id", "devalued_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_coach_knowledge_devalued", table_name="coach_knowledge_statement")
    op.drop_index("ix_coach_knowledge_grow_kind", table_name="coach_knowledge_statement")
    op.drop_table("coach_knowledge_statement")
    postgresql.ENUM(*_KIND_VALUES, name="coach_knowledge_kind").drop(op.get_bind(), checkfirst=True)
