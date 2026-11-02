"""Befeuchter nach dem VPD schalten statt nach der Feuchte (WP-546c).

Live am 10.10.: bei 27 °C lag der VPD mit 1,6 kPa über dem Maximum (1,5), die relative Feuchte
aber im Band — das Feuchteband war für die Zieltemperatur gerechnet. Der AC-Infinity-Controller
schaltet seinen Befeuchter nach dem VPD. Grows mit `humidifier_mode = "stage"` bekommen `vpd_stage`.
Wirkt nach Neuaufbau des Regelsatzes (KI-Modus aus/ein).

Revision ID: 0079_humidifier_vpd_stage
Revises: 0078_vpd_exhaust_boost
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0079_humidifier_vpd_stage"
down_revision: str | None = "0078_vpd_exhaust_boost"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE grow SET ai_mode_config = jsonb_set(ai_mode_config::jsonb, "
        "'{humidifier_mode}', '\"vpd_stage\"') "
        "WHERE ai_mode_config::jsonb ->> 'humidifier_mode' = 'stage'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE grow SET ai_mode_config = jsonb_set(ai_mode_config::jsonb, "
        "'{humidifier_mode}', '\"stage\"') "
        "WHERE ai_mode_config::jsonb ->> 'humidifier_mode' = 'vpd_stage'"
    )
