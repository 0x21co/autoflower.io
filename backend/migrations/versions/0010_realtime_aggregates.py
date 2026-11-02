"""Charts zeigen die neuesten Messwerte wieder (WP-045).

**Der Fund.** Die Continuous Aggregates aus 0002 wurden ohne
`timescaledb.materialized_only` angelegt. In TimescaleDB 2.13 und neuer ist der Standard
**`true`** — eine Abfrage liest dann **nur** den materialisierten Teil und nicht die
Rohdaten dahinter. Alles, was seit dem letzten Refresh dazugekommen ist, fehlt.

Gemessen am laufenden Stack: ein Messwert mit Zeitstempel `now()` steht in `measurement`,
und `measurement_1m` sowie `measurement_5m` liefern für dieselbe Minute **nichts**.

Was das bedeutet, hängt am Zeitraum (`sensors/repository.py` wählt das Aggregat):

| Chart | Aggregat | Fehlend am rechten Rand |
|-------|----------|-------------------------|
| 1 h | Rohdaten | nichts |
| 6 h | `measurement_1m` | bis ~2 min |
| 24 h, 7 d | `measurement_5m` | bis ~10 min |
| 30 d | `measurement_1h` | bis ~1,5 h |

Auf einer Oberfläche, die sich „live" nennt und in WP-016 mit 959 ms von der
MQTT-Veröffentlichung bis zum Wert auf dem Schirm gemessen wurde, ist das ein
Widerspruch: der Wert steht im Dashboard, aber die Kurve daneben kennt ihn noch nicht.

**Der Fix ist eine Zeile je Sicht.** `materialized_only = false` schaltet die Echtzeit-
Aggregation ein: Timescale verbindet den materialisierten Teil mit einer Rechnung über die
Rohdaten für den Rest. Das kostet nur am rechten Rand etwas — die Chunks dahinter sind
komprimiert und werden nicht angefasst.

**Warum das nicht dasselbe ist wie die verworfene Energie-Verdichtung** (0008): dort war das
Problem, dass **nachträglich** eingefügte Zeilen in einen schon materialisierten Bereich
fielen und damit auch mit Echtzeit-Aggregation unsichtbar blieben, bis der nächste Refresh
den Bereich neu rechnet. Messwerte kommen immer bei „jetzt" an, also rechts vom
Wasserzeichen — genau der Bereich, den `materialized_only = false` abdeckt.

Revision ID: 0010_realtime_aggregates
Revises: 0009_cost_entry
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0010_realtime_aggregates"
down_revision: str | None = "0009_cost_entry"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VIEWS = ("measurement_1m", "measurement_5m", "measurement_1h")


def upgrade() -> None:
    for view in VIEWS:
        op.execute(f"ALTER MATERIALIZED VIEW {view} SET (timescaledb.materialized_only = false)")


def downgrade() -> None:
    for view in VIEWS:
        op.execute(f"ALTER MATERIALIZED VIEW {view} SET (timescaledb.materialized_only = true)")
