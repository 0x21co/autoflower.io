"""Mindestschaltzeit auch für Luftbefeuchter im Prozent-Modus (WP-539).

Der Befeuchter `luftbefeuchterdimmer` (AC-Infinity-Port, Prozent-Modus, `min_switch_interval_s`
0) wechselte zwischen dem 22.09. und dem 02.10. über 4.000-mal zwischen 0 und Stufe 1 —
meist im Minutentakt. Die Sperre aus WP-444 galt nur für Ein/Aus-Befeuchter. Vorhandene
Prozent-Befeuchter mit Wert 0 bekommen jetzt ebenfalls 600 s; ein bewusst gesetzter Wert
(> 0) bleibt unangetastet, je Gerät weiter änderbar.

Revision ID: 0076_humidifier_percent_interval
Revises: 0075_clear_night_humidity
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0076_humidifier_percent_interval"
down_revision: str | None = "0075_clear_night_humidity"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INTERVAL_S = 600


def upgrade() -> None:
    op.execute(
        f"UPDATE device SET min_switch_interval_s = {INTERVAL_S} "
        "WHERE role::text = 'HUMIDIFIER' AND control_mode::text = 'PERCENT' "
        "AND min_switch_interval_s = 0"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE device SET min_switch_interval_s = 0 "
        "WHERE role::text = 'HUMIDIFIER' AND control_mode::text = 'PERCENT' "
        f"AND min_switch_interval_s = {INTERVAL_S}"
    )
