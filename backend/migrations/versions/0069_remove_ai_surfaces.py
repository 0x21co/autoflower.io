"""Bildauswertung und Empfehlungs-Erklärung entfernt (WP-440).

Der Grow Coach ist die einzige KI-Fläche. Entfernt werden

* die Tabelle `image_observation` (Ergebnisse der KI-Bildauswertung, `0035`ff.) und
* die Spalten `recommendation.erklaerung` und `recommendation.erklaerung_herkunft`
  (Modell-Umformulierung einer Empfehlung, `0038`).

**Nicht umkehrbar:** die Inhalte gehen verloren. Die alten `ai_usage`-Zeilen bleiben bestehen
(sie tragen nur die Flächenbezeichnung und sind reine Zähler).

Revision ID: 0069_remove_ai_surfaces
Revises: 0068_remove_seed_knowledge
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0069_remove_ai_surfaces"
down_revision: str | None = "0068_remove_seed_knowledge"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS image_observation CASCADE")
    op.drop_column("recommendation", "erklaerung_herkunft")
    op.drop_column("recommendation", "erklaerung")


def downgrade() -> None:
    raise NotImplementedError(
        "Bildauswertung und Empfehlungs-Erklärung (WP-440) sind entfernt worden; ihre Daten "
        "lassen sich aus dieser Migration nicht wiederherstellen."
    )
