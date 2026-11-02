"""Kennung der Aufnahme am Bild — die Idempotenz des Edge-Ingest (WP-216).

Ein Camera Edge Node vergibt die `capture_id`, **bevor** er den ersten Uploadversuch
macht (`CAMERA_EDGE_NODE.md` §12), und schickt sie bei jeder Wiederholung mit. Eine
Antwort, die auf dem Rückweg verlorengeht, ist bei einem Gerät am Mobilfunk der
Normalfall: der Node hat dann ein bestätigtes Bild in der Warteschlange stehen und
schickt es erneut.

**Die Eindeutigkeit gehört in die Datenbank, nicht in den Endpunkt.** Zwei Wiederholungen
können gleichzeitig ankommen; ein „gibt es das schon?" vor dem Einfügen ist dann in
beiden Anfragen negativ, und danach liegt dasselbe Bild zweimal in der Timeline. Der
Endpunkt fängt den Konflikt ab und antwortet mit dem Datensatz, der schon da ist.

**Nullable, und das bleibt so.** Ein Bild von Hand und die Intervallaufnahme des Hubs
haben keine `capture_id` — sie entstehen dort, wo sie gespeichert werden, und brauchen
keine Kennung gegen doppeltes Senden. Postgres erlaubt mehrere `NULL` unter einer
`unique`-Bedingung; das ist die Eigenschaft, auf der diese Migration steht.

Revision ID: 0042_image_capture_id
Revises: 0041_node_mac_und_inbetriebnahme
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0042_image_capture_id"
down_revision: str | None = "0041_node_mac_und_inbetriebnahme"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("image", sa.Column("capture_id", sa.String(length=64), nullable=True))
    op.create_unique_constraint("uq_image_capture_id", "image", ["capture_id"])


def downgrade() -> None:
    op.drop_constraint("uq_image_capture_id", "image", type_="unique")
    op.drop_column("image", "capture_id")
