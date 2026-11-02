"""`image.canopy_evaluated_at` — welche Bilder schon auf canopy_cover geprüft sind.

Ein Zeitstempel statt einer zweiten Tabelle (anders als `image_observation` für die
KI-Bildauswertung): canopy_cover ist eine deterministische Messung mit festem
Algorithmus, kein Modell mit mehreren möglichen Aussagen über dieselbe Aufnahme. Ein
Versuch pro Bild genügt, ein Zeitstempel an der Zeile reicht (WP-237/246).

`NULL` heisst: noch nicht versucht. Ein partieller Index nur auf `NULL`-Werte, weil
genau das die Abfrage ist, die `CanopyScheduler` stellt — und die Tabelle wächst mit
jeder Aufnahme (ADR-0009).

Revision ID: 0047_image_canopy_evaluated_at
Revises: 0046_thermal_capture
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0047_image_canopy_evaluated_at"
down_revision: str | None = "0046_thermal_capture"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "image", sa.Column("canopy_evaluated_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute(
        "CREATE INDEX ix_image_canopy_pending ON image (captured_at) "
        "WHERE canopy_evaluated_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX ix_image_canopy_pending")
    op.drop_column("image", "canopy_evaluated_at")
