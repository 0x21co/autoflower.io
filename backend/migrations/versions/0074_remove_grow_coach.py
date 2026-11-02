"""Grow Coach vollständig entfernt (WP-501).

Der Grow Coach war seit WP-440 die einzige verbliebene KI-Fläche
(`ai/registry.py::TASKS == ("coach",)`). Mit seiner Entfernung verschwindet die
komplette KI-Anbieterschicht ersatzlos — kein anderes Feature ruft ein
Sprachmodell auf. Entfernt werden

* die sechs `coach_*`-Tabellen (`0062`–`0066`) inklusive ihrer Enums,
* `grow.ai_coach_cost_limit_eur` (`0061`) und
* die komplette `ai_usage`-Tabelle (`0036`, `0037`, `0061`) — seit der
  Coach-Entfernung ohne jeden Schreiber oder Leser.

**Nicht umkehrbar:** alle Problemfälle, Änderungsvorschläge, gelerntes
Anlagenwissen, Präventionsvorschläge, Coach-Interaktionen und die
Modellaufruf-Historie gehen verloren.

Revision ID: 0074_remove_grow_coach
Revises: 0073_simulation_mode
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0074_remove_grow_coach"
down_revision: str | None = "0073_simulation_mode"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS coach_readiness_check_log CASCADE")
    op.execute("DROP TABLE IF EXISTS coach_interaction CASCADE")
    op.execute("DROP TABLE IF EXISTS coach_prevention_suggestion CASCADE")
    op.execute("DROP TABLE IF EXISTS coach_knowledge_statement CASCADE")
    op.execute("DROP TABLE IF EXISTS coach_change_proposal CASCADE")
    op.execute("DROP TABLE IF EXISTS coach_case CASCADE")
    op.execute("DROP TYPE IF EXISTS coach_knowledge_kind CASCADE")
    op.execute("DROP TYPE IF EXISTS coach_change_status CASCADE")
    op.execute("DROP TYPE IF EXISTS coach_case_status CASCADE")
    op.execute("DROP TABLE IF EXISTS ai_usage CASCADE")
    op.drop_column("grow", "ai_coach_cost_limit_eur")


def downgrade() -> None:
    raise NotImplementedError(
        "Der Grow Coach (WP-501) ist entfernt worden; Problemfälle, Änderungsvorschläge, "
        "Anlagenwissen, Präventionsvorschläge, Coach-Interaktionen und Modellaufruf-Historie "
        "lassen sich aus dieser Migration nicht wiederherstellen."
    )
