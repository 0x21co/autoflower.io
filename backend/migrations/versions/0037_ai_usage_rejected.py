"""Verworfene Modellantworten mitzählen (WP-154).

Eine Antwort, die eine Zahl erfindet, wird verworfen und der regelbasierte Weg antwortet.
Der Aufruf hat trotzdem stattgefunden und gekostet — er gehört in dieselbe Rechnung. Und
eine Fläche, deren Modell dauernd erfindet, soll sichtbar sein, statt still schlechter zu
werden.

Revision ID: 0037_ai_usage_rejected
Revises: 0036_ai_usage
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037_ai_usage_rejected"
down_revision: str | None = "0036_ai_usage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "ai_usage",
        sa.Column("rejected", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("ai_usage", "rejected")
