"""Problemfall-Datenmodell für den Grow Coach (Konzept §7.2, WP-413).

Siehe `ai/case_models.py` für die Begründung, warum eine Zeile erst ab
„Maßnahme empfohlen" entsteht, nicht schon bei „erkannt".

Revision ID: 0062_coach_case
Revises: 0061_ai_coach_cost
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0062_coach_case"
down_revision: str | None = "0061_ai_coach_cost"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_STATUS_VALUES = (
    "MEASURE_RECOMMENDED",
    "MEASURE_STARTED",
    "OBSERVING_EFFECT",
    "RESOLVED",
    "FURTHER_MEASURE_NEEDED",
    "UNDETERMINABLE",
)
"""Die Postgres-Enum-Werte sind die Python-Bezeichner (`CaseStatus.RESOLVED.name`),
nicht die deutschen `.value`-Texte — dieselbe Konvention wie `alert_severity`
(`migrations/versions/0001_initial_schema.py`: `"INFO", "WARNING", "CRITICAL"`).
SQLAlchemys `Enum(PythonEnum, ...)` schreibt standardmässig `.name` in die Spalte."""


def upgrade() -> None:
    coach_case_status = postgresql.ENUM(
        *_STATUS_VALUES, name="coach_case_status", create_type=False
    )
    coach_case_status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "coach_case",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("status", coach_case_status, nullable=False),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("quantity", sa.String(length=80), nullable=True),
        sa.Column("zone_id", sa.String(length=36), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column(
            "reasoning",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("recommended_action", sa.Text(), nullable=False),
        sa.Column("executed_action", sa.Text(), nullable=True),
        sa.Column("expected_effect", sa.Text(), nullable=False),
        sa.Column("check_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", sa.Text(), nullable=True),
        sa.Column("remaining_risk", sa.Text(), nullable=True),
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
    op.create_index("ix_coach_case_grow_status", "coach_case", ["grow_id", "status"])
    op.create_index("ix_coach_case_grow_code", "coach_case", ["grow_id", "code"])
    op.create_index("ix_coach_case_check_at", "coach_case", ["status", "check_at"])


def downgrade() -> None:
    op.drop_index("ix_coach_case_check_at", table_name="coach_case")
    op.drop_index("ix_coach_case_grow_code", table_name="coach_case")
    op.drop_index("ix_coach_case_grow_status", table_name="coach_case")
    op.drop_table("coach_case")
    postgresql.ENUM(*_STATUS_VALUES, name="coach_case_status").drop(op.get_bind(), checkfirst=True)
