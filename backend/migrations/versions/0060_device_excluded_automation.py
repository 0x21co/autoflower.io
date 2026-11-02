"""`device.excluded_from_automation` — dauerhaftes „nicht für Klima-Automatik
verwenden" (WP-376a, `docs/product/REGELBETRIEB_UX_KONZEPT.md` Abschnitt 6).

Bisher konnte ein Gerät nur "noch keine Rolle" sein (`role IS NULL`) — das vermischte
zwei verschiedene Aussagen: "noch nicht entschieden" und "bewusst nicht verwendet". Ohne
eine eigene, gespeicherte Spalte müsste die Oberfläche diese Entscheidung clientseitig
wegklicken, und sie wäre nach dem nächsten Laden wieder da. Siehe `devices/models.py`,
`Device.excluded_from_automation`, für die volle Begründung inklusive der Entscheidung,
die Kombination mit gesetzter `role` als Fehler statt als Vorrang zu behandeln.

Revision ID: 0060_device_excluded_automation
Revises: 0059_user_acknowledgement
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0060_device_excluded_automation"
down_revision: str | None = "0059_user_acknowledgement"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "device",
        sa.Column(
            "excluded_from_automation",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("device", "excluded_from_automation")
