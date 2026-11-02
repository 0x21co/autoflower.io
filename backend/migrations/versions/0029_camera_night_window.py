"""Nachtruhe je Kamera: in dieser Zeit wird nicht aufgenommen (WP-105, Spec §26).

**Der Anlass ist ein Praxisfall:** in der Dunkelphase liefert eine Webcam ohne Infrarot
ein schwarzes Bild. Es kostet Platz, steht im Zeitraffer als Loch und macht den Vergleich
zweier Tage schlechter, statt ihn zu ergaenzen.

Drei Spalten statt einer Zeichenkette: `night_skip_enabled` trennt „eingerichtet" von
„eingeschaltet". Wer die Nachtruhe voruebergehend aussetzt, soll die Zeiten nicht neu
eintippen muessen — und wer sie eintraegt, hat sie nicht schon damit aktiviert.

`TIME ohne Zeitzone` und **Ortszeit**, dieselbe Wahl wie bei `reference_hour`: „ab 22 Uhr"
heisst 22 Uhr vor Ort. In UTC gespeichert wanderte das Fenster mit der Sommerzeit, und
zweimal im Jahr faenden Aufnahmen genau eine Stunde daneben statt.

Zwei Bedingungen in der Datenbank, weil eine halbe Einstellung schlimmer ist als keine:
eingeschaltet ohne Zeiten waere ein Schalter ohne Wirkung, und `start = end` waere
entweder „nie" oder „immer" — beides geraten (dieselbe Ueberlegung wie bei
`automation/lighting.py:_window_is_usable`).

Revision ID: 0029_camera_night_window
Revises: 0028_cost_amount_numeric
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0029_camera_night_window"
down_revision: str | None = "0028_cost_amount_numeric"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "camera",
        sa.Column("night_skip_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("camera", sa.Column("night_start", sa.Time(), nullable=True))
    op.add_column("camera", sa.Column("night_end", sa.Time(), nullable=True))
    op.create_check_constraint(
        "camera_night_window_complete",
        "camera",
        "NOT night_skip_enabled OR (night_start IS NOT NULL AND night_end IS NOT NULL)",
    )
    op.create_check_constraint(
        "camera_night_window_not_degenerate",
        "camera",
        "night_start IS NULL OR night_end IS NULL OR night_start <> night_end",
    )


def downgrade() -> None:
    op.drop_constraint("camera_night_window_not_degenerate", "camera", type_="check")
    op.drop_constraint("camera_night_window_complete", "camera", type_="check")
    op.drop_column("camera", "night_end")
    op.drop_column("camera", "night_start")
    op.drop_column("camera", "night_skip_enabled")
