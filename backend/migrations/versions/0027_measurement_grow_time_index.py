"""Index `(grow_id, time)` auf `measurement` (Review P1-5).

**Der teuerste Zugriff im Automationszyklus hatte keinen Index.** `ActuationGateway`
ermittelt bei **jeder** Schalthandlung den jüngsten Messwert des Grows, um zu entscheiden,
ob die Sicherheitsgrenzen auf frischen Daten geprüft werden (§35). Die Abfrage bindet
`grow_id`, aber nicht `sensor_type_id`.

Vorhanden waren `ix_measurement_grow_type_time (grow_id, sensor_type_id, time)` und
`ix_measurement_zone_time (zone_id, time)`. Aus dem ersten lässt sich der grösste
`time`-Wert eines Grows nicht ziehen, solange die **zweite** Spalte offen ist — PostgreSQL
muss je Chunk alle Zeilen des Grows lesen. Ein Grow mit sechs Sensoren im
Zehn-Sekunden-Takt über 104 Tage sind rund 5,4 Millionen Zeilen, und das alle zehn
Sekunden, auf einem Raspberry Pi.

Der neue Index deckt genau diesen Zugriff: `WHERE grow_id = ? ORDER BY time DESC LIMIT 1`
ist damit ein rückwärts gelesener Index-Scan mit einem billigen Filter auf `quality`.

**Additiv.** Kein bestehender Zugriff ändert sich, kein Datenbestand wird angefasst. Der
Preis ist Schreibaufwand am Ingest — eine Indexzeile je Messwert. Der ist bekannt und
klein gegen einen Tabellenscan im Regelkreis.

Revision ID: 0024_measurement_grow_time_index
Revises: 0023_image_observation
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0027_measurement_grow_time_index"
down_revision: str | None = "0026_ai_mode"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_measurement_grow_time",
        "measurement",
        ["grow_id", "time"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_measurement_grow_time", table_name="measurement")
