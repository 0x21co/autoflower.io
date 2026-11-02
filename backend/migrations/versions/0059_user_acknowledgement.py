"""Akzeptierte Probleme in Insights (WP-380a).

Neue, generische Tabelle statt eines Felds je Modell (Alert/Insight/Recommendation/
Forecast) -- damit ein kuenftiger Verwendungszweck mit derselben Form (z. B. "So
lassen" bei optionalen Hinweisen, REGELBETRIEB_UX_KONZEPT.md Abschnitt 4.3) dieselbe
Tabelle mitnutzen kann. Nicht zu verwechseln mit dem in Migration 0058 entfernten
wirkungslosen ``acknowledged_at`` -- diese Tabelle wird aktiv abgefragt, nicht nur
angezeigt.

Revision ID: 0059_user_acknowledgement
Revises: 0058_drop_acknowledged_at
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0059_user_acknowledgement"
down_revision: str | None = "0058_drop_acknowledged_at"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACKNOWLEDGEMENT_SUBJECT = postgresql.ENUM(
    "ALERT",
    "RECOMMENDATION",
    "FORECAST",
    "INSIGHT",
    name="acknowledgement_subject",
    create_type=False,
)
"""Grossschreibung wie bei allen anderen `Enum(...)`-Spalten dieses Projekts: SQLAlchemy
bindet ohne `values_callable` den *Namen* des Python-Enum-Members, nicht seinen Wert
(siehe `insight_kind` in `0011_insight.py`/`0049_insight_multivariate_kinds.py`)."""


def upgrade() -> None:
    ACKNOWLEDGEMENT_SUBJECT.create(op.get_bind(), checkfirst=True)
    op.create_table(
        "user_acknowledgement",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("subject_kind", ACKNOWLEDGEMENT_SUBJECT, nullable=False),
        sa.Column("subject_id", sa.String(length=64), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "state_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "grow_id", "subject_kind", "subject_id", name="uq_user_acknowledgement_subject"
        ),
    )
    op.create_index("ix_user_acknowledgement_grow_id", "user_acknowledgement", ["grow_id"])


def downgrade() -> None:
    op.drop_index("ix_user_acknowledgement_grow_id", table_name="user_acknowledgement")
    op.drop_table("user_acknowledgement")
    ACKNOWLEDGEMENT_SUBJECT.drop(op.get_bind(), checkfirst=True)
