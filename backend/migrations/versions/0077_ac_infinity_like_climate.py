"""Abluft und Befeuchter wie der AC-Infinity-KI-Modus fahren (WP-546).

Grundlage: Verlaufsprotokoll und Geräteeinstellungen des AC-Infinity-Controllers vom 10.10.
Abluft hält Stufe 3 (MIN-Stufe) und regelt bei weitem Zielband kaum, der Befeuchter pulst auf
fester Stufe. Je Grow wird `ai_mode_config` ergänzt — **bereits gesetzte Schlüssel bleiben**
(`neu || alt`) —, und die Abluft-Obergrenze 90 % wird auf 80 % (AC-MAX-Stufe 8) gesenkt.
Wirkt erst nach Neuaufbau des Regelsatzes (KI-Modus aus/ein).

Revision ID: 0077_ac_infinity_like_climate
Revises: 0076_humidifier_percent_interval
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0077_ac_infinity_like_climate"
down_revision: str | None = "0076_humidifier_percent_interval"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

KEYS = (
    '{"exhaust_base_output": 30.0, "humidity_boost_output": 30.0, '
    '"temperature_futile_output": 30.0, "temperature_tolerance": 1.0, '
    '"humidifier_mode": "stage", "humidifier_stage_output": 50.0}'
)


def upgrade() -> None:
    op.execute(f"UPDATE grow SET ai_mode_config = '{KEYS}'::jsonb || ai_mode_config::jsonb")
    op.execute("UPDATE device SET max_output = 80 WHERE role::text = 'EXHAUST' AND max_output = 90")


def downgrade() -> None:
    op.execute(
        "UPDATE grow SET ai_mode_config = ai_mode_config::jsonb - 'exhaust_base_output' "
        "- 'humidity_boost_output' - 'temperature_futile_output' - 'temperature_tolerance' "
        "- 'humidifier_mode' - 'humidifier_stage_output'"
    )
    op.execute("UPDATE device SET max_output = 90 WHERE role::text = 'EXHAUST' AND max_output = 80")
