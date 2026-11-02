"""Grow-Coach-Erfolgsmessung, Rohdatentabellen (Konzept §16, WP-418).

Siehe `ai/metrics_models.py` für die Begründung.

Revision ID: 0066_coach_metrics
Revises: 0065_coach_prevention_suggestion
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0066_coach_metrics"
down_revision: str | None = "0065_coach_prevention_suggestion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "coach_interaction",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("modus", sa.String(length=20), nullable=False),
        sa.Column("ist_rueckfrage", sa.Boolean(), nullable=False),
        sa.Column("verworfen", sa.Boolean(), nullable=False),
        sa.Column(
            "capability_calls",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_coach_interaction_grow_time", "coach_interaction", ["grow_id", "at"])

    op.create_table(
        "coach_readiness_check_log",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(length=40), nullable=False),
        sa.Column("hoechste_prioritaet", sa.Integer(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_coach_readiness_log_grow_time", "coach_readiness_check_log", ["grow_id", "at"]
    )


def downgrade() -> None:
    op.drop_index("ix_coach_readiness_log_grow_time", table_name="coach_readiness_check_log")
    op.drop_table("coach_readiness_check_log")
    op.drop_index("ix_coach_interaction_grow_time", table_name="coach_interaction")
    op.drop_table("coach_interaction")
