"""Continuous Aggregates für abgeleitete Kennzahlen (WP-114).

`measurement` hat seit WP-004 drei Verdichtungsstufen — `derived_metric` hatte keine.
Solange die Tabelle leer war, ist das niemandem aufgefallen. Mit VPD im Ingest-Takt
fallen bei elf Sekunden Messabstand rund 7 800 Zeilen je Tag, Zone und Kennzahl an;
eine 30-Tage-Ansicht müsste ohne Aggregate eine Viertelmillion Zeilen lesen, um daraus
720 Punkte zu machen.

Dieselben drei Stufen und dieselben Fenster wie bei den Messwerten — mit Absicht: die
Kurven liegen im selben Diagramm übereinander, und zwei verschiedene Verdichtungsraster
würden sie gegeneinander verschieben.

`avg`, `min` und `max` statt nur `avg`: ein VPD-Mittelwert über eine Stunde verbirgt
genau die Spitze, wegen der man hinsieht. `samples` erlaubt korrektes Weiterverdichten
per gewichtetem Mittel.

**Warum die Kennzahl vorberechnet und nicht beim Abruf gerechnet wird:** VPD ist
nichtlinear. Der Sättigungsdampfdruck folgt einer Exponentialkurve, also gilt
`VPD(avg(T), avg(RH)) != avg(VPD(T, RH))`. Wer beim Abruf rechnet, rechnet auf bereits
verdichteten Werten und irrt systematisch — am stärksten dann, wenn im Zeitfenster
etwas passiert ist. Vorberechnen heisst: auf Rohauflösung rechnen, danach verdichten.

Revision ID: 0031_derived_metric_aggregates
Revises: 0030_drop_optimization_profile
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0031_derived_metric_aggregates"
down_revision: str | None = "0030_drop_optimization_profile"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (Sichtname, Bucket, Refresh-Fenster von, bis, Refresh-Intervall, Kompression ab)
#
# `compress_after` muss echt größer sein als `start_offset` — Timescale lehnt sonst ab:
# was noch aktualisiert wird, darf nicht komprimiert sein.
AGGREGATES: tuple[tuple[str, str, str, str, str, str], ...] = (
    ("derived_metric_1m", "1 minute", "3 days", "1 minute", "1 minute", "7 days"),
    ("derived_metric_5m", "5 minutes", "30 days", "5 minutes", "5 minutes", "60 days"),
    ("derived_metric_1h", "1 hour", "1 year", "1 hour", "30 minutes", "2 years"),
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
                   grow_id,
                   zone_id,
                   metric,
                   unit,
                   avg(value)       AS avg_value,
                   min(value)       AS min_value,
                   max(value)       AS max_value,
                   count(*)::bigint AS samples
              FROM derived_metric
             GROUP BY bucket, grow_id, zone_id, metric, unit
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
        # **`materialized_only = false` von Anfang an** — die Lehre aus WP-045
        # (Migration 0010). Der Vorgabewert ist seit TimescaleDB 2.13 `true`: eine
        # Abfrage liest dann nur den materialisierten Teil, und alles seit dem letzten
        # Refresh fehlt. Beim 5-Minuten-Aggregat waeren das bis zu zehn Minuten am
        # rechten Rand — auf einer Oberflaeche, die sich „live" nennt, ausgerechnet der
        # Teil, auf den man schaut. Mit `false` verbindet Timescale den materialisierten
        # Teil mit einer Rechnung ueber die Rohdaten fuer den Rest.
        op.execute(f"ALTER MATERIALIZED VIEW {name} SET (timescaledb.materialized_only = false)")
        op.execute(f"ALTER MATERIALIZED VIEW {name} SET (timescaledb.compress = true)")
        op.execute(
            f"SELECT add_compression_policy('{name}', "
            f"compress_after => INTERVAL '{compress_after}', if_not_exists => true)"
        )


def downgrade() -> None:
    op.execute("COMMIT")
    for name, *_ in reversed(AGGREGATES):
        op.execute(f"DROP MATERIALIZED VIEW IF EXISTS {name} CASCADE")
