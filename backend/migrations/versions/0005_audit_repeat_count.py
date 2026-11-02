"""Wiederholungszähler am Audit-Eintrag (WP-042).

Derselbe geklammerte Schaltvorgang landete in jedem Regelzyklus als eigene Zeile:
gemessen 108 identische `CLAMPED`-Einträge in 20 Minuten für ein Gerät, rund 7.800
am Tag. Spec §56 verlangt ein Audit Log, aus dem hervorgeht, wer was warum getan hat —
7.800 gleiche Zeilen erfüllen das dem Buchstaben nach und dem Sinn nach nicht.

Zwei Spalten statt einer Tabelle: `repeat_count` und `last_repeated_at` beschreiben das
Ausmass eines anhaltenden Zustands, genau wie `alert.duration_s`. `occurred_at` bleibt
der Zeitpunkt der ersten Änderung, weil die Wirkungsmessung (§51) ab dort rechnet.

Bestehende Zeilen bekommen `repeat_count = 1` und `last_repeated_at = NULL` — das ist
die Wahrheit über sie: jede stand für genau einen Vorgang.

Revision ID: 0005_audit_repeat_count
Revises: 0004_controller_state
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005_audit_repeat_count"
down_revision: str | None = "0004_controller_state"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "audit_entry",
        sa.Column("repeat_count", sa.Integer(), server_default=sa.text("1"), nullable=False),
    )
    op.add_column(
        "audit_entry",
        sa.Column("last_repeated_at", sa.DateTime(timezone=True), nullable=True),
    )
    # Index für die Suche nach dem jeweils neuesten Eintrag eines Geräts — genau die
    # Abfrage, die das Gateway bei jeder Aktion macht. Ohne ihn kostet die
    # Entprellung mehr als sie spart.
    op.create_index(
        "ix_audit_entry_subject_recent",
        "audit_entry",
        ["subject_id", "occurred_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_audit_entry_subject_recent", table_name="audit_entry")
    op.drop_column("audit_entry", "last_repeated_at")
    op.drop_column("audit_entry", "repeat_count")
