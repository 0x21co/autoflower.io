"""Modellaufrufe mitschreiben (WP-152).

**Warum diese Tabelle.** Die KI ist ab WP-152 je Fläche schaltbar. Eine Einstellung sagt
aber nur, was gelten *soll* — nicht, was tatsächlich läuft. Bei einem Anbieter, der pro
Aufruf abrechnet, ist das der Unterschied zwischen einer Zusage und einer Rechnung.

**Was hier NICHT steht:** weder Frage noch Antwort noch Kontext. Nur, dass ein Aufruf
stattgefunden hat, für welche Fläche, an wen, mit welchem Modell und ob ihn ein Mensch
oder die Anlage ausgelöst hat. Der Inhalt wird bei der Ausgabe mit seiner Herkunft geführt
(WP-153); ihn hier zu wiederholen hiesse, jede Frage dauerhaft aufzubewahren.

`grow_id` ist `SET NULL` und nicht `CASCADE`: der Aufruf hat gekostet, auch nachdem der
Grow gelöscht ist.

Revision ID: 0036_ai_usage
Revises: 0035_must_change_password
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036_ai_usage"
down_revision: str | None = "0035_must_change_password"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ai_usage",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("surface", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column(
            "grow_id",
            sa.String(36),
            sa.ForeignKey("grow.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("automatic", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ai_usage_surface_time", "ai_usage", ["surface", "at"])


def downgrade() -> None:
    op.drop_index("ix_ai_usage_surface_time", table_name="ai_usage")
    op.drop_table("ai_usage")
