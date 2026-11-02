"""Gemessene Prognosegüte (WP-021a, Spec §30).

**Eine Prognose ohne gemessenen Fehler ist eine Behauptung.** Diese Tabelle ist der Grund,
warum das Verfahren überhaupt behaupten darf, besser zu sein als „der Wert bleibt, wie er
ist": `baseline_mä` steht neben `mä`, auf denselben Punkten gerechnet.

Eine Zeile je Grow, Messgröße, Horizont und Verfahren — **`unique`**, weil eine Güte kein
Verlauf ist: der nächste Backtest ersetzt den vorigen. Wer die Entwicklung über Monate
sehen will, braucht eine bewusste Entscheidung darüber, was verglichen wird (andere Phase,
andere Geräte, anderes Wetter), und die fällt nicht als Nebenwirkung einer Zeile pro Lauf.

Die Werte in `ai/forecast.py` (`DAMPING`, `TREND_GAIN`) stammen aus Simulationsdaten. Diese
Tabelle ist der Weg, sie mit den Daten einer echten Anlage nachzurechnen.

Revision ID: 0012_forecast_metric
Revises: 0011_insight
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_forecast_metric"
down_revision: str | None = "0011_insight"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "forecast_metric",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("quantity", sa.String(length=64), nullable=False),
        sa.Column("horizon_s", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(length=32), nullable=False),
        sa.Column("samples", sa.Integer(), nullable=False),
        sa.Column("mae", sa.Float(), nullable=False),
        sa.Column("bias", sa.Float(), nullable=False),
        sa.Column("baseline_mae", sa.Float(), nullable=False),
        # Abgeleitet aus mä und baseline_mä, trotzdem gespeichert: die API sortiert und
        # filtert danach, und `1 - mä/baseline_mä` in jeder Abfrage neu zu schreiben ist
        # die Art von Verdopplung, bei der irgendwann zwei Formeln existieren. NULL, wenn der
        # Maßstab fehlerfrei war — „um wie viel besser als perfekt" ist keine Frage.
        sa.Column("skill", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(length=24), nullable=False, server_default=""),
        sa.Column("window_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.UniqueConstraint(
            "grow_id",
            "quantity",
            "horizon_s",
            "method",
            name="uq_forecast_metric_subject",
        ),
    )


def downgrade() -> None:
    op.drop_table("forecast_metric")
