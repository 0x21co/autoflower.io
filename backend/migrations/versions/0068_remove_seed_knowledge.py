"""Saatgut-Wissensbasis entfernt (WP-439).

Die Sortenzuordnung am Grow, die Suche, die Wissensbasis und der Sorten-Chat sind aus der
Anwendung entfernt. Diese Migration löscht die Spalten `grow.seed_identity_id` und
`grow.seed_identity_confirmed_at` sowie die Tabellen `seed_knowledge_claim`,
`seed_knowledge_source` und `seed_identity` samt ihrer Aufzählungstypen (Anlage: `0050`).

**Nicht umkehrbar:** die Daten gehen verloren. `downgrade` legt die leeren Strukturen wieder an
(damit ein Zurückrollen der Migrationskette möglich bleibt), nicht ihren Inhalt.

Revision ID: 0068_remove_seed_knowledge
Revises: 0067_output_hold
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0068_remove_seed_knowledge"
down_revision: str | None = "0067_output_hold"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_column("grow", "seed_identity_confirmed_at")
    op.drop_column("grow", "seed_identity_id")
    op.execute("DROP TABLE IF EXISTS seed_knowledge_claim CASCADE")
    op.execute("DROP TABLE IF EXISTS seed_knowledge_source CASCADE")
    op.execute("DROP TABLE IF EXISTS seed_identity CASCADE")
    op.execute("DROP TYPE IF EXISTS seed_knowledge_review_status")
    op.execute("DROP TYPE IF EXISTS seed_knowledge_evidence_type")
    op.execute("DROP TYPE IF EXISTS seed_knowledge_source_rights")


def downgrade() -> None:
    raise NotImplementedError(
        "Die Saatgut-Wissensbasis (WP-439) ist entfernt worden; ihre Daten lassen sich aus "
        "dieser Migration nicht wiederherstellen. Für eine Wiederherstellung die Migration "
        "0050_seed_knowledge auf einem Backup ausführen."
    )
