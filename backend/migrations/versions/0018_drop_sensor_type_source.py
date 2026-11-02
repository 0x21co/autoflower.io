"""`sensor_type.source` wieder entfernen (WP-033c, Nachtrag).

**Die Spalte war eine Verdopplung, und zwar genau die Art, vor der dieses Projekt an einem
Dutzend Stellen warnt.** `sensor_type` hat seit dem ersten Datenmodell zwei Felder für diese
Frage:

* `is_builtin` — ob der Typ mitgeliefert ist,
* `plugin` — „Name des liefernden Plugins, leer bei mitgelieferten Typen (Spec §60)".

Der Kommentar an `plugin` beschreibt seit WP-003 wortwörtlich das, wofür ich in Migration
0017 eine dritte Spalte angelegt habe. Zwei Quellen für dieselbe Wahrheit sind eine zu viel —
und die falsche steht dann irgendwann in einer Antwort.

**Aufgefallen ist es beim Frischtest**, nicht beim Schreiben: eine leere Datenbank, `alembic
upgrade head`, Start — und im Fehlertext stand die SELECT-Liste mit `source`, `is_builtin` und
`plugin` nebeneinander.

Revision ID: 0018_drop_sensor_type_source
Revises: 0017_sensor_type_source
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0018_drop_sensor_type_source"
down_revision: str | None = "0017_sensor_type_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Was 0017 gesetzt hat, in die vorhandenen Felder überführen — sonst ginge die Herkunft
    # der Typen verloren, die zwischen den beiden Migrationen angelegt wurden.
    op.execute(
        """
        UPDATE sensor_type
           SET plugin = source, is_builtin = false
         WHERE source IS NOT NULL AND source <> 'builtin' AND plugin IS NULL
        """
    )
    op.drop_column("sensor_type", "source")


def downgrade() -> None:
    op.add_column(
        "sensor_type",
        sa.Column("source", sa.String(length=64), server_default="builtin", nullable=False),
    )
    op.execute("UPDATE sensor_type SET source = COALESCE(plugin, 'builtin')")
