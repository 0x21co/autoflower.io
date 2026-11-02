"""Kostenkontrolle für Grow-Coach-Sprachmodellaufrufe (Konzept §13a, WP-409).

`grow.ai_coach_cost_limit_eur` — Monatslimit je Grow, `NULL` erbt die Instanz-Vorgabe
(`Settings.ai_coach_cost_limit_eur_default`), siehe `grow/models.py::Grow.
ai_coach_cost_limit_eur`. `ai_usage.input_tokens`/`output_tokens`/`estimated_cost_eur` —
Tokenverbrauch und geschätzte Kosten je Aufruf, siehe `ai/usage.py::AIUsage`.

Revision ID: 0061_ai_coach_cost
Revises: 0060_device_excluded_automation
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0061_ai_coach_cost"
down_revision: str | None = "0060_device_excluded_automation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("grow", sa.Column("ai_coach_cost_limit_eur", sa.Float(), nullable=True))
    op.add_column("ai_usage", sa.Column("input_tokens", sa.Integer(), nullable=True))
    op.add_column("ai_usage", sa.Column("output_tokens", sa.Integer(), nullable=True))
    op.add_column("ai_usage", sa.Column("estimated_cost_eur", sa.Numeric(10, 6), nullable=True))


def downgrade() -> None:
    op.drop_column("ai_usage", "estimated_cost_eur")
    op.drop_column("ai_usage", "output_tokens")
    op.drop_column("ai_usage", "input_tokens")
    op.drop_column("grow", "ai_coach_cost_limit_eur")
