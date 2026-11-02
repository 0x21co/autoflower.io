"""Gemeinsamer Beobachtungsvertrag für Rohmessung und abgeleitete Kennzahl (WP-239).

Geprüft wird nicht „kommt ein Wert heraus", sondern die vier Punkte aus der Akzeptanz
(WP-239 / docs/PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md, PI-01):

1. Temperatur (`measurement`), VPD (`derived_metric`) und eine simulierte, im Code noch
   nicht als `Metric` eingetragene Kennzahl werden über denselben Vertrag gelesen.
2. Herkunft und Zone lassen sich nicht durch Namensgleichheit verwechseln — ein
   Sensor-Typ und eine Kennzahl mit demselben Namen, und eine zonenlose Grösse neben
   derselben Grösse in einer echten Zone, bleiben getrennt.
3. Fehlende, veraltete und unterqualitative Werte liefern einen auswertbaren Grund statt
   eines stillen `None`.
4. (Migration bestehender Leser: bewusst nicht Teil dieser Testdatei.)
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow, Zone
from observations.contract import (
    ObservationRef,
    ObservationStatus,
    Origin,
    read_current,
    read_history,
)
from sensors.models import DerivedMetric, Measurement, Sensor
from tests.conftest import ensure_sensor_types

NOW = datetime(2026, 9, 10, 12, 0, 0, tzinfo=UTC)


async def _grow(session: AsyncSession, number: int = 930) -> Grow:
    # `sensor.sensor_type_id` hat eine echte Fremdschlüsselbindung an `sensor_type`
    # (anders als `measurement.sensor_type_id`, ein reiner String, s. Moduldocstring
    # dort) — jeder Test, der einen Sensor braucht, sät die kanonischen Typen zuerst.
    await ensure_sensor_types(session)
    grow = Grow(number=number, name="Vertrag", started_at=date(2026, 9, 1))
    session.add(grow)
    await session.flush()
    return grow


async def _zone(session: AsyncSession, grow: Grow, key: str = "zelt-1") -> Zone:
    zone = Zone(grow_id=grow.id, key=key, name=key)
    session.add(zone)
    await session.flush()
    return zone


async def _sensor(
    session: AsyncSession, grow: Grow, zone_id: str | None, sensor_type_id: str = "temperature"
) -> Sensor:
    sensor = Sensor(grow_id=grow.id, zone_id=zone_id, sensor_type_id=sensor_type_id, name="temp-1")
    session.add(sensor)
    await session.flush()
    return sensor


async def _measurement(
    session: AsyncSession,
    grow: Grow,
    sensor: Sensor,
    *,
    zone_id: str | None,
    value: float,
    time: datetime = NOW,
    quality: float = 1.0,
    sensor_type_id: str = "temperature",
) -> None:
    session.add(
        Measurement(
            time=time,
            sensor_id=sensor.id,
            grow_id=grow.id,
            zone_id=zone_id,
            sensor_type_id=sensor_type_id,
            value=value,
            unit="celsius",
            quality=quality,
        )
    )
    await session.flush()


async def _derived_metric(
    session: AsyncSession,
    grow: Grow,
    *,
    zone_id: str = "",
    metric: str = "vpd",
    value: float,
    unit: str = "kpa",
    time: datetime = NOW,
) -> None:
    session.add(
        DerivedMetric(
            time=time, grow_id=grow.id, zone_id=zone_id, metric=metric, value=value, unit=unit
        )
    )
    await session.flush()


# ── Akzeptanz #1: beide Herkünfte, plus eine simulierte neue Kennzahl ──────────────


async def test_a_raw_measurement_is_read_through_the_contract(session: AsyncSession) -> None:
    grow = await _grow(session, 931)
    zone = await _zone(session, grow)
    sensor = await _sensor(session, grow, zone_id=zone.id)
    await _measurement(session, grow, sensor, zone_id=zone.id, value=24.5)

    ref = ObservationRef(Origin.MEASUREMENT, "temperature", grow.id, zone.id)
    result = await read_current(session, ref, now=NOW)

    assert result.status is ObservationStatus.OK
    assert result.value == 24.5
    assert result.unit == "celsius"
    assert result.quality == 1.0


async def test_a_derived_metric_is_read_through_the_contract(session: AsyncSession) -> None:
    grow = await _grow(session, 932)
    await _derived_metric(session, grow, zone_id="zelt-1", metric="vpd", value=1.3)

    ref = ObservationRef(Origin.DERIVED_METRIC, "vpd", grow.id, "zelt-1")
    result = await read_current(session, ref, now=NOW)

    assert result.status is ObservationStatus.OK
    assert result.value == 1.3
    assert result.unit == "kpa"
    # Eine Kennzahl hat keine Qualitätsspalte (sensors/models.py::DerivedMetric) — der
    # Vertrag erfindet dafür keine 1.0, sondern zeigt ehrlich `None`.
    assert result.quality is None


async def test_a_metric_unknown_to_the_metric_enum_is_still_readable(
    session: AsyncSession,
) -> None:
    """Eine simulierte, im Code (`sensors/metrics.py::Metric`) noch nicht eingetragene
    Kennzahl muss ohne Codeänderung an diesem Vertrag lesbar sein — `ObservationRef.key`
    ist bewusst `str`, keine geschlossene Aufzählung."""
    grow = await _grow(session, 933)
    await _derived_metric(
        session, grow, zone_id="", metric="leaf_glow_index", value=42.0, unit="lux"
    )

    ref = ObservationRef(Origin.DERIVED_METRIC, "leaf_glow_index", grow.id)
    result = await read_current(session, ref, now=NOW)

    assert result.status is ObservationStatus.OK
    assert result.value == 42.0
    assert result.unit == "lux"


# ── Akzeptanz #2: Herkunft und Zone verwechseln sich nicht durch Namensgleichheit ──


async def test_a_measurement_and_a_derived_metric_with_the_same_key_do_not_collide(
    session: AsyncSession,
) -> None:
    grow = await _grow(session, 934)
    zone = await _zone(session, grow)
    sensor = await _sensor(session, grow, zone_id=zone.id)
    await _measurement(
        session,
        grow,
        sensor,
        zone_id=zone.id,
        value=1.0,
        sensor_type_id="vpd",  # Namensgleich mit der Kennzahl unten, absichtlich.
    )
    await _derived_metric(session, grow, zone_id=zone.id, metric="vpd", value=99.0)

    measured = await read_current(
        session, ObservationRef(Origin.MEASUREMENT, "vpd", grow.id, zone.id), now=NOW
    )
    derived = await read_current(
        session, ObservationRef(Origin.DERIVED_METRIC, "vpd", grow.id, zone.id), now=NOW
    )

    assert measured.value == 1.0
    assert derived.value == 99.0


async def test_a_zoned_and_a_grow_wide_value_with_the_same_key_do_not_collide(
    session: AsyncSession,
) -> None:
    grow = await _grow(session, 935)
    await _derived_metric(session, grow, zone_id="", metric="stability_overall", value=10.0)
    await _derived_metric(session, grow, zone_id="zelt-1", metric="stability_overall", value=20.0)

    grow_wide = await read_current(
        session, ObservationRef(Origin.DERIVED_METRIC, "stability_overall", grow.id), now=NOW
    )
    zoned = await read_current(
        session,
        ObservationRef(Origin.DERIVED_METRIC, "stability_overall", grow.id, "zelt-1"),
        now=NOW,
    )

    assert grow_wide.value == 10.0
    assert zoned.value == 20.0


async def test_a_zoneless_measurement_is_not_confused_with_a_zoned_one(
    session: AsyncSession,
) -> None:
    """`measurement.zone_id` ist `NULL` für zonenlose Sensoren, nicht `""` — die Übersetzung
    des Vertrags (`_zone_filter_measurement`) muss das treffen, sonst würde die
    zonen­weite Abfrage entweder nichts oder versehentlich die falsche Zone finden."""
    grow = await _grow(session, 936)
    zone = await _zone(session, grow)
    ohne_zone = await _sensor(session, grow, zone_id=None)
    await _measurement(session, grow, ohne_zone, zone_id=None, value=5.0)
    mit_zone = await _sensor(session, grow, zone_id=zone.id)
    await _measurement(session, grow, mit_zone, zone_id=zone.id, value=6.0)

    grow_wide = await read_current(
        session, ObservationRef(Origin.MEASUREMENT, "temperature", grow.id), now=NOW
    )
    zoned = await read_current(
        session, ObservationRef(Origin.MEASUREMENT, "temperature", grow.id, zone.id), now=NOW
    )

    assert grow_wide.value == 5.0
    assert zoned.value == 6.0


# ── Akzeptanz #3: fehlende, veraltete und unterqualitative Werte ──────────────────


async def test_a_reference_with_no_data_at_all_is_reported_missing(
    session: AsyncSession,
) -> None:
    grow = await _grow(session, 937)
    result = await read_current(
        session, ObservationRef(Origin.MEASUREMENT, "temperature", grow.id), now=NOW
    )

    assert result.status is ObservationStatus.MISSING
    assert result.reason == "no_data"
    assert result.value is None


async def test_a_value_older_than_max_age_is_reported_stale_not_invented_fresh(
    session: AsyncSession,
) -> None:
    grow = await _grow(session, 938)
    zone = await _zone(session, grow)
    sensor = await _sensor(session, grow, zone_id=zone.id)
    await _measurement(
        session,
        grow,
        sensor,
        zone_id=zone.id,
        value=24.0,
        time=NOW - timedelta(minutes=20),
    )

    result = await read_current(
        session,
        ObservationRef(Origin.MEASUREMENT, "temperature", grow.id, zone.id),
        now=NOW,
        max_age=timedelta(minutes=10),
    )

    assert result.status is ObservationStatus.STALE
    assert result.reason == "older_than_max_age"
    # Der Wert bleibt sichtbar — "veraltet" ist ein Zustand, kein Löschgrund.
    assert result.value == 24.0


async def test_a_value_below_the_quality_threshold_is_reported_not_comparable(
    session: AsyncSession,
) -> None:
    grow = await _grow(session, 939)
    zone = await _zone(session, grow)
    sensor = await _sensor(session, grow, zone_id=zone.id)
    await _measurement(session, grow, sensor, zone_id=zone.id, value=24.0, quality=0.2)

    result = await read_current(
        session,
        ObservationRef(Origin.MEASUREMENT, "temperature", grow.id, zone.id),
        now=NOW,
        min_quality=0.5,
    )

    assert result.status is ObservationStatus.NOT_COMPARABLE
    assert result.reason == "quality_below_threshold"


async def test_without_thresholds_nothing_is_checked_no_silent_default(
    session: AsyncSession,
) -> None:
    """Ohne `max_age`/`min_quality` prüft der Vertrag nichts — ein alter, schlecht
    bewerteter Wert bleibt `ok`. Was „frisch genug" heisst, entscheidet der Aufrufer."""
    grow = await _grow(session, 940)
    zone = await _zone(session, grow)
    sensor = await _sensor(session, grow, zone_id=zone.id)
    await _measurement(
        session,
        grow,
        sensor,
        zone_id=zone.id,
        value=24.0,
        quality=0.01,
        time=NOW - timedelta(days=3),
    )

    result = await read_current(
        session, ObservationRef(Origin.MEASUREMENT, "temperature", grow.id, zone.id), now=NOW
    )

    assert result.status is ObservationStatus.OK


# ── Verlauf ─────────────────────────────────────────────────────────────────────


async def test_history_returns_points_in_range_ordered_oldest_first(
    session: AsyncSession,
) -> None:
    grow = await _grow(session, 941)
    zone = await _zone(session, grow)
    sensor = await _sensor(session, grow, zone_id=zone.id)
    for i in range(3):
        await _measurement(
            session,
            grow,
            sensor,
            zone_id=zone.id,
            value=20.0 + i,
            time=NOW + timedelta(minutes=i),
        )

    points = await read_history(
        session,
        ObservationRef(Origin.MEASUREMENT, "temperature", grow.id, zone.id),
        start=NOW - timedelta(minutes=1),
        end=NOW + timedelta(minutes=10),
    )

    assert [p.value for p in points] == [20.0, 21.0, 22.0]
    assert all(p.status is ObservationStatus.OK for p in points)


async def test_history_excludes_points_below_the_quality_threshold(
    session: AsyncSession,
) -> None:
    grow = await _grow(session, 942)
    zone = await _zone(session, grow)
    sensor = await _sensor(session, grow, zone_id=zone.id)
    await _measurement(session, grow, sensor, zone_id=zone.id, value=1.0, quality=0.0, time=NOW)
    await _measurement(
        session,
        grow,
        sensor,
        zone_id=zone.id,
        value=2.0,
        quality=1.0,
        time=NOW + timedelta(minutes=1),
    )

    points = await read_history(
        session,
        ObservationRef(Origin.MEASUREMENT, "temperature", grow.id, zone.id),
        start=NOW - timedelta(minutes=1),
        end=NOW + timedelta(minutes=10),
    )

    assert [p.value for p in points] == [2.0]
