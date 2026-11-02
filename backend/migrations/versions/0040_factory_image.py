"""Factory-Image im Firmware-Release-Katalog (WP-166b1).

**Der Katalog kannte bisher nur eine Datei je Release**, und das war das Anwendungs-Image
für den OTA-Weg. Es setzt voraus, dass auf dem Board bereits ein Bootloader und eine
Partitionstabelle liegen — ein fabrikneuer ESP32 hat beides nicht. Ohne ein zweites Bild
derselben Version gibt es nichts, was sich auf ein leeres Board schreiben liesse, und damit
keinen Weg, einen Node ohne Entwicklerrechner in Betrieb zu nehmen (WP-166, ADR-0024).

**Alle drei Spalten sind nullable, und das bleibt so.** Ein Release ohne Factory-Image ist
ein gültiges Update-Release; es taugt nur nicht zur Erstinbetriebnahme. Die Spalten zur
Pflicht zu machen hiesse, jedes bestehende Release rückwirkend für ungültig zu erklären —
und das wäre für den einzigen Zweck, den sie heute erfüllen, ohne Not.

**Keine Signaturspalte.** Beim OTA-Weg trägt die Signatur die ganze Sicherheit: der Node
lädt über ein Netz, dem er nicht traut. Das Factory-Image schreibt der Hub über ein Kabel;
dazwischen liegt niemand. Und prüfen könnte es ohnehin niemand — ein leerer ESP32 hat keine
Firmware, die etwas prüft.

Revision ID: 0040_factory_image
Revises: 0039_substratfeuchte_baender
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0040_factory_image"
down_revision: str | None = "0039_substratfeuchte_baender"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("firmware_release", sa.Column("factory_binary", sa.LargeBinary(), nullable=True))
    op.add_column("firmware_release", sa.Column("factory_size_bytes", sa.Integer(), nullable=True))
    op.add_column(
        "firmware_release",
        sa.Column("factory_checksum_sha256", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("firmware_release", "factory_checksum_sha256")
    op.drop_column("firmware_release", "factory_size_bytes")
    op.drop_column("firmware_release", "factory_binary")
