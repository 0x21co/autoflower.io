"""Abluft regelt erst weit über dem Ziel (WP-546d).

Live am 10.10.: mit Toleranz 1,0 K (Kante 26 °C) lief die Abluft bei 27 °C dauerhaft auf 80 %,
der AC-Infinity-Controller blieb bei Stufe 3. Toleranz 3,0 K (Kante 28 °C, über dem
Phasen-Maximum 27 °C): die Temperatur führt die Abluft nicht mehr, die VPD-Regel schon.
Überschreibt den Wert aus 0077. Wirkt nach Neuaufbau des Regelsatzes (KI-Modus aus/ein).

Revision ID: 0080_exhaust_tolerance_wide
Revises: 0079_humidifier_vpd_stage
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0080_exhaust_tolerance_wide"
down_revision: str | None = "0079_humidifier_vpd_stage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE grow SET ai_mode_config = jsonb_set(ai_mode_config::jsonb, "
        "'{temperature_tolerance}', '3.0') "
        "WHERE (ai_mode_config::jsonb ->> 'temperature_tolerance')::float = 1.0"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE grow SET ai_mode_config = jsonb_set(ai_mode_config::jsonb, "
        "'{temperature_tolerance}', '1.0') "
        "WHERE (ai_mode_config::jsonb ->> 'temperature_tolerance')::float = 3.0"
    )
