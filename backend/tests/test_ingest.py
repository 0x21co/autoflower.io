"""Telemetrie-Ingest (Spec §14)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import FrozenClock
from core.errors import TooManyError
from core.events import Event, EventBus
from devices.models import Node
from grow.models import Grow
from sensors.events import ImplausibleValue, MeasurementRecorded
from sensors.ingest import IngestService, IngestThrottle
from sensors.models import Measurement, Sensor
from sensors.schemas import MeasurementIn
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def fixtures(session: AsyncSession) -> dict[str, object]:
    """Ein Grow mit Node und zwei Sensoren."""
    grow = Grow(number=700, name="Ingest", started_at=date(2026, 8, 1))
    session.add(grow)
    await ensure_sensor_types(session)
    node = Node(id="node-ingest", name="Node")
    session.add(node)
    await session.flush()

    canopy = Sensor(
        grow_id=grow.id,
        node_id=node.id,
        sensor_type_id="temperature",
        name="Canopy",
        external_key="temperature",
    )
    calibrated = Sensor(
        grow_id=grow.id,
        sensor_type_id="temperature",
        name="Kalibriert",
        offset=-1.2,
        scale=1.0,
    )
    disabled = Sensor(grow_id=grow.id, sensor_type_id="temperature", name="Aus", enabled=False)
    session.add_all([canopy, calibrated, disabled])
    await session.flush()
    return {
        "grow": grow,
        "node": node,
        "canopy": canopy,
        "calibrated": calibrated,
        "disabled": disabled,
    }


def _service(session: AsyncSession, events: EventBus, clock: FrozenClock) -> IngestService:
    return IngestService(session=session, clock=clock, events=events)


async def test_measurement_is_stored(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=25.4, unit="celsius")]
    )

    assert result.accepted == 1
    assert result.rejected == 0
    row = await session.scalar(select(Measurement).where(Measurement.sensor_id == sensor.id))
    assert row is not None
    assert row.value == pytest.approx(25.4)
    assert row.unit == "celsius"
    assert row.grow_id == sensor.grow_id


async def test_sensor_can_be_addressed_by_node_and_type(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Ein Node kennt seine Kanäle, nicht die UUIDs der Plattform (Spec §6)."""
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(node_id="node-ingest", type="temperature", value=24.0)]
    )
    assert result.accepted == 1


async def test_unknown_sensor_is_rejected_with_a_reason(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id="gibt-es-nicht", value=25.0)]
    )
    assert result.accepted == 0
    assert result.rejections[0].reason == "unknown_sensor"


async def test_disabled_sensor_is_rejected(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    sensor: Sensor = fixtures["disabled"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=25.0)]
    )
    assert result.rejections[0].reason == "sensor_disabled"


async def test_wrong_unit_is_rejected_not_silently_stored(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Ein Fahrenheit-Wert als Celsius gespeichert ist schlimmer als kein Wert."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=77.7, unit="fahrenheit")]
    )
    assert result.accepted == 0
    assert result.rejections[0].reason == "unit_mismatch"
    assert (
        await session.scalar(select(Measurement).where(Measurement.sensor_id == sensor.id)) is None
    )


async def test_calibration_is_applied(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Spec §54: ein Sensor liest 1,2 °C zu hoch."""
    sensor: Sensor = fixtures["calibrated"]  # type: ignore[assignment]
    await _service(session, events, clock).ingest([MeasurementIn(sensor_id=sensor.id, value=26.4)])
    row = await session.scalar(select(Measurement).where(Measurement.sensor_id == sensor.id))
    assert row is not None
    assert row.value == pytest.approx(25.2)


async def test_implausible_value_is_flagged_but_kept(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Ein defekter Sensor darf nicht wie ein stummer Sensor aussehen (Spec §29)."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    seen: list[Event] = []
    events.subscribe(ImplausibleValue, seen.append)

    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=850.0)]
    )

    assert result.accepted == 1
    assert result.flagged == 1
    row = await session.scalar(select(Measurement).where(Measurement.sensor_id == sensor.id))
    assert row is not None
    assert row.quality == 0.0
    assert len(seen) == 1


async def test_plausible_value_keeps_its_quality(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=25.0, quality=0.98)]
    )
    row = await session.scalar(select(Measurement).where(Measurement.sensor_id == sensor.id))
    assert row is not None
    assert row.quality == pytest.approx(0.98)


async def test_resent_batch_does_not_duplicate(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """MQTT liefert at-least-once — derselbe Zeitstempel darf nicht doppelt landen."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    moment = clock.now() - timedelta(days=1)
    service = _service(session, events, clock)

    await service.ingest([MeasurementIn(sensor_id=sensor.id, timestamp=moment, value=25.0)])
    await service.ingest([MeasurementIn(sensor_id=sensor.id, timestamp=moment, value=25.9)])

    rows = (
        await session.scalars(select(Measurement).where(Measurement.sensor_id == sensor.id))
    ).all()
    assert len(rows) == 1
    assert rows[0].value == pytest.approx(25.9)


async def test_last_value_takes_the_newest_not_the_last(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Nodes senden nicht garantiert sortiert."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    base = clock.now() - timedelta(days=1)
    await _service(session, events, clock).ingest(
        [
            MeasurementIn(sensor_id=sensor.id, timestamp=base + timedelta(seconds=20), value=26.0),
            MeasurementIn(sensor_id=sensor.id, timestamp=base, value=24.0),
        ]
    )
    await session.refresh(sensor)
    assert sensor.last_value == pytest.approx(26.0)
    assert sensor.last_seen_at == base + timedelta(seconds=20)


async def test_timestamp_defaults_to_receipt_time(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    await _service(session, events, clock).ingest([MeasurementIn(sensor_id=sensor.id, value=25.0)])
    row = await session.scalar(select(Measurement).where(Measurement.sensor_id == sensor.id))
    assert row is not None
    assert row.time == clock.now()


async def test_recorded_event_is_published(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Rule Engine und WebSocket-Layer hängen an diesem Event."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    seen: list[MeasurementRecorded] = []
    events.subscribe(MeasurementRecorded, seen.append)

    await _service(session, events, clock).ingest([MeasurementIn(sensor_id=sensor.id, value=25.4)])

    assert len(seen) == 1
    assert seen[0].sensor_id == sensor.id
    assert seen[0].value == pytest.approx(25.4)
    assert seen[0].unit == "celsius"


async def test_mixed_batch_keeps_the_good_values(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Ein falsch konfigurierter Kanal darf nicht den ganzen Stapel kosten."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [
            MeasurementIn(sensor_id=sensor.id, value=25.0),
            MeasurementIn(sensor_id="unbekannt", value=25.0),
            MeasurementIn(
                sensor_id=sensor.id, timestamp=clock.now() - timedelta(days=1), value=24.0
            ),
        ]
    )
    assert result.accepted == 2
    assert result.rejected == 1
    assert result.rejections[0].index == 1


async def test_empty_batch_is_a_noop(
    session: AsyncSession, events: EventBus, clock: FrozenClock
) -> None:
    result = await _service(session, events, clock).ingest([])
    assert result.accepted == 0


def test_naive_timestamp_is_refused() -> None:
    """Ohne Zeitzone ist ein Zeitstempel nicht eindeutig."""
    with pytest.raises(ValueError, match="Zeitzone"):
        MeasurementIn(sensor_id="x", value=1.0, timestamp=datetime(2026, 1, 1, 12, 0))


def test_measurement_needs_an_addressable_sensor() -> None:
    with pytest.raises(ValueError, match="sensor_id"):
        MeasurementIn(value=1.0)


async def test_duplicate_within_one_batch_is_deduplicated(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Zwei Werte desselben Sensors ohne Zeitstempel landen auf derselben Zeile.

    PostgreSQL kann mit `ON CONFLICT DO UPDATE` dieselbe Zeile nicht zweimal in einem
    Befehl ändern. Der Ingest dedupliziert deshalb vorher — der spätere Wert gewinnt,
    und die Bilanz weist das aus, statt es zu verschweigen.
    """
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [
            MeasurementIn(sensor_id=sensor.id, value=25.4),
            MeasurementIn(sensor_id=sensor.id, value=25.5),
        ]
    )

    assert result.accepted == 2
    assert result.deduplicated == 1
    rows = (
        await session.scalars(select(Measurement).where(Measurement.sensor_id == sensor.id))
    ).all()
    assert len(rows) == 1
    assert rows[0].value == pytest.approx(25.5)


async def test_distinct_timestamps_are_not_deduplicated(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    base = clock.now() - timedelta(days=1)
    result = await _service(session, events, clock).ingest(
        [
            MeasurementIn(sensor_id=sensor.id, timestamp=base, value=25.4),
            MeasurementIn(sensor_id=sensor.id, timestamp=base + timedelta(seconds=10), value=25.5),
        ]
    )
    assert result.deduplicated == 0
    assert result.accepted == 2


async def test_events_are_published_once_per_stored_row(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Ein verworfenes Duplikat darf keinen Event auslösen — sonst zählt die Rule
    Engine denselben Messwert zweimal."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    seen: list[MeasurementRecorded] = []
    events.subscribe(MeasurementRecorded, seen.append)

    await _service(session, events, clock).ingest(
        [
            MeasurementIn(sensor_id=sensor.id, value=25.4),
            MeasurementIn(sensor_id=sensor.id, value=25.5),
        ]
    )
    assert len(seen) == 1


# ── Mengenbegrenzung am Ingest (WP-183b) ──────────────────────────────────────


def test_a_normal_node_is_never_slowed_down() -> None:
    """Zwanzig Sensoren im Zehn-Sekunden-Takt sind 120 je Minute. Die Vorgabe ist 600.

    Der Test, der zuerst grün sein muss: eine Begrenzung, die den Alltag trifft, wird
    hochgesetzt, bis sie nichts mehr tut.
    """
    throttle = IngestThrottle(FrozenClock(), max_per_minute=600)
    for _ in range(6):
        throttle.check("node-01", 20)


def test_beyond_the_limit_the_batch_is_refused() -> None:
    throttle = IngestThrottle(FrozenClock(), max_per_minute=100)
    throttle.check("node-01", 100)
    with pytest.raises(TooManyError):
        throttle.check("node-01", 1)


def test_an_oversized_batch_is_refused_whole() -> None:
    """Kein halbes Annehmen.

    `IngestResult` unterscheidet angenommen und abgelehnt **je Wert**, nicht „die ersten
    n". Ein teilweise angenommener Stapel wäre eine Bilanz, die der Node nicht deuten kann.
    """
    throttle = IngestThrottle(FrozenClock(), max_per_minute=100)
    with pytest.raises(TooManyError):
        throttle.check("node-01", 101)
    # Und der abgewiesene Stapel wurde auch nicht angerechnet.
    throttle.check("node-01", 100)


def test_the_window_moves_on() -> None:
    clock = FrozenClock()
    throttle = IngestThrottle(clock, max_per_minute=100)
    throttle.check("node-01", 100)
    clock.advance(60.0)
    throttle.check("node-01", 100)


def test_one_loud_node_does_not_silence_the_others() -> None:
    """Je Node gezählt, nicht je Anlage.

    Sonst brächte ein einziger fehlkonfigurierter Node alle anderen zum Schweigen — und
    das sähe für den Betreiber aus wie ein Ausfall der Anlage.
    """
    throttle = IngestThrottle(FrozenClock(), max_per_minute=100)
    throttle.check("node-01", 100)
    throttle.check("node-02", 100)
    with pytest.raises(TooManyError):
        throttle.check("node-01", 1)


def test_nameless_ingest_shares_one_counter() -> None:
    """Ohne Token sind zwei Einspeisungen nicht auseinanderzuhalten.

    Ein gemeinsamer Zähler ist ehrlicher als gar keiner. Der Fall gibt es nur ohne
    `require_node_token` und damit nie in einer öffentlichen Anlage (ADR-0025).
    """
    throttle = IngestThrottle(FrozenClock(), max_per_minute=100)
    throttle.check(None, 100)
    with pytest.raises(TooManyError):
        throttle.check(None, 1)


def test_zero_switches_the_limit_off() -> None:
    """`0` schaltet ab — ausdrücklich, nicht als Nebenwirkung eines Betriebsmodus."""
    throttle = IngestThrottle(FrozenClock(), max_per_minute=0)
    assert throttle.enabled is False
    for _ in range(100):
        throttle.check("node-01", 10_000)


def test_the_message_names_the_setting() -> None:
    """Wer 429 bekommt, soll ohne Quelltext wissen, an welcher Schraube er dreht."""
    throttle = IngestThrottle(FrozenClock(), max_per_minute=10)
    with pytest.raises(TooManyError, match="MOTHERPLANT_INGEST_MAX_PER_MINUTE"):
        throttle.check("node-01", 11)


# ── Bindung an die authentifizierte Node (S2, dem Review vom 2026-09-08) ─────


@pytest.fixture
async def zwei_nodes(session: AsyncSession) -> dict[str, object]:
    """Zwei Nodes mit je einem Sensor, dazu ein Sensor ohne Node.

    Der Sensor ohne Node ist der Hub-eigene Fall: er gehört keinem Gerät und darf
    deshalb auch von keinem Gerät bespielt werden.
    """
    grow = Grow(number=911, name="Bindung", started_at=date(2026, 8, 1))
    session.add(grow)
    await ensure_sensor_types(session)
    session.add_all([Node(id="node-a", name="A"), Node(id="node-b", name="B")])
    await session.flush()

    eigener = Sensor(
        grow_id=grow.id, node_id="node-a", sensor_type_id="temperature", name="Sensor von A"
    )
    fremder = Sensor(
        grow_id=grow.id, node_id="node-b", sensor_type_id="temperature", name="Sensor von B"
    )
    ohne_node = Sensor(grow_id=grow.id, sensor_type_id="humidity", name="Am Hub")
    session.add_all([eigener, fremder, ohne_node])
    await session.flush()
    return {"grow": grow, "eigener": eigener, "fremder": fremder, "ohne_node": ohne_node}


async def test_a_node_writes_for_its_own_sensor(
    session: AsyncSession, events: EventBus, clock: FrozenClock, zwei_nodes: dict[str, object]
) -> None:
    """Der Normalfall bleibt der Normalfall."""
    eigener: Sensor = zwei_nodes["eigener"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=eigener.id, value=22.0)], node_id="node-a"
    )

    assert result.accepted == 1
    assert result.rejected == 0


async def test_a_node_cannot_write_for_a_foreign_sensor(
    session: AsyncSession, events: EventBus, clock: FrozenClock, zwei_nodes: dict[str, object]
) -> None:
    """**Die Lücke aus S2, nachgewiesen und geschlossen.**

    Vor diesem Test konnte ein gültiges Token von Node A für die Sensoren von Node B
    derselben Anlage schreiben: der Endpunkt prüfte das Token, gab dem `IngestService`
    aber nur die Messwerte weiter — nie die Identität. Gemessen am 2026-09-08:
    `accepted=1`, und der Wert 99,9 stand in der Zeitreihe des fremden Sensors.

    Damit liessen sich Dashboard, Kennzahlen, Alarme und die lokale Automation eines
    anderen Geräts beeinflussen (§16).
    """
    fremder: Sensor = zwei_nodes["fremder"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=fremder.id, value=99.9)], node_id="node-a"
    )

    assert result.accepted == 0
    assert result.rejections[0].reason == "foreign_sensor"
    assert (
        await session.scalar(select(Measurement).where(Measurement.sensor_id == fremder.id)) is None
    ), "der Wert darf die Zeitreihe des fremden Sensors nicht erreichen"


async def test_a_node_cannot_claim_a_foreign_node_id(
    session: AsyncSession, events: EventBus, clock: FrozenClock, zwei_nodes: dict[str, object]
) -> None:
    """**`node_id` im Rumpf ist eine Behauptung des Absenders, keine Identität.**

    Der zweite Adressierungsweg (`node_id` + `type`) löst den Sensor über die im Rumpf
    genannte Node auf. Ohne Bindung war das ein zweiter Weg zu fremden Sensoren — mit
    demselben Ergebnis wie über eine fremde `sensor_id`, nur unauffälliger.
    """
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(node_id="node-b", type="temperature", value=99.9)], node_id="node-a"
    )

    assert result.accepted == 0
    assert result.rejections[0].reason == "foreign_node"


async def test_a_node_cannot_write_for_a_sensor_without_a_node(
    session: AsyncSession, events: EventBus, clock: FrozenClock, zwei_nodes: dict[str, object]
) -> None:
    """Ein Sensor am Hub gehört keinem Gerät — also auch nicht diesem."""
    ohne_node: Sensor = zwei_nodes["ohne_node"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=ohne_node.id, value=55.0)], node_id="node-a"
    )

    assert result.accepted == 0
    assert result.rejections[0].reason == "foreign_sensor"


async def test_without_an_authenticated_node_nothing_changes(
    session: AsyncSession, events: EventBus, clock: FrozenClock, zwei_nodes: dict[str, object]
) -> None:
    """**Form A bleibt, wie sie war** (Übergabe §14, Punkt 4).

    Ohne verlangtes Token gibt es keine Identität, an die etwas gebunden werden könnte —
    die namenlose Einspeisung im Heimnetz ist erlaubt (ADR-0008). Dieselbe Vorgabe gilt
    für die vertrauten internen Aufrufer: die Simulation und die MQTT-Brücke lösen ihren
    Sensor selbst auf, letztere über ein Topic, das der Broker bereits je Node begrenzt
    (WP-213).
    """
    fremder: Sensor = zwei_nodes["fremder"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=fremder.id, value=21.0)]
    )

    assert result.accepted == 1


async def test_one_foreign_value_does_not_cost_the_whole_batch(
    session: AsyncSession, events: EventBus, clock: FrozenClock, zwei_nodes: dict[str, object]
) -> None:
    """Dieselbe Haltung wie bei jeder anderen Ablehnung: der Rest des Stapels zählt.

    Ein Node mit einem falsch konfigurierten Kanal soll nicht seine ganze Lieferung
    verlieren — die Bilanz sagt, was abgelehnt wurde und warum.
    """
    eigener: Sensor = zwei_nodes["eigener"]  # type: ignore[assignment]
    fremder: Sensor = zwei_nodes["fremder"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [
            MeasurementIn(sensor_id=eigener.id, value=22.0),
            MeasurementIn(sensor_id=fremder.id, value=99.9),
        ],
        node_id="node-a",
    )

    assert result.accepted == 1
    assert result.rejected == 1
    assert result.rejections[0].reason == "foreign_sensor"


# ── Endliche Werte und begrenzte Zeit (S3, dem Review vom 2026-09-08) ────────


async def test_nan_is_rejected_not_stored(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """**Vor dem Fix bestand `NaN` jeden Bereichsvergleich.**

    `NaN < x` und `NaN > x` ergeben beide `false` — die Plausibilitätsprüfung hätte den
    Wert durchgelassen und ihn als `Sensor.last_value` in jede Folgeberechnung getragen
    (VPD, Alerts, Dashboard). Nachgewiesen am 2026-09-08: `accepted=1`,
    `sensor.last_value` war `NaN`.
    """
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=float("nan"))]
    )

    assert result.accepted == 0
    assert result.rejections[0].reason == "non_finite_value"
    await session.refresh(sensor)
    assert sensor.last_value is None


async def test_infinity_is_rejected_not_stored(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=float("inf"))]
    )

    assert result.accepted == 0
    assert result.rejections[0].reason == "non_finite_value"


async def test_a_timestamp_far_in_the_future_is_rejected(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Ohne diese Grenze hielte ein Zeitstempel weit in der Zukunft einen Sensor
    dauerhaft „frisch", ohne dass je wieder etwas ankäme (§35)."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=22.0, timestamp=clock.now() + timedelta(days=1))]
    )

    assert result.accepted == 0
    assert result.rejections[0].reason == "timestamp_in_future"


async def test_a_small_clock_skew_is_tolerated(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Ein Node ohne NTP soll nicht an einer scharfen Grenze scheitern."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [
            MeasurementIn(
                sensor_id=sensor.id, value=22.0, timestamp=clock.now() + timedelta(minutes=2)
            )
        ]
    )

    assert result.accepted == 1


async def test_a_timestamp_from_1970_is_rejected(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Eine Uhr ohne Batterie und ohne gesetztes Datum ist kein Nachholfall."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=22.0, timestamp=datetime(1970, 1, 2, tzinfo=UTC))]
    )

    assert result.accepted == 0
    assert result.rejections[0].reason == "timestamp_too_old"


async def test_nachholen_after_an_outage_is_still_accepted(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Ein Nachholbatch nach Tagen Netzausfall ist der Normalfall, kein Angriff."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    result = await _service(session, events, clock).ingest(
        [MeasurementIn(sensor_id=sensor.id, value=22.0, timestamp=clock.now() - timedelta(days=5))]
    )

    assert result.accepted == 1


async def test_last_seen_at_never_moves_backwards(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """**Die Lücke aus S3, nachgewiesen und geschlossen.**

    Vor dem Fix gewann innerhalb eines Batches der jüngste Wert, aber nie gegen den
    bereits gespeicherten Stand verglichen — ein nachträglich ankommender alter Batch
    (ein wiederholter MQTT-Stapel, eine nachgelieferte Warteschlange) drehte
    `last_seen_at` und `last_value` zurück. Nachgewiesen am 2026-09-08.
    """
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    jetzt = clock.now()
    service = _service(session, events, clock)

    await service.ingest([MeasurementIn(sensor_id=sensor.id, value=20.0, timestamp=jetzt)])
    await session.refresh(sensor)
    vorher = sensor.last_seen_at
    assert vorher == jetzt

    result = await service.ingest(
        [MeasurementIn(sensor_id=sensor.id, value=999.0, timestamp=jetzt - timedelta(hours=5))]
    )

    assert result.accepted == 1, "der Messwert selbst wird gespeichert — er ist Historie"
    await session.refresh(sensor)
    assert sensor.last_seen_at == vorher, "aber der aktuelle Zustand bleibt der juengere"
    assert sensor.last_value == pytest.approx(20.0)


async def test_a_newer_value_in_the_same_batch_still_wins(
    session: AsyncSession, events: EventBus, clock: FrozenClock, fixtures: dict[str, object]
) -> None:
    """Die Reihenfolge innerhalb eines Batches bleibt wie vorher — nur unsortiert."""
    sensor: Sensor = fixtures["canopy"]  # type: ignore[assignment]
    jetzt = clock.now()

    result = await _service(session, events, clock).ingest(
        [
            MeasurementIn(sensor_id=sensor.id, value=1.0, timestamp=jetzt - timedelta(minutes=5)),
            MeasurementIn(sensor_id=sensor.id, value=2.0, timestamp=jetzt),
        ]
    )

    assert result.accepted == 2
    await session.refresh(sensor)
    assert sensor.last_value == pytest.approx(2.0)
    assert sensor.last_seen_at == jetzt
