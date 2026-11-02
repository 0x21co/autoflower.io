"""Konkrete Aktion an der Empfehlung (WP-023b, Spec §3 Level 3, §55, §56).

§3 nennt für Level 3 ein Beispiel: „Proposed action — Exhaust 45 % -> 55 %, Duration 30
minutes, Reason: Predicted humidity spike. [Approve] [Reject]". Genau diese drei Angaben
stehen in `proposed_action` — **nullable**, weil die meisten Empfehlungen Hinweise sind („die
Regel überprüfen") und kein Schaltvorgang.

`audit_entry_id` verbindet die Empfehlung mit dem, was daraus wurde. Ohne diese Verbindung ist
später nicht feststellbar, welche Vorschläge etwas bewirkt haben — und genau das will §55
messbar machen. Sie ist auch der Weg, auf dem `successful` **gemessen** statt behauptet wird:
die Wirkungsmessung (§51) bewertet den Audit-Eintrag, und daraus folgt der Status.

**Kein Fremdschlüssel auf `audit_entry`.** Die Tabelle ist ein Hypertable mit
zusammengesetztem Primärschlüssel (Zeit und Id); ein Fremdschlüssel darauf wäre entweder
nicht möglich oder würde das Aufräumen alter Zeitreihen blockieren. Die Verbindung ist eine
Kennung, und ein fehlender Eintrag bedeutet „die Zeitreihe ist gelöscht", nicht „Fehler".

Revision ID: 0014_recommendation_action
Revises: 0013_recommendation
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0014_recommendation_action"
down_revision: str | None = "0013_recommendation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "recommendation",
        sa.Column("proposed_action", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "recommendation", sa.Column("audit_entry_id", sa.String(length=36), nullable=True)
    )
    op.add_column(
        "recommendation", sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True)
    )


def downgrade() -> None:
    op.drop_column("recommendation", "executed_at")
    op.drop_column("recommendation", "audit_entry_id")
    op.drop_column("recommendation", "proposed_action")
