"""Mindestschaltzeit für vorhandene Luftbefeuchter (WP-444).

Ein Ein/Aus-Luftbefeuchter ohne Mindestschaltzeit taktete auf der Anlage site-001 im
Rhythmus des Regelzyklus (alle ~5 min an/aus, über 100 Schaltungen am Tag). Vorhandene
Luftbefeuchter mit Wert 0 bekommen `DEFAULT_MIN_SWITCH_INTERVAL_S[HUMIDIFIER]` (600 s).
Ein bewusst gesetzter Wert (> 0) bleibt unangetastet; je Gerät weiter änderbar.

Revision ID: 0070_humidifier_switch_interval
Revises: 0069_remove_ai_surfaces
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0070_humidifier_switch_interval"
down_revision: str | None = "0069_remove_ai_surfaces"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INTERVAL_S = 600


def upgrade() -> None:
    op.execute(
        f"UPDATE device SET min_switch_interval_s = {INTERVAL_S} "
        "WHERE role::text = 'HUMIDIFIER' AND control_mode::text = 'ON_OFF' "
        "AND min_switch_interval_s = 0"
    )


def downgrade() -> None:
    op.execute(
        f"UPDATE device SET min_switch_interval_s = 0 "
        f"WHERE role::text = 'HUMIDIFIER' AND control_mode::text = 'ON_OFF' "
        f"AND min_switch_interval_s = {INTERVAL_S}"
    )
