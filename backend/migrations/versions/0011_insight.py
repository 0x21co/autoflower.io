"""Insights (WP-020a, Spec §29).

Eine Beobachtung, keine Aktion. §29 verlangt, dass die Anlage ungewöhnliche Muster
**erkennt**; was daraus folgt, entscheiden Empfehlungen (§31) und die Autonomie-Level (§3) —
nie dieses Modul.

**Ein anhaltender Zustand ist ein Insight**, darum `first_seen_at`, `last_seen_at` und
`occurrences` statt einer Zeile je Zyklus. Die Lehre aus WP-042, wo 7.800 gleiche
Audit-Einträge an einem Tag entstanden sind — diesmal von Anfang an.

`evidence` trägt die Zahlen (§55). „RH steigt ungewöhnlich schnell" ohne Zahlen ist eine
Behauptung; mit „+4,2 %/10 min, üblich sind 0,8 ± 0,5" kann jemand widersprechen.

`resolved_at` statt Löschen: dass etwas aufgefallen ist, bleibt Teil der Geschichte des
Grows (§41).

Revision ID: 0011_insight
Revises: 0010_realtime_aggregates
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_insight"
down_revision: str | None = "0010_realtime_aggregates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "insight",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "RATE",
                "SENSOR_DISAGREEMENT",
                "NO_EFFECT",
                "ENERGY_DRIFT",
                name="insight_kind",
            ),
            nullable=False,
        ),
        sa.Column("subject", sa.String(length=120), nullable=False),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurrences", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_insight_grow_time", "insight", ["grow_id", "first_seen_at"])
    # Der Index für die Entprellung: „gibt es dazu schon einen offenen?" ist die Abfrage,
    # die in jedem Zyklus läuft.
    op.create_index("ix_insight_open", "insight", ["grow_id", "kind", "subject", "resolved_at"])


def downgrade() -> None:
    op.drop_index("ix_insight_open", table_name="insight")
    op.drop_index("ix_insight_grow_time", table_name="insight")
    op.drop_table("insight")
    sa.Enum(name="insight_kind").drop(op.get_bind())
