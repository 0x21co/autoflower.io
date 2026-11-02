"""Regel-Vorschläge als Empfehlung (WP-265).

Additiv, wie `proposed_action`: `proposed_rule` trägt eine noch nicht angelegte
`automation.rules.Rule` als JSON, für den Fall, dass eine Empfehlung nicht einen
einzelnen Schaltvorgang, sondern eine neue Dauerregel vorschlägt (WP-264/267). Genau
eines der beiden Felder ist bei einer ausführbaren Empfehlung gesetzt, nie beide — das
erzwingt der Code (`ai/recommendations.py::execute`), nicht das Schema, weil eine
DB-Prüfung dieselbe Aussage doppelt träfe.

**Nebenbei ein bestehender Fund korrigiert:** Ohne `JSONB(none_as_null=True)`
(`ai/recommendations.py`, `Recommendation.proposed_action`/`proposed_rule`) speichert
SQLAlchemy ein Python-`None` als JSON-Skalar `null` statt als SQL `NULL` — eine Zeile,
die `IS NULL` in Postgres verneint. `automation`s Autopilot-Filter
(`proposed_action.is_not(None)`) traf dadurch jede reine Hinweis-Empfehlung mit, nicht
nur solche mit echtem Schaltvorgang. Diese Migration räumt vorhandene Zeilen auf einer
laufenden Instanz einmalig auf; künftige Zeilen schreibt der korrigierte Code direkt
richtig.

Revision ID: 0052_recommendation_rule
Revises: 0051_camera_stream_requested
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0052_recommendation_rule"
down_revision: str | None = "0051_camera_stream_requested"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "recommendation",
        sa.Column("proposed_rule", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    # Reparatur des JSON-null-statt-SQL-NULL-Funds (siehe Modulkopf). `proposed_rule`
    # braucht das nicht — die Spalte ist gerade erst entstanden, es gibt keine Zeile.
    op.execute("UPDATE recommendation SET proposed_action = NULL WHERE proposed_action = 'null'")


def downgrade() -> None:
    op.drop_column("recommendation", "proposed_rule")
