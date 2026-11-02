"""Acknowledge-Funktion fuer Alerts und Insights entfernt (WP-372).

Ein Alert oder Insight, das jemand "gesehen" hat, blieb bisher trotzdem offen bis
die Anlage selbst den Zustand als vorbei erkennt -- `acknowledged_at` hatte damit
keine Auswirkung auf irgendeine Entscheidung, weder in der Engine noch in der
Analyse. Reine Dokumentation ohne Wirkung, mit eigenem Endpunkt und eigener
Oberflaeche auf beiden Seiten. Beide Spalten und die dazugehoerigen
`POST .../acknowledge`-Endpunkte werden entfernt.

Revision ID: 0058_drop_acknowledged_at
Revises: 0057_recommendation_superseded
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0058_drop_acknowledged_at"
down_revision: str | None = "0057_recommendation_superseded"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("alert", "acknowledged_at")
    op.drop_column("insight", "acknowledged_at")


def downgrade() -> None:
    op.add_column("alert", sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "insight", sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True)
    )
