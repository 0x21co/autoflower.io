"""Empfehlungen (WP-023a, Spec §55, §31).

Die Felder stehen **wörtlich** in §55: Title, Observation, Reasoning, Expected Result, Risk,
Confidence, Relevant Data, Status. Die Reihenfolge dort ist keine Willkür, sondern eine
Erzählung: was auffiel, warum es auffiel, was helfen soll, was dabei schiefgehen kann.

**`status` als Enum, nicht als Text.** §55 nennt sechs Werte und begründet sie im letzten
Satz: „Dadurch kann später gemessen werden, wie gut AI-Empfehlungen tatsächlich waren." Eine
Auswertung über eine Freitextspalte ist keine Auswertung — es reicht ein `Accepted` mit
grossem A, und die Zahl ist falsch, ohne dass es auffällt.

**`key` ist die Identität, nicht der Titel.** Eine Empfehlung, die alle zehn Minuten neu
entsteht, ist Rauschen; dieselbe Lehre wie bei den Insights (WP-020a) und beim Audit Log
(WP-042). Der Schlüssel ist zusammengesetzt aus Quelle und Gegenstand — der Titel enthält
Zahlen und ändert sich.

Revision ID: 0013_recommendation
Revises: 0012_forecast_metric
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_recommendation"
down_revision: str | None = "0012_forecast_metric"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "recommendation",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("key", sa.String(length=160), nullable=False),
        sa.Column("source", sa.String(length=32), nullable=False),
        # Die sechs Textfelder aus §55. `title` kurz, der Rest Freitext: eine Begründung,
        # die in 200 Zeichen passen muss, wird zur Behauptung.
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("observation", sa.Text(), nullable=False),
        sa.Column("reasoning", sa.Text(), nullable=False),
        sa.Column("expected_result", sa.Text(), nullable=False),
        sa.Column("risk", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column(
            "relevant_data",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "NEW",
                "ACCEPTED",
                "REJECTED",
                "EXECUTED",
                "SUCCESSFUL",
                "UNSUCCESSFUL",
                name="recommendation_status",
            ),
            nullable=False,
        ),
        sa.Column("status_note", sa.Text(), nullable=True),
        sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("occurrences", sa.Integer(), server_default=sa.text("1"), nullable=False),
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
    op.create_index(
        "ix_recommendation_grow_status", "recommendation", ["grow_id", "status", "last_seen_at"]
    )
    # Der Index für die Entprellung: „gibt es dazu schon eine offene?" läuft in jedem Zyklus.
    # Kein `unique`: eine abgelehnte Empfehlung bleibt stehen (§41), und dieselbe Sache darf
    # später wieder vorgeschlagen werden — sonst wäre „nein" für immer.
    op.create_index("ix_recommendation_open", "recommendation", ["grow_id", "key", "status"])


def downgrade() -> None:
    op.drop_index("ix_recommendation_open", table_name="recommendation")
    op.drop_index("ix_recommendation_grow_status", table_name="recommendation")
    op.drop_table("recommendation")
    sa.Enum(name="recommendation_status").drop(op.get_bind())
