"""Node über seine MAC vorablegen und die Inbetriebnahme belegen (WP-166b2).

**Ein Node hatte bisher keine Kennung, die vor seiner ersten Meldung existiert.** Die
Primärschlüssel-ID wird beim Einrichten frei gewählt, `firmware_version` und `ip_address`
kommen aus dem Heartbeat — alles davon setzt voraus, dass der Node schon läuft. Genau das
ist beim Flashen am Kabel nicht der Fall: dort steht das Board vor einem, und die einzige
Kennung, die es hat, ist seine MAC.

`mac_address` ist eindeutig, weil zwei Node-Einträge für dasselbe Board zwei Wahrheiten über
ein Gerät wären. Sie bleibt **nullable**: alles, was nicht über das Kabel eingerichtet wurde
(Simulation, Nodes aus der Zeit davor, ein Node, der sich einfach beim Broker meldet), hat
keine — die Spalte ist ein Ergebnis, kein Pflichtfeld.

`provisioned_at` beantwortet zusammen mit `last_seen_at` die Frage, an der der ganze Vorgang
hängt: **ist der Node angekommen?** Gesetzt und `last_seen_at IS NULL` heisst „beschrieben,
aber noch nie gemeldet" — und das ist der Zustand, in dem ein Flash-Vorgang fehlschlägt, ohne
dass es jemand merkt. Ein Flash-Vorgang ohne Rückmeldung lässt den Benutzer im Dunkeln, und
genau dort bricht es ab (WP-166, Akzeptanzkriterium 3).

Revision ID: 0041_node_mac_und_inbetriebnahme
Revises: 0040_factory_image
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041_node_mac_und_inbetriebnahme"
down_revision: str | None = "0040_factory_image"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("node", sa.Column("mac_address", sa.String(length=17), nullable=True))
    op.add_column("node", sa.Column("provisioned_at", sa.DateTime(timezone=True), nullable=True))
    # **Eindeutig, aber nicht über die leeren Werte.** In PostgreSQL zählt `NULL` in einem
    # UNIQUE-Index nicht als Dublette — beliebig viele Nodes ohne MAC sind also erlaubt, zwei
    # mit derselben nicht. Genau das ist gewollt.
    op.create_unique_constraint("uq_node_mac_address", "node", ["mac_address"])


def downgrade() -> None:
    op.drop_constraint("uq_node_mac_address", "node", type_="unique")
    op.drop_column("node", "provisioned_at")
    op.drop_column("node", "mac_address")
