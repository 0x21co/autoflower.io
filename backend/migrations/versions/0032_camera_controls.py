"""Bildeinstellungen je Kamera, für Tag und Nacht getrennt (WP-115).

**Warum eigene Spalten und nicht `driver_config`.** Dort stünde die Belichtung neben der
Kamerakennung und der Auflösung, also neben Angaben, die man einmal einträgt und nie
wieder anfasst. Die Bildeinstellungen sind das Gegenteil: sie werden beim Einrichten
gesucht, später nachjustiert und vom automatischen Einmessen überschrieben. Getrennte
Spalten machen sichtbar, dass hier zwei verschiedene Dinge liegen, und ein
Einrichtungsfehler an der Belichtung kann die Kamerakennung nicht mitreissen.

**Warum zwei Sätze.** Für „LED-Vollbeleuchtung" und „Restlicht" gelten völlig
verschiedene Werte, und eine Anlage fährt beides täglich. Ein einzelner Satz hiesse: für
eine der beiden Tageszeiten ist das Bild immer falsch. Welcher Satz gilt, entscheidet
dasselbe Nachtfenster, das seit WP-105 schon die Nachtruhe steuert — nicht ein zweites,
das man getrennt pflegen müsste.

Leer heisst „nichts setzen": eine Kamera ohne Einträge verhält sich wie vor diesem
Paket, mit ihrer eigenen Automatik.

Revision ID: 0032_camera_controls
Revises: 0031_derived_metric_aggregates
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0032_camera_controls"
down_revision: str | None = "0031_derived_metric_aggregates"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "camera",
        sa.Column("controls", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.add_column(
        "camera",
        sa.Column("controls_night", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )


def downgrade() -> None:
    op.drop_column("camera", "controls_night")
    op.drop_column("camera", "controls")
