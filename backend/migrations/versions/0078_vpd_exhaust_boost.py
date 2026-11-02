"""Abluft hoch bei zu niedrigem VPD einschalten (WP-546b).

Je Grow `ai_mode_config.vpd_boost_output = 60` (Stufe 6) — der AC-Infinity-Controller hob die
Abluft in der Dunkelphase bei zu niedrigem VPD schrittweise bis Stufe 8. Bereits gesetzte
Werte bleiben (`neu || alt`). Wirkt nach Neuaufbau des Regelsatzes (KI-Modus aus/ein).

Revision ID: 0078_vpd_exhaust_boost
Revises: 0077_ac_infinity_like_climate
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0078_vpd_exhaust_boost"
down_revision: str | None = "0077_ac_infinity_like_climate"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE grow SET ai_mode_config = '{\"vpd_boost_output\": 60.0}'::jsonb "
        "|| ai_mode_config::jsonb"
    )


def downgrade() -> None:
    op.execute("UPDATE grow SET ai_mode_config = ai_mode_config::jsonb - 'vpd_boost_output'")
