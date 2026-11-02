"""PTZ-Befehl je Kamera (WP-548, Spec §26).

Zwei nullable Spalten, dasselbe Muster wie `capture_requested_at` (WP-233): ein
Zeitstempel statt eines Zustands. `ptz_command` traegt nur den zuletzt angeforderten
Befehl (`{"pan": "left", ...}` oder `{"preset": n}`), `ptz_command_requested_at` sagt
wann. Der Edge Node vergleicht nur gegen seinen zuletzt ausgefuehrten Stand; die Anlage
schreibt und wartet auf keine Bestaetigung.

Kein Feld fuer die aktuelle PTZ-Position — VISCA meldet sie nicht zuverlaessig zurueck,
ein gespeicherter Stand waere eine zweite, oft falsche Wahrheit.

Revision ID: 0081_camera_ptz_command
Revises: 0080_exhaust_tolerance_wide
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0081_camera_ptz_command"
down_revision: str | None = "0080_exhaust_tolerance_wide"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("camera", sa.Column("ptz_command", postgresql.JSONB(), nullable=True))
    op.add_column(
        "camera",
        sa.Column("ptz_command_requested_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("camera", "ptz_command_requested_at")
    op.drop_column("camera", "ptz_command")
