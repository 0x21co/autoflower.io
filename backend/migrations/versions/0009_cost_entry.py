"""Kostenposten (WP-029b, Spec §40).

`grow_id` darf **NULL** sein, und das ist die tragende Entscheidung dieser Tabelle:
`NULL` heisst „gehört der Anlage, nicht einem Grow". Für Hardware ist das der Normalfall
— eine Lampe für 200 EUR läuft durch viele Grows. Sie dem Grow zuzuschlagen, in dem sie
gekauft wurde, macht den ersten teuer und alle folgenden billig, und ein Vergleich zweier
Grows (§42) zeigt dann vor allem, wann jemand eingekauft hat. Die Abwägung steht in
ADR-0011.

`CASCADE` auf den Grow: ein Posten beschreibt einen Verbrauch **in** diesem Grow, und ohne
ihn hat er keine Aussage. Das ist der Unterschied zu Messwerten, die ihren Sensor
überleben (ADR-0009, WP-043) — die beschreiben die Wirklichkeit und nicht eine Zuordnung.

**Kategorie `electricity` gibt es nicht.** Strom wird aus der Geräte-Zeitreihe gerechnet
(WP-029a, §39). Ein eingetragener Posten daneben wären zwei Wahrheiten über dieselbe
Sache, und die Auswertung müsste entscheiden, welche gilt.

Revision ID: 0009_cost_entry
Revises: 0008_energy
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0009_cost_entry"
down_revision: str | None = "0008_energy"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "cost_entry",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("grow_id", sa.String(length=36), nullable=True),
        sa.Column(
            "category",
            sa.Enum("WATER", "CONSUMABLE", "HARDWARE", "OTHER", name="cost_category"),
            nullable=False,
        ),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(length=16), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "extra",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["grow_id"], ["grow.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_cost_entry_grow_date", "cost_entry", ["grow_id", "occurred_on"])


def downgrade() -> None:
    op.drop_index("ix_cost_entry_grow_date", table_name="cost_entry")
    op.drop_table("cost_entry")
    sa.Enum(name="cost_category").drop(op.get_bind())
