"""Continuous Aggregates für Messwerte (WP-004).

Ein Chart über 30 Tage darf nicht 260 000 Rohwerte pro Sensor laden (Spec §24).
Timescale hält deshalb drei vorberechnete Verdichtungsstufen bereit:

* `measurement_1m`  1 Minute   — Zeiträume bis 6 h
* `measurement_5m`  5 Minuten  — bis 24 h
* `measurement_1h`  1 Stunde   — 7 d, 30 d, ganzer Grow

Jede Stufe führt `avg`, `min`, `max` und `samples` mit. Der Mittelwert allein würde
Feuchtigkeitsspitzen verschwinden lassen — genau die, um die es bei Prognose und
Wirkungsmessung geht (Spec §30, §51). `samples` erlaubt korrektes Weiterverdichten
per gewichtetem Mittel.

Revision ID: 0002_continuous_aggregates
Revises: 0001_initial
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_continuous_aggregates"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (Sichtname, Bucket, Refresh-Fenster von, bis, Refresh-Intervall, Kompression ab)
#
# `compress_after` muss echt größer sein als `start_offset` — Timescale lehnt sonst
# ab: was noch aktualisiert wird, darf nicht komprimiert sein.
AGGREGATES: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("measurement_1m", "1 minute", "3 days", "1 minute", "1 minute", "7 days"),
    ("measurement_5m", "5 minutes", "30 days", "5 minutes", "5 minutes", "60 days"),
    ("measurement_1h", "1 hour", "1 year", "1 hour", "30 minutes", "2 years"),
)


def upgrade() -> None:
    # Timescale erlaubt CREATE MATERIALIZED VIEW ... WITH (timescaledb.continuous)
    # nicht innerhalb einer Transaktion. Alembic öffnet eine — deshalb hier
    # ausdrücklich abschliessen.
    op.execute("COMMIT")

    for name, bucket, *_ in AGGREGATES:
        op.execute(
            f"""
            CREATE MATERIALIZED VIEW IF NOT EXISTS {name}
            WITH (timescaledb.continuous) AS
            SELECT time_bucket(INTERVAL '{bucket}', time) AS bucket,
                   sensor_id,
                   grow_id,
                   zone_id,
                   sensor_type_id,
                   unit,
                   avg(value)            AS avg_value,
                   min(value)            AS min_value,
                   max(value)            AS max_value,
                   count(*)::bigint      AS samples,
                   avg(quality)          AS avg_quality
              FROM measurement
             GROUP BY bucket, sensor_id, grow_id, zone_id, sensor_type_id, unit
            WITH NO DATA
            """
        )

    for name, _bucket, start_offset, end_offset, interval, compress_after in AGGREGATES:
        op.execute(
            f"""
            SELECT add_continuous_aggregate_policy('{name}',
                start_offset => INTERVAL '{start_offset}',
                end_offset   => INTERVAL '{end_offset}',
                schedule_interval => INTERVAL '{interval}',
                if_not_exists => true)
            """
        )
        # Aggregate älter als das Refresh-Fenster ändern sich nicht mehr und
        # dürfen komprimiert werden.
        op.execute(f"ALTER MATERIALIZED VIEW {name} SET (timescaledb.compress = true)")
        op.execute(
            f"SELECT add_compression_policy('{name}', "
            f"compress_after => INTERVAL '{compress_after}', if_not_exists => true)"
        )


def downgrade() -> None:
    op.execute("COMMIT")
    for name, *_ in reversed(AGGREGATES):
        op.execute(f"DROP MATERIALIZED VIEW IF EXISTS {name} CASCADE")
