"""Feedback und Erkennungsversion an Insights (WP-244, Produktkonzept PI-07).

`acknowledge()` (WP-020a) hielt bisher nur „jemand hat das gesehen" fest — kein Urteil
über den Hinweis selbst. PI-07 verlangt „bestätigen, verwerfen oder kommentieren" **und**
dass das Feedback mit einer Modell-/Softwareversion gespeichert wird. `engine_version`
trägt die Version der Erkennung, die den Insight zuletzt bestätigt hat; die drei
`feedback_*`-Spalten das Urteil selbst.

Revision ID: 0054_insight_feedback
Revises: 0053_forecast
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0054_insight_feedback"
down_revision: str | None = "0053_forecast"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "insight",
        sa.Column(
            "engine_version", sa.String(length=32), server_default="insights_v1", nullable=False
        ),
    )
    op.add_column("insight", sa.Column("feedback_helpful", sa.Boolean(), nullable=True))
    op.add_column("insight", sa.Column("feedback_comment", sa.Text(), nullable=True))
    op.add_column("insight", sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("insight", "feedback_at")
    op.drop_column("insight", "feedback_comment")
    op.drop_column("insight", "feedback_helpful")
    op.drop_column("insight", "engine_version")
