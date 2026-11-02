"""Die umformulierte Fassung einer Empfehlung (WP-156).

Der `explain`-Weg des Coordinators bekommt seinen ersten Aufrufer. Das Ergebnis wird an der
Empfehlung abgelegt, damit derselbe Text beim naechsten Aufklappen nicht erneut Geld
kostet.

`erklaerung_herkunft` traegt die Herkunft aus WP-153 — darunter `basis`, die
deterministische Fassung, aus der die Erklaerung entstand. Weicht die Empfehlung spaeter
davon ab (ihre Zahlen aendern sich mit jeder Messung), ist die Erklaerung veraltet und wird
neu erzeugt. Ohne diesen Vergleich stuende irgendwann ein Text zu Zahlen, die es nicht mehr
gibt.

Revision ID: 0038_recommendation_erklaerung
Revises: 0037_ai_usage_rejected
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0038_recommendation_erklaerung"
down_revision: str | None = "0037_ai_usage_rejected"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("recommendation", sa.Column("erklaerung", sa.Text(), nullable=True))
    op.add_column("recommendation", sa.Column("erklaerung_herkunft", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("recommendation", "erklaerung_herkunft")
    op.drop_column("recommendation", "erklaerung")
