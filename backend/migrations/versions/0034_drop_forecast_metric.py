"""Tabelle der Prognosegüte entfernen (WP-121).

Die Kurzfrist-Prognose ist raus — sie war an echter Hardware messbar schlechter als die
Faustregel „es bleibt, wie es ist" (Skill -1,5 bei der Temperatur, -3,5 bei der Feuchte).
Diese Tabelle hielt ihre gemessene Güte fest und hat ohne sie keinen Gegenstand mehr.

**Gelöscht, nicht stehengelassen** — auf Wunsch des Benutzers („räum den Code aber dazu
sauber auf, nicht nur ausblenden"), und aus demselben Grund wie bei „Optimierung" in
WP-108: eine Tabelle, die niemand mehr füllt, sieht bei der nächsten Durchsicht aus wie
ein vergessenes Feature und kostet jemanden eine halbe Stunde.

**Der Rückweg ist ehrlich einer.** `downgrade` legt die Tabelle wieder an, aber leer —
die gemessenen Güten sind weg. Das ist vertretbar: sie beschreiben ein Verfahren, das es
nicht mehr gibt, und eine neue Prognose müsste ihre Güte ohnehin neu messen.

Revision ID: 0034_drop_forecast_metric
Revises: 0033_app_setting
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034_drop_forecast_metric"
down_revision: str | None = "0033_app_setting"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("forecast_metric")


def downgrade() -> None:
    op.create_table(
        "forecast_metric",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("grow_id", sa.String(36), nullable=False),
        sa.Column("quantity", sa.String(48), nullable=False),
        sa.Column("horizon_s", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(32), nullable=False),
        sa.Column("mae", sa.Float(), nullable=False),
        sa.Column("bias", sa.Float(), nullable=False),
        sa.Column("baseline_mae", sa.Float(), nullable=False),
        sa.Column("samples", sa.Integer(), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_to", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("extra", sa.JSON(), nullable=False),
        sa.UniqueConstraint(
            "grow_id", "quantity", "horizon_s", "method", name="uq_forecast_metric_subject"
        ),
    )
