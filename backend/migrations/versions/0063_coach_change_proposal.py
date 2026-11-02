"""Änderungsvorschläge des Grow Coach, Stufe 3 (Konzept §5.6/§13, WP-415).

Siehe `ai/change_models.py` für die Begründung — insbesondere, warum dieses Modell
selbst der erste Audit-Pfad für Sicherheitsgrenzen-Änderungen überhaupt ist.

Revision ID: 0063_coach_change_proposal
Revises: 0062_coach_case
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0063_coach_change_proposal"
down_revision: str | None = "0062_coach_case"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS_VALUES = (
    "PROPOSED",
    "CONFIRMED_EXECUTED",
    "REJECTED",
    "UNDONE",
    "FAILED",
)


def upgrade() -> None:
    coach_change_status = postgresql.ENUM(
        *_STATUS_VALUES, name="coach_change_status", create_type=False
    )
    coach_change_status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "coach_change_proposal",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("status", coach_change_status, nullable=False),
        sa.Column("target", sa.String(length=80), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("expected_effect", sa.Text(), nullable=False),
        sa.Column("side_effects", sa.Text(), nullable=True),
        sa.Column("current_state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("proposed_state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "affected",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_by", sa.String(length=200), nullable=True),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", sa.Text(), nullable=True),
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
    op.create_index("ix_coach_change_grow_status", "coach_change_proposal", ["grow_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_coach_change_grow_status", table_name="coach_change_proposal")
    op.drop_table("coach_change_proposal")
    postgresql.ENUM(*_STATUS_VALUES, name="coach_change_status").drop(
        op.get_bind(), checkfirst=True
    )
