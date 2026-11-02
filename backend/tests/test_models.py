"""Datenmodell: Constraints, Beziehungen, Kalibrierung, Hypertables."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import ControlMode, Device, DeviceOutput, DeviceState, Node
from grow.models import EventSource, Grow, GrowEvent, GrowPhase, GrowStatus, Zone
from sensors.models import DerivedMetric, Measurement, Sensor, SensorType


async def _grow(session: AsyncSession, number: int = 900) -> Grow:
    grow = Grow(number=number, name=f"Test {number}", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    return grow


async def _sensor_type(session: AsyncSession, type_id: str = "temperature") -> SensorType:
    existing = await session.get(SensorType, type_id)
    if existing:
        return existing
    sensor_type = SensorType(id=type_id, name=type_id, unit="celsius")
    session.add(sensor_type)
    await session.flush()
    return sensor_type


# ── Grow ────────────────────────────────────────────────────────────────────────


async def test_grow_number_is_unique(session: AsyncSession) -> None:
    await _grow(session, 901)
    session.add(Grow(number=901, name="Doppelt", started_at=date(2026, 8, 1)))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_grow_cannot_end_before_it_started(session: AsyncSession) -> None:
    session.add(
        Grow(
            number=902,
            name="Rueckwaerts",
            started_at=date(2026, 8, 10),
            ended_at=date(2026, 8, 1),
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_grow_defaults_to_monitoring_only(session: AsyncSession) -> None:
    """Autonomie-Level 0 als Default: AI bekommt nie sofort Kontrolle (Spec §3)."""
    grow = await _grow(session, 903)
    assert grow.autonomy_level == 0
    assert grow.status is GrowStatus.PLANNED
    assert grow.is_running is False


async def test_plant_count_cannot_be_negative(session: AsyncSession) -> None:
    session.add(Grow(number=904, name="Negativ", started_at=date(2026, 8, 1), plant_count=-1))
    with pytest.raises(IntegrityError):
        await session.flush()


# ── Zonen und Phasen ────────────────────────────────────────────────────────────


async def test_zone_key_is_unique_per_grow(session: AsyncSession) -> None:
    grow = await _grow(session, 905)
    session.add_all(
        [
            Zone(grow_id=grow.id, key="canopy", name="Canopy"),
            Zone(grow_id=grow.id, key="canopy", name="Canopy 2"),
        ]
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_same_zone_key_allowed_in_different_grows(session: AsyncSession) -> None:
    first = await _grow(session, 906)
    second = await _grow(session, 907)
    session.add_all(
        [
            Zone(grow_id=first.id, key="canopy", name="Canopy"),
            Zone(grow_id=second.id, key="canopy", name="Canopy"),
        ]
    )
    await session.flush()


async def test_phase_targets_are_data_not_code(session: AsyncSession) -> None:
    """Zielwerte gehören in die Datenbank, nie in den Code (Spec §12)."""
    grow = await _grow(session, 908)
    phase = GrowPhase(
        grow_id=grow.id,
        name="flowering",
        ordinal=0,
        targets={"humidity": {"min": 45, "target": 55, "max": 62}},
    )
    session.add(phase)
    await session.flush()
    await session.refresh(phase)
    assert phase.targets["humidity"]["target"] == 55
    assert phase.is_current is False


async def test_phase_ordinal_is_unique_per_grow(session: AsyncSession) -> None:
    grow = await _grow(session, 909)
    session.add_all(
        [
            GrowPhase(grow_id=grow.id, name="veg", ordinal=0),
            GrowPhase(grow_id=grow.id, name="flower", ordinal=0),
        ]
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_deleting_a_grow_removes_its_zones(session: AsyncSession) -> None:
    grow = await _grow(session, 910)
    session.add(Zone(grow_id=grow.id, key="canopy", name="Canopy"))
    await session.flush()

    await session.delete(grow)
    await session.flush()
    remaining = await session.scalars(select(Zone).where(Zone.grow_id == grow.id))
    assert remaining.all() == []


# ── Sensoren ────────────────────────────────────────────────────────────────────


async def test_sensor_types_are_rows_not_an_enum(session: AsyncSession) -> None:
    """Ein unbekannter Typ muss sich ohne Codeänderung anlegen lassen (Spec §7)."""
    session.add(
        SensorType(
            id="chlorophyll_fluorescence",
            name="Chlorophyll-Fluoreszenz",
            unit="ratio",
            is_builtin=False,
            plugin="community-plantstress",
        )
    )
    await session.flush()
    assert await session.get(SensorType, "chlorophyll_fluorescence") is not None


async def test_sensor_type_range_must_be_ordered(session: AsyncSession) -> None:
    session.add(SensorType(id="broken", name="Broken", unit="x", min_value=10, max_value=1))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_sensor_calibration(session: AsyncSession) -> None:
    """Spec §54 nennt genau diesen Fall: ein Sensor liest 1,2 °C zu hoch."""
    await _sensor_type(session)
    sensor = Sensor(sensor_type_id="temperature", name="Canopy", offset=-1.2)
    assert sensor.calibrate(26.4) == pytest.approx(25.2)


async def test_sensor_external_key_unique_per_node(session: AsyncSession) -> None:
    await _sensor_type(session)
    node = Node(id="node-test-1", name="Node")
    session.add(node)
    await session.flush()
    session.add_all(
        [
            Sensor(node_id=node.id, sensor_type_id="temperature", name="A", external_key="t"),
            Sensor(node_id=node.id, sensor_type_id="temperature", name="B", external_key="t"),
        ]
    )
    with pytest.raises(IntegrityError):
        await session.flush()


# ── Geräte ─────────────────────────────────────────────────────────────────────


async def test_device_clamps_to_its_limits(session: AsyncSession) -> None:
    """Gerätegrenzen aus Spec §10 — die Safety Policy baut darauf auf (§34)."""
    device = Device(
        id="exhaust-test",
        name="Exhaust",
        type="exhaust",
        driver_type="simulation",
        min_output=20.0,
        max_output=75.0,
    )
    assert device.clamp(5.0) == 20.0
    assert device.clamp(99.0) == 75.0
    assert device.clamp(50.0) == 50.0


async def test_device_output_range_must_be_ordered(session: AsyncSession) -> None:
    session.add(
        Device(
            id="broken-device",
            name="Broken",
            type="exhaust",
            driver_type="simulation",
            min_output=80.0,
            max_output=20.0,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_device_output_cannot_exceed_percent(session: AsyncSession) -> None:
    session.add(
        Device(
            id="over-device",
            name="Over",
            type="light",
            driver_type="simulation",
            max_output=120.0,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_on_off_device_is_not_dimmable(session: AsyncSession) -> None:
    device = Device(
        id="relay-test",
        name="Relay",
        type="heater",
        driver_type="simulation",
        control_mode=ControlMode.ON_OFF,
    )
    assert device.is_dimmable is False


async def test_device_state_is_one_row_per_device(session: AsyncSession) -> None:
    device = Device(id="state-test", name="X", type="exhaust", driver_type="simulation")
    session.add(device)
    await session.flush()
    session.add(DeviceState(device_id=device.id, output=42.0, power=True))
    await session.flush()

    await session.refresh(device)
    assert device.state is not None
    assert device.state.output == 42.0


async def test_node_fallback_profile_is_stored(session: AsyncSession) -> None:
    """Der Node muss ohne Hub weiterlaufen können (Spec §36, §37)."""
    node = Node(
        id="node-fallback",
        name="Node",
        fallback_profile={"exhaust": 50, "circulation": 50, "irrigation": "disabled"},
    )
    session.add(node)
    await session.flush()
    await session.refresh(node)
    assert node.fallback_profile["exhaust"] == 50
    assert node.heartbeat_timeout_s == 60


# ── Zeitreihen ──────────────────────────────────────────────────────────────────


async def test_measurement_quality_must_be_a_fraction(session: AsyncSession) -> None:
    await _sensor_type(session)
    sensor = Sensor(sensor_type_id="temperature", name="S")
    session.add(sensor)
    await session.flush()
    session.add(
        Measurement(
            time=datetime.now(UTC),
            sensor_id=sensor.id,
            sensor_type_id="temperature",
            value=25.0,
            unit="celsius",
            quality=1.5,
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_measurements_are_stored_and_read_back(session: AsyncSession) -> None:
    await _sensor_type(session)
    sensor = Sensor(sensor_type_id="temperature", name="S")
    session.add(sensor)
    await session.flush()

    start = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
    session.add_all(
        Measurement(
            time=start + timedelta(seconds=10 * i),
            sensor_id=sensor.id,
            sensor_type_id="temperature",
            value=25.0 + i * 0.1,
            unit="celsius",
        )
        for i in range(6)
    )
    await session.flush()

    rows = (
        await session.scalars(
            select(Measurement).where(Measurement.sensor_id == sensor.id).order_by(Measurement.time)
        )
    ).all()
    assert len(rows) == 6
    assert rows[0].value == pytest.approx(25.0)
    assert rows[-1].value == pytest.approx(25.5)


async def test_time_series_tables_are_hypertables(session: AsyncSession) -> None:
    """ADR-0002: Messwerte liegen in TimescaleDB-Hypertables, nicht in Heap-Tabellen."""
    result = await session.execute(
        text("SELECT hypertable_name FROM timescaledb_information.hypertables")
    )
    names = {row[0] for row in result}
    assert {"measurement", "device_output", "derived_metric"} <= names


async def test_compression_and_retention_policies_exist(session: AsyncSession) -> None:
    """Ein Raspberry Pi soll Jahre an Messwerten halten können."""
    result = await session.execute(
        text(
            "SELECT proc_name, hypertable_name FROM timescaledb_information.jobs "
            "WHERE proc_name IN ('policy_compression', 'policy_retention')"
        )
    )
    jobs = {(row[0], row[1]) for row in result}
    for table in ("measurement", "device_output", "derived_metric"):
        assert ("policy_compression", table) in jobs
        assert ("policy_retention", table) in jobs


async def test_derived_metric_records_its_inputs(session: AsyncSession) -> None:
    """Eine berechnete Zahl muss nachvollziehbar sein (Spec §2, §21)."""
    grow = await _grow(session, 911)
    session.add(
        DerivedMetric(
            time=datetime.now(UTC),
            grow_id=grow.id,
            metric="vpd",
            value=1.29,
            unit="kpa",
            inputs={"temperature": 25.2, "humidity": 57.8},
        )
    )
    await session.flush()
    row = await session.scalar(select(DerivedMetric).where(DerivedMetric.grow_id == grow.id))
    assert row is not None
    assert row.inputs["temperature"] == 25.2


async def test_device_output_history_is_written(session: AsyncSession) -> None:
    device = Device(id="hist-test", name="X", type="exhaust", driver_type="simulation")
    session.add(device)
    await session.flush()
    session.add(
        DeviceOutput(
            time=datetime.now(UTC),
            device_id=device.id,
            power=True,
            output=47.0,
            power_w=40.0,
            energy_wh=0.11,
        )
    )
    await session.flush()
    row = await session.scalar(select(DeviceOutput).where(DeviceOutput.device_id == device.id))
    assert row is not None
    assert row.output == 47.0


# ── Events ──────────────────────────────────────────────────────────────────────


async def test_grow_event_stores_payload(session: AsyncSession) -> None:
    """Beispiel aus Spec §16: Bewässerung mit Menge."""
    grow = await _grow(session, 912)
    session.add(
        GrowEvent(
            grow_id=grow.id,
            occurred_at=datetime.now(UTC),
            type="irrigation",
            source=EventSource.MANUAL,
            payload={"amount_ml": 2200},
        )
    )
    await session.flush()
    event = await session.scalar(select(GrowEvent).where(GrowEvent.grow_id == grow.id))
    assert event is not None
    assert event.payload["amount_ml"] == 2200
    assert event.show_on_timeline is True


def test_the_measurement_index_that_the_switching_path_needs_exists() -> None:
    """**Der teuerste Zugriff im Regelkreis, und er hatte keinen Index** (Review P1-5).

    `ActuationGateway._build_context` fragt bei **jeder** Schalthandlung nach dem jüngsten
    Messwert des Grows — `WHERE grow_id = ?`, ohne `sensor_type_id`. Aus
    `ix_measurement_grow_type_time (grow_id, sensor_type_id, time)` lässt sich das nicht
    beantworten, solange die zweite Spalte offen ist.

    Solange nur **ein** Grow Daten liefert, fällt das nicht auf: der Planer liest den
    Primärschlüssel rückwärts, und die erste Zeile passt. Sobald ein zweiter Grow läuft
    oder der erste endet, muss derselbe Scan über alle jüngeren Zeilen der anderen Grows —
    gemessen an 1,8 Mio. Zeilen: **72,3 ms, 19 335 Puffer, 900 000 verworfene Zeilen**.
    Mit `(grow_id, time)`: **0,01 ms, 4 Puffer, keine verworfene Zeile**.

    Als Test am Modell und nicht als `EXPLAIN`: der Planer wählt auf einer leeren
    Testtabelle ohnehin einen Seq Scan, und eine Zusicherung darüber wäre eine über die
    Datenmenge des Testlaufs. Was hier geprüft wird, ist das Einzige, was dauerhaft gilt —
    dass der Index da ist.
    """
    from sqlalchemy import Table

    from core.database import Base

    tabelle = Base.metadata.tables["measurement"]
    assert isinstance(tabelle, Table)
    spalten = {
        str(index.name): tuple(column.name for column in index.columns) for index in tabelle.indexes
    }
    assert spalten.get("ix_measurement_grow_time") == ("grow_id", "time")
