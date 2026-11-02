"""Prognosen und Selbstbenotung (WP-243, Produktkonzept PI-06).

Eine Prognose ist eine überprüfbare Behauptung über die Zukunft: aus dem linearen
Trend einer Messgrösse wird ihr Wert in einer Stunde vorausgesagt und mit dem
Zielband verglichen, das zu diesem künftigen Zeitpunkt gelten wird. Später wird sie
rein rechnerisch mit der tatsächlichen Messung abgeglichen (`resolution`) — kein
Textmodell ist an dieser Bewertung beteiligt.

Revision ID: 0053_forecast
Revises: 0052_recommendation_rule
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0053_forecast"
down_revision: str | None = "0052_recommendation_rule"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "forecast",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=False),
        sa.Column("quantity", sa.String(length=48), nullable=False),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("method_version", sa.String(length=32), nullable=False),
        sa.Column("basis_value", sa.Float(), nullable=False),
        sa.Column("basis_measured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("trend_per_10min", sa.Float(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("horizon_minutes", sa.Integer(), nullable=False),
        sa.Column("target_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("predicted_value", sa.Float(), nullable=False),
        sa.Column("predicted_low", sa.Float(), nullable=False),
        sa.Column("predicted_high", sa.Float(), nullable=False),
        sa.Column("predicted_band_min", sa.Float(), nullable=True),
        sa.Column("predicted_band_max", sa.Float(), nullable=True),
        sa.Column("predicted_exit", sa.Boolean(), nullable=False),
        sa.Column(
            "resolution",
            sa.String(length=16),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolution_reason", sa.String(length=200), nullable=True),
        sa.Column("actual_value", sa.Float(), nullable=True),
        sa.Column("actual_measured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("actual_exit", sa.Boolean(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_forecast_grow_quantity_created", "forecast", ["grow_id", "quantity", "created_at"]
    )
    # Findet die fälligen Prognosen (`resolve_due`), ohne die ganze Tabelle zu lesen —
    # dieselbe Abfrage läuft bei jedem `generate()`-Aufruf.
    op.create_index("ix_forecast_due", "forecast", ["resolution", "target_at"])


def downgrade() -> None:
    op.drop_index("ix_forecast_due", table_name="forecast")
    op.drop_index("ix_forecast_grow_quantity_created", table_name="forecast")
    op.drop_table("forecast")
