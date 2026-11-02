"""Zeitreihen-Zugriff (Spec §24)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from core.clock import FrozenClock
from grow.models import Grow, Zone
from sensors.models import Measurement, Sensor
from sensors.repository import (
    AGGREGATES,
    RAW,
    MeasurementRepository,
    pick_bucket_seconds,
    pick_source,
)
from sensors.schemas import TimeRange
from tests.conftest import ensure_sensor_types

# ── Wahl von Bucket und Quelle ──────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("time_range", "expected"),
    [
        (TimeRange.HOUR, 10),
        (TimeRange.SIX_HOURS, 60),
        (TimeRange.DAY, 300),
        (TimeRange.WEEK, 1800),
        (TimeRange.MONTH, 7200),
    ],
)
def test_fixed_ranges_have_fixed_buckets(time_range: TimeRange, expected: int) -> None:
    duration = time_range.duration
    assert duration is not None
    assert pick_bucket_seconds(duration, time_range) == expected


def test_every_fixed_range_stays_under_the_point_limit() -> None:
    """Ein Chart soll nie mehr als einige Hundert Punkte laden (Spec §24)."""
    for time_range in TimeRange:
        duration = time_range.duration
        if duration is None:
            continue
        bucket = pick_bucket_seconds(duration, time_range)
        assert duration.total_seconds() / bucket <= 720


def test_entire_grow_gets_a_rounded_bucket() -> None:
    """Krumme Bucket-Grenzen würden sich zwischen zwei Abfragen verschieben."""
    bucket = pick_bucket_seconds(timedelta(days=104))
    assert bucket in (10, 30, 60, 300, 900, 1800, 3600, 7200, 21600, 43200, 86400)
    assert timedelta(days=104).total_seconds() / bucket <= 720


def test_short_windows_read_raw_data() -> None:
    assert pick_source(10).is_raw is True
    assert pick_source(30).is_raw is True


def test_long_windows_read_the_coarsest_usable_aggregate() -> None:
    assert pick_source(300).name == "measurement_5m"
    assert pick_source(1800).name == "measurement_5m"
    assert pick_source(7200).name == "measurement_1h"
    assert pick_source(86400).name == "measurement_1h"


def test_aggregate_must_divide_the_bucket_evenly() -> None:
    """Sonst würden Punkte über Aggregat-Grenzen gemischt und Mittel falsch gewichtet."""
    source = pick_source(120)
    assert source.name == "measurement_1m"
    assert 120 % source.bucket_seconds == 0

    # 90 s und 100 s sind durch keine Aggregatstufe restlos teilbar -> Rohdaten.
    assert pick_source(90) is RAW
    assert pick_source(100) is RAW


def test_aggregates_are_ordered_from_fine_to_coarse() -> None:
    sizes = [source.bucket_seconds for source in AGGREGATES]
    assert sizes == sorted(sizes)


# ── Zeitfenster ─────────────────────────────────────────────────────────────────


def test_resolve_window_for_a_fixed_range(clock: FrozenClock) -> None:
    repository = MeasurementRepository(session=None, clock=clock)  # type: ignore[arg-type]
    start, end = repository.resolve_window(TimeRange.DAY)
    assert end == clock.now()
    assert (end - start) == timedelta(days=1)


def test_resolve_window_for_entire_grow_uses_the_start_date(clock: FrozenClock) -> None:
    repository = MeasurementRepository(session=None, clock=clock)  # type: ignore[arg-type]
    grow_start = datetime(2026, 5, 1, tzinfo=UTC)
    start, end = repository.resolve_window(TimeRange.ENTIRE_GROW, grow_start)
    assert start == grow_start
    assert end == clock.now()


def test_resolve_window_for_entire_grow_without_a_start(clock: FrozenClock) -> None:
    repository = MeasurementRepository(session=None, clock=clock)  # type: ignore[arg-type]
    start, end = repository.resolve_window(TimeRange.ENTIRE_GROW)
    assert (end - start) == timedelta(days=365)


# ── Abfragen ────────────────────────────────────────────────────────────────────


async def _setup(session: AsyncSession, number: int = 800) -> tuple[Grow, Sensor]:
    grow = Grow(number=number, name="Serie", started_at=date(2026, 8, 1))
    session.add(grow)
    await ensure_sensor_types(session)
    await session.flush()
    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    session.add(zone)
    await session.flush()
    sensor = Sensor(grow_id=grow.id, zone_id=zone.id, sensor_type_id="temperature", name="Canopy")
    session.add(sensor)
    await session.flush()
    return grow, sensor


async def _fill(
    session: AsyncSession, sensor: Sensor, start: datetime, count: int, step_s: int = 10
) -> None:
    session.add_all(
        Measurement(
            time=start + timedelta(seconds=step_s * i),
            sensor_id=sensor.id,
            grow_id=sensor.grow_id,
            zone_id=sensor.zone_id,
            sensor_type_id=sensor.sensor_type_id,
            value=25.0 + (i % 10) * 0.1,
            unit="celsius",
        )
        for i in range(count)
    )
    await session.flush()


async def test_series_reads_raw_values_for_one_hour(
    session: AsyncSession, clock: FrozenClock
) -> None:
    _, sensor = await _setup(session, 801)
    start = clock.now() - timedelta(minutes=30)
    await _fill(session, sensor, start, count=180)

    repository = MeasurementRepository(session=session, clock=clock)
    window_start, window_end = repository.resolve_window(TimeRange.HOUR)
    series = await repository.series(
        sensor_id=sensor.id, start=window_start, end=window_end, time_range=TimeRange.HOUR
    )

    assert series.source == "raw"
    assert series.bucket_seconds == 10
    assert series.unit == "celsius"
    assert series.sensor_type_id == "temperature"
    assert len(series.points) == 180
    assert all(point.samples == 1 for point in series.points)


async def test_downsampling_keeps_the_extremes(session: AsyncSession, clock: FrozenClock) -> None:
    """Ein Mittelwert allein würde eine Feuchtigkeitsspitze verschwinden lassen."""
    _, sensor = await _setup(session, 802)
    start = clock.now() - timedelta(minutes=10)
    session.add_all(
        [
            Measurement(
                time=start + timedelta(seconds=i),
                sensor_id=sensor.id,
                sensor_type_id="temperature",
                value=value,
                unit="celsius",
            )
            for i, value in enumerate([25.0, 25.0, 31.5, 25.0, 25.0])
        ]
    )
    await session.flush()

    repository = MeasurementRepository(session=session, clock=clock)
    series = await repository.series(
        sensor_id=sensor.id, start=start, end=start + timedelta(minutes=1)
    )

    assert len(series.points) == 1
    point = series.points[0]
    assert point.samples == 5
    assert point.max_value == pytest.approx(31.5)
    assert point.min_value == pytest.approx(25.0)
    assert point.value < point.max_value


async def test_series_filters_by_quality(session: AsyncSession, clock: FrozenClock) -> None:
    """Unplausible Werte liegen in der Tabelle, sollen aber ein Chart nicht verzerren."""
    _, sensor = await _setup(session, 803)
    start = clock.now() - timedelta(minutes=5)
    session.add_all(
        [
            Measurement(
                time=start,
                sensor_id=sensor.id,
                sensor_type_id="temperature",
                value=25.0,
                unit="celsius",
                quality=1.0,
            ),
            Measurement(
                time=start + timedelta(seconds=10),
                sensor_id=sensor.id,
                sensor_type_id="temperature",
                value=900.0,
                unit="celsius",
                quality=0.0,
            ),
        ]
    )
    await session.flush()

    repository = MeasurementRepository(session=session, clock=clock)
    filtered = await repository.series(
        sensor_id=sensor.id, start=start, end=clock.now(), min_quality=0.5
    )
    unfiltered = await repository.series(sensor_id=sensor.id, start=start, end=clock.now())

    assert sum(point.samples for point in filtered.points) == 1
    assert sum(point.samples for point in unfiltered.points) == 2


async def test_series_for_an_unknown_sensor_raises(
    session: AsyncSession, clock: FrozenClock
) -> None:
    repository = MeasurementRepository(session=session, clock=clock)
    with pytest.raises(KeyError):
        await repository.series(
            sensor_id="gibt-es-nicht", start=clock.now() - timedelta(hours=1), end=clock.now()
        )


async def test_series_by_type_combines_sensors_of_a_grow(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """Für Zonenvergleiche nach Spec §22."""
    grow, first = await _setup(session, 804)
    second = Sensor(grow_id=grow.id, sensor_type_id="temperature", name="Exhaust")
    session.add(second)
    await session.flush()

    start = clock.now() - timedelta(minutes=2)
    for sensor, value in ((first, 25.0), (second, 26.0)):
        session.add(
            Measurement(
                time=start,
                sensor_id=sensor.id,
                grow_id=grow.id,
                sensor_type_id="temperature",
                value=value,
                unit="celsius",
            )
        )
    await session.flush()

    repository = MeasurementRepository(session=session, clock=clock)
    series = await repository.series_by_type(
        grow_id=grow.id,
        sensor_type_id="temperature",
        start=start,
        end=clock.now(),
    )
    assert len(series.points) == 1
    assert series.points[0].samples == 2
    assert series.points[0].value == pytest.approx(25.5)


async def test_series_by_type_can_be_limited_to_a_zone(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, canopy_sensor = await _setup(session, 805)
    other = Sensor(grow_id=grow.id, sensor_type_id="temperature", name="Ohne Zone")
    session.add(other)
    await session.flush()

    start = clock.now() - timedelta(minutes=2)
    for sensor in (canopy_sensor, other):
        session.add(
            Measurement(
                time=start,
                sensor_id=sensor.id,
                grow_id=grow.id,
                zone_id=sensor.zone_id,
                sensor_type_id="temperature",
                value=25.0,
                unit="celsius",
            )
        )
    await session.flush()

    repository = MeasurementRepository(session=session, clock=clock)
    series = await repository.series_by_type(
        grow_id=grow.id,
        sensor_type_id="temperature",
        zone_id=canopy_sensor.zone_id,
        start=start,
        end=clock.now(),
    )
    assert series.points[0].samples == 1


async def test_series_by_type_without_matching_sensors_is_empty(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, _ = await _setup(session, 806)
    repository = MeasurementRepository(session=session, clock=clock)
    series = await repository.series_by_type(
        grow_id=grow.id,
        sensor_type_id="co2",
        start=clock.now() - timedelta(hours=1),
        end=clock.now(),
    )
    assert series.points == []


# ── Aktuelle Werte und Stale-Erkennung ──────────────────────────────────────────


async def test_current_values_report_age_and_staleness(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, sensor = await _setup(session, 807)
    sensor.last_value = 25.2
    sensor.last_seen_at = clock.now() - timedelta(seconds=30)
    sensor.stale_after_s = 120
    await session.flush()

    repository = MeasurementRepository(session=session, clock=clock)
    values = await repository.current_values(grow.id)

    assert len(values) == 1
    assert values[0].value == pytest.approx(25.2)
    assert values[0].age_seconds == pytest.approx(30.0)
    assert values[0].stale is False


async def test_value_older_than_the_timeout_is_stale(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, sensor = await _setup(session, 808)
    sensor.last_value = 25.2
    sensor.last_seen_at = clock.now() - timedelta(seconds=300)
    sensor.stale_after_s = 120
    await session.flush()

    repository = MeasurementRepository(session=session, clock=clock)
    assert (await repository.current_values(grow.id))[0].stale is True


async def test_sensor_that_never_measured_counts_as_stale(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """ "Noch nie gemessen" ist kein brauchbarer Zustand für eine Regel (Spec §35)."""
    grow, _ = await _setup(session, 809)
    repository = MeasurementRepository(session=session, clock=clock)
    values = await repository.current_values(grow.id)
    assert values[0].value is None
    assert values[0].stale is True


async def test_current_values_skip_disabled_sensors(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, sensor = await _setup(session, 810)
    sensor.enabled = False
    await session.flush()
    repository = MeasurementRepository(session=session, clock=clock)
    assert await repository.current_values(grow.id) == []


async def test_stale_sensors_are_listed(session: AsyncSession, clock: FrozenClock) -> None:
    grow, sensor = await _setup(session, 811)
    fresh = Sensor(
        grow_id=grow.id,
        sensor_type_id="temperature",
        name="Frisch",
        last_seen_at=clock.now(),
        last_value=25.0,
    )
    session.add(fresh)
    await session.flush()

    repository = MeasurementRepository(session=session, clock=clock)
    stale = await repository.stale_sensors(grow.id)
    assert {item.id for item in stale} == {sensor.id}


# ── Continuous Aggregates ───────────────────────────────────────────────────────


async def test_long_range_reads_from_a_refreshed_aggregate(
    committed_session: AsyncSession,
    autocommit_connection: AsyncConnection,
    clock: FrozenClock,
) -> None:
    """Der Aggregat-Pfad muss dieselben Extremwerte liefern wie die Rohdaten.

    Das Aggregat wird hier von Hand aktualisiert; im Betrieb macht das die
    Refresh-Policy aus Migration 0002.
    """
    _, sensor = await _setup(committed_session, 812)
    start = datetime(2026, 7, 1, tzinfo=UTC)
    # 3 Stunden im 30-Sekunden-Takt, mit einer Spitze in der ersten Stunde.
    rows = []
    for i in range(360):
        value = 25.0 if i != 40 else 33.0
        rows.append(
            Measurement(
                time=start + timedelta(seconds=30 * i),
                sensor_id=sensor.id,
                grow_id=sensor.grow_id,
                zone_id=sensor.zone_id,
                sensor_type_id="temperature",
                value=value,
                unit="celsius",
            )
        )
    committed_session.add_all(rows)
    await committed_session.commit()

    await autocommit_connection.execute(
        text("CALL refresh_continuous_aggregate('measurement_1h', NULL, NULL)")
    )

    repository = MeasurementRepository(session=committed_session, clock=clock)
    series = await repository.series(
        sensor_id=sensor.id,
        start=start,
        end=start + timedelta(hours=3),
        time_range=None,
    )
    # Freies Fenster von 3 h ergibt Bucket 10 s und damit Rohdaten. Jetzt gezielt die
    # Stundenauflösung anfordern, damit das Aggregat benutzt wird.
    aggregated = await repository.series(
        sensor_id=sensor.id,
        start=start,
        end=start + timedelta(hours=3),
        bucket_seconds=3600,
    )

    assert series.source == "raw"
    assert aggregated.source == "measurement_1h"
    assert len(aggregated.points) == 3
    assert sum(point.samples for point in aggregated.points) == 360
    assert max(point.max_value for point in aggregated.points) == pytest.approx(33.0)
    # Gewichtetes Mittel: eine Spitze unter 360 Werten verschiebt den Mittelwert kaum.
    assert 25.0 <= aggregated.points[0].value < 25.1


async def test_the_aggregate_shows_data_that_is_not_materialised_yet(
    committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """**WP-045.** Ein Messwert von jetzt muss auch im Aggregat auftauchen.

    Die Sichten aus 0002 wurden ohne `materialized_only` angelegt, und der Standard ist ab
    TimescaleDB 2.13 **`true`**: eine Abfrage liest dann nur den materialisierten Teil.
    Gemessen am laufenden Stack fehlte ein Wert mit Zeitstempel `now()` in
    `measurement_1m` und `measurement_5m` vollständig — auf einer Oberfläche, die sich
    „live" nennt, kannte die Kurve einen Wert nicht, den das Dashboard schon zeigte.

    Hier wird **absichtlich kein Refresh** aufgerufen: genau das ist der Punkt. Der Test
    fragt die Sichten direkt, weil es um diese Eigenschaft geht und nicht um die Wahl des
    Aggregats.
    """
    _, sensor = await _setup(committed_session, 813)
    now = datetime.now(UTC)
    committed_session.add(
        Measurement(
            time=now,
            sensor_id=sensor.id,
            grow_id=sensor.grow_id,
            zone_id=sensor.zone_id,
            sensor_type_id="temperature",
            value=23.7,
            unit="celsius",
        )
    )
    await committed_session.commit()

    for view in ("measurement_1m", "measurement_5m", "measurement_1h"):
        found = await committed_session.scalar(
            text(
                # Sichtname aus einer festen Liste, kein Eingabewert.
                f"SELECT count(*) FROM {view} "
                "WHERE sensor_id = :sensor AND bucket > now() - interval '2 hours'"
            ),
            {"sensor": sensor.id},
        )
        assert found == 1, f"{view} kennt den frischen Messwert nicht (materialized_only?)"
