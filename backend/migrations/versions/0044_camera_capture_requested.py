"""Ein angefordertes Testfoto an der Kamera (WP-233, ADR-0029).

**Ein Zeitstempel und kein Schalter.** Ein `capture_requested: bool` muesste von zwei
Seiten geschrieben werden — die Oberflaeche setzt ihn, der Node loescht ihn nach der
Aufnahme —, und ein Node, der die Loeschung nicht mehr absetzen kann, nimmt dann in jeder
Runde erneut auf. Ein Zeitstempel wird **nur** von der Anlage geschrieben; der Node
merkt sich lokal, welchen er zuletzt erledigt hat, und vergleicht. Damit hat der
schreibende Weg genau eine Richtung (ADR-0029).

`NULL` heisst: nie eines angefordert.

Revision ID: 0044_camera_capture_requested
Revises: 0043_node_broker_konto
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0044_camera_capture_requested"
down_revision: str | None = "0043_node_broker_konto"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "camera",
        sa.Column("capture_requested_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("camera", "capture_requested_at")
