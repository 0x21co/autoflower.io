"""Vierter Endzustand fuer Regel-Vorschlaege: `superseded` (WP-330).

**Nur ein Wert ergaenzt, kein neuer Typ.** `recommendation_status` existiert seit
`0013_recommendation`; `ALTER TYPE ... ADD VALUE` erweitert ihn additiv (CLAUDE.md §10,
vgl. `0049_insight_multivariate_kinds`). SQLAlchemy schreibt bei `Enum(PythonEnum)` ohne
`values_callable` den *Namen* in die Datenbank, nicht den Wert -- deshalb hier
`SUPERSEDED` in Grossbuchstaben, passend zu `ai.recommendations.Status.SUPERSEDED`.

Der neue Status wird ausschliesslich vom Hintergrundlauf vergeben
(`ai/recommendations.py::_supersede_resolved_rule_suggestions`), wenn eine offene
Regel-Vorschlags-Empfehlung (`source = rule_suggestion`) beim naechsten Lauf keinen
Anlass mehr hat -- z. B. weil die vorgeschlagene Regel inzwischen von Hand angelegt
wurde. Kein Mensch setzt ihn per Knopf.

Revision ID: 0057_recommendation_superseded
Revises: 0056_ac_infinity_account
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0057_recommendation_superseded"
down_revision: str | None = "0056_ac_infinity_account"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE recommendation_status ADD VALUE IF NOT EXISTS 'SUPERSEDED'")


def downgrade() -> None:
    # PostgreSQL kennt kein ALTER TYPE ... DROP VALUE. Ein Downgrade muesste den Typ neu
    # anlegen und jede betroffene Zeile migrieren -- dieselbe Grenze wie bei jeder
    # additiven Enum-Erweiterung in diesem Projekt (vgl. 0049_insight_multivariate_kinds).
    raise NotImplementedError(
        "recommendation_status kann nicht ohne Datenmigration auf den Stand vor 0057 "
        "zurueckgesetzt werden (PostgreSQL unterstuetzt kein ALTER TYPE ... DROP VALUE)."
    )
