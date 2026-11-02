"""Zwei neue Insight-Arten fuer multivariate Befunde (WP-242, PI-05).

`GROWTH_DECLINE`: die Wachstumsrate liegt deutlich unter dem fuer diesen Grow ueblichen
Wert (`ai/insights.py::detect_growth_decline`). `JOINT_FINDING`: mehrere gleichzeitige
Beobachtungen aus verschiedenen Bereichen (Klima, Blatt, Wasser, Wachstum) werden zu einem
gemeinsamen Befund zusammengefasst statt als unverbundene Einzelalarme zu stehen
(`ai/insights.py::_merge_multivariate`).

**Nur Werte ergaenzt, kein neuer Typ.** `insight_kind` existiert seit `0011_insight`;
`ALTER TYPE ... ADD VALUE` erweitert ihn, ohne bestehende Zeilen anzufassen (additiv,
CLAUDE.md §10). Wie in `0025_device_role` begruendet, schreibt SQLAlchemy bei
`Enum(PythonEnum)` den *Namen* in die Datenbank, nicht den Wert -- deshalb hier
`GROWTH_DECLINE`/`JOINT_FINDING` in Grossbuchstaben, passend zu
`InsightKind.GROWTH_DECLINE`/`InsightKind.JOINT_FINDING`.

**Umnummeriert von 0048 auf 0049 beim Zusammenfuehren zweier Branches (2026-09-10).**
Diese Migration entstand unabhaengig auf `claude/produkt-ki-pflanzen-df33a5` als
`0048_insight_multivariate_kinds`, `down_revision` `0047_image_canopy_evaluated_at` --
zur selben Zeit legte `claude/atom-s3-implementation-3d012b` unabhaengig eine eigene
`0048_thermal_sensor` mit demselben `down_revision` an. Zwei Migrationen mit demselben
Vorgaenger sind zwei Alembic-Koepfe; umnummeriert statt die bereits gemergte, von WP-253
referenzierte `0048_thermal_sensor` anzutasten.

Revision ID: 0049_insight_multivariate_kinds
Revises: 0048_thermal_sensor
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0049_insight_multivariate_kinds"
down_revision: str | None = "0048_thermal_sensor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE insight_kind ADD VALUE IF NOT EXISTS 'GROWTH_DECLINE'")
    op.execute("ALTER TYPE insight_kind ADD VALUE IF NOT EXISTS 'JOINT_FINDING'")


def downgrade() -> None:
    # PostgreSQL kennt kein ALTER TYPE ... DROP VALUE. Ein Downgrade muesste den Typ neu
    # anlegen und jede betroffene Zeile migrieren -- dieselbe Grenze wie bei jeder
    # additiven Enum-Erweiterung in diesem Projekt (vgl. 0025_device_role, das denselben
    # Fall beim Anlegen umging, indem die Liste von Anfang an vollstaendig war).
    raise NotImplementedError(
        "insight_kind kann nicht ohne Datenmigration auf den Stand vor 0049 zurueckgesetzt "
        "werden (PostgreSQL unterstuetzt kein ALTER TYPE ... DROP VALUE)."
    )
