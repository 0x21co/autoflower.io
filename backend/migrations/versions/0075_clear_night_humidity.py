"""Entfernte Nachtfeuchte-Empfehlungen aus Bestandsanlagen bereinigen (WP-524).

WP-517 entfernte `Source.NIGHT_HUMIDITY` aus dem Python-Enum, aber nicht die bereits
gespeicherten Empfehlungen. Beim Lesen der Tabelle fuer ein Backup wandelt SQLAlchemy
auch diese alten Zeilen um und bricht am unbekannten Enum-Wert ab. Die alten
Empfehlungen gehoeren zur ausdruecklich entfernten Funktion und haben keinen
gueltigen Nachfolger. Zugehoerige Quittierungen werden ebenfalls entfernt.

Revision ID: 0075_clear_night_humidity
Revises: 0074_remove_grow_coach
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0075_clear_night_humidity"
down_revision: str | None = "0074_remove_grow_coach"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """DELETE FROM user_acknowledgement
           WHERE subject_kind = 'RECOMMENDATION'
             AND subject_id IN (
               SELECT id FROM recommendation WHERE source = 'NIGHT_HUMIDITY'
             )"""
    )
    op.execute("DELETE FROM recommendation WHERE source = 'NIGHT_HUMIDITY'")


def downgrade() -> None:
    raise NotImplementedError(
        "Entfernte Nachtfeuchte-Empfehlungen und ihre Quittierungen lassen sich "
        "nicht wiederherstellen."
    )
