"""Zusammenspiel mit einem echten Broker (Spec §6, §45).

Diese Tests brauchen den Mosquitto aus dem Compose-Stack. Ist er nicht erreichbar,
werden sie übersprungen — ein fehlender Broker soll den Testlauf nicht rot machen,
aber es steht dann im Bericht.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import Clock, SystemClock
from core.config import Mode, Settings
from core.database import Database
from core.events import Event, EventBus
from devices.models import Node, NodeStatus
from devices.mqtt import MqttClient
from devices.schemas import DeviceState
from devices.telemetry import MqttTelemetryBridge
from drivers.mqtt import MqttDriver
from grow.models import Grow, Zone
from sensors.events import SensorWentStale
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types

GROW_NUMBER = 501
GROW_KEY = "501"
NODE_ID = "node-it"


def _settings(base_url: str) -> Settings:
    return Settings(
        _env_file=None,
        mode=Mode.SIMULATION,
        log_format="text",
        log_level="WARNING",
        mqtt_enabled=True,
        mqtt_client_id="motherplant-test",
        # **Ein eigenes Topic-Praefix, sonst schreibt der Testlauf in die Produktivanlage**
        # (WP-136). Diese Tests laufen absichtlich gegen den echten Mosquitto — und auf
        # einem Hub, auf dem `scripts/check.sh` ausgefuehrt wird, hoert das laufende
        # Backend auf demselben Broker mit demselben Praefix mit. Es hat die Testnachrichten
        # entgegengenommen und `node-it` und `node-neu` in der **echten** Datenbank
        # angelegt; auf dem Hetzner-Server und auf dem NUC des Benutzers stehen sie beide.
        #
        # `grow-test` ist eine eigene Topic-Ebene: die Produktivanlage abonniert `grow/#`,
        # und das trifft `grow-test/...` nicht.
        mqtt_base_topic="grow-test",
        database_url=base_url,
    )


@pytest.fixture
async def broker(migrated_database: str) -> AsyncIterator[MqttClient]:
    """Verbundener Client. Überspringt den Test, wenn kein Broker antwortet."""
    client = MqttClient(_settings(migrated_database), SystemClock())
    await client.start()
    if not await client.wait_connected(timeout_s=5.0):
        await client.stop()
        pytest.skip(f"kein MQTT-Broker erreichbar: {client.last_error}")
    try:
        yield client
    finally:
        await client.stop()


@pytest.fixture
async def bridge(
    broker: MqttClient, migrated_database: str, events: EventBus
) -> AsyncIterator[MqttTelemetryBridge]:
    database = Database(_settings(migrated_database))
    instance = MqttTelemetryBridge(
        client=broker,
        session_factory=database.session_factory,
        clock=SystemClock(),
        events=events,
    )
    await instance.start()
    try:
        yield instance
    finally:
        await instance.stop()
        await database.close()


@pytest.fixture
async def grow_with_sensors(committed_session: AsyncSession) -> dict[str, str]:
    """Grow #501 mit Node, Zone Canopy und zwei Sensoren — committed."""
    session = committed_session
    await ensure_sensor_types(session)
    grow = Grow(number=GROW_NUMBER, name="MQTT", started_at=date(2026, 8, 1))
    node = Node(id=NODE_ID, name="Node IT", location="Canopy")
    session.add_all([grow, node])
    await session.flush()
    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    session.add(zone)
    await session.flush()
    sensors = {}
    for type_id in ("temperature", "humidity"):
        sensor = Sensor(
            grow_id=grow.id,
            zone_id=zone.id,
            node_id=node.id,
            sensor_type_id=type_id,
            name=f"Canopy {type_id}",
            external_key=type_id,
        )
        session.add(sensor)
        await session.flush()
        sensors[type_id] = sensor.id
    await session.commit()
    return {"grow_id": grow.id, "zone_id": zone.id, **sensors}


async def _settle(bridge: MqttTelemetryBridge, expected: int = 1) -> int:
    """Wartet auf die Zustellung und schreibt den Puffer.

    Kurzes Warten, weil der Broker die Nachricht erst zustellen muss; dann wird
    ausdrücklich geleert, statt auf das Intervall zu warten.
    """
    for _ in range(50):
        await asyncio.sleep(0.05)
        written = await bridge.flush()
        if written >= expected:
            return written
    return 0


# ── Telemetrie ──────────────────────────────────────────────────────────────────


async def test_single_value_reaches_the_database(
    broker: MqttClient,
    bridge: MqttTelemetryBridge,
    grow_with_sensors: dict[str, str],
    session: AsyncSession,
) -> None:
    await broker.publish(broker.topics.telemetry(GROW_KEY, NODE_ID, "temperature"), "25.4", qos=0)
    assert await _settle(bridge) == 1

    row = await session.scalar(
        select(Measurement).where(Measurement.sensor_id == grow_with_sensors["temperature"])
    )
    assert row is not None
    assert row.value == pytest.approx(25.4)
    assert row.unit == "celsius"


async def test_zone_key_works_as_source(
    broker: MqttClient,
    bridge: MqttTelemetryBridge,
    grow_with_sensors: dict[str, str],
    session: AsyncSession,
) -> None:
    """Die Form aus Spec §45: `grow/001/node/canopy/temperature`."""
    await broker.publish(broker.topics.telemetry(GROW_KEY, "canopy", "temperature"), "24.1", qos=0)
    assert await _settle(bridge) == 1

    row = await session.scalar(
        select(Measurement).where(Measurement.sensor_id == grow_with_sensors["temperature"])
    )
    assert row is not None
    assert row.value == pytest.approx(24.1)


async def test_value_under_a_former_grow_segment_still_finds_the_sensor(
    broker: MqttClient,
    bridge: MqttTelemetryBridge,
    grow_with_sensors: dict[str, str],
    session: AsyncSession,
) -> None:
    """Sensoren sind in ein neues Grow umgezogen, der Node sendet noch unter dem alten."""
    await broker.publish(broker.topics.telemetry("099", NODE_ID, "temperature"), "23.3", qos=0)
    assert await _settle(bridge) == 1

    row = await session.scalar(
        select(Measurement).where(Measurement.sensor_id == grow_with_sensors["temperature"])
    )
    assert row is not None
    assert row.value == pytest.approx(23.3)
    assert bridge.statistics.grow_segment_fallback == 1


async def test_full_payload_keeps_the_measurement_time(
    broker: MqttClient,
    bridge: MqttTelemetryBridge,
    grow_with_sensors: dict[str, str],
    session: AsyncSession,
) -> None:
    """Der Zeitpunkt der Messung ist besser als der der Zustellung (Spec §14)."""
    measured_at = datetime.now(UTC) - timedelta(minutes=5)
    await broker.publish(
        broker.topics.telemetry(GROW_KEY, NODE_ID, "temperature"),
        json.dumps(
            {
                "value": 26.2,
                "timestamp": measured_at.isoformat(),
                "unit": "celsius",
                "quality": 0.98,
            }
        ),
        qos=0,
    )
    assert await _settle(bridge) == 1

    row = await session.scalar(
        select(Measurement).where(Measurement.sensor_id == grow_with_sensors["temperature"])
    )
    assert row is not None
    assert row.quality == pytest.approx(0.98)
    assert abs((row.time - measured_at).total_seconds()) < 1.0


async def test_batched_payload_writes_all_values(
    broker: MqttClient,
    bridge: MqttTelemetryBridge,
    grow_with_sensors: dict[str, str],
    session: AsyncSession,
) -> None:
    """Bei zwanzig Sensoren an einem Node sind Einzelnachrichten Verschwendung."""
    await broker.publish(
        broker.topics.telemetry(GROW_KEY, "canopy"),
        json.dumps({"measurements": {"temperature": 25.0, "humidity": 57.8}}),
        qos=0,
    )
    assert await _settle(bridge, expected=2) == 2

    rows = (await session.scalars(select(Measurement))).all()
    assert {row.sensor_type_id for row in rows} == {"temperature", "humidity"}


async def test_wrong_unit_is_rejected(
    broker: MqttClient,
    bridge: MqttTelemetryBridge,
    grow_with_sensors: dict[str, str],
    session: AsyncSession,
) -> None:
    await broker.publish(
        broker.topics.telemetry(GROW_KEY, NODE_ID, "temperature"),
        json.dumps({"value": 77.7, "unit": "fahrenheit"}),
        qos=0,
    )
    await _settle(bridge)
    assert (await session.scalars(select(Measurement))).all() == []


async def test_unresolved_topic_is_counted_and_named(
    broker: MqttClient, bridge: MqttTelemetryBridge, grow_with_sensors: dict[str, str]
) -> None:
    """Ein Tippfehler in der Node-Konfiguration muss sichtbar werden."""
    await broker.publish(broker.topics.telemetry(GROW_KEY, NODE_ID, "temperatuer"), "25.0", qos=0)
    for _ in range(40):
        await asyncio.sleep(0.05)
        await bridge.flush()
        if bridge.statistics.unresolved:
            break

    assert bridge.statistics.unresolved >= 1
    assert any("temperatuer" in key for key in bridge.statistics.unresolved_topics)


async def test_malformed_payload_is_counted_not_stored(
    broker: MqttClient, bridge: MqttTelemetryBridge, grow_with_sensors: dict[str, str]
) -> None:
    await broker.publish(
        broker.topics.telemetry(GROW_KEY, NODE_ID, "temperature"), "keine Zahl", qos=0
    )
    for _ in range(40):
        await asyncio.sleep(0.05)
        if bridge.statistics.malformed:
            break
    assert bridge.statistics.malformed >= 1


# ── Nodes ───────────────────────────────────────────────────────────────────────


async def test_unknown_node_is_discovered(
    broker: MqttClient, bridge: MqttTelemetryBridge, session: AsyncSession
) -> None:
    """Ein neuer Node wird angelegt — Geräte aber nicht (Spec §10)."""
    await broker.publish(
        broker.topics.node_status(GROW_KEY, "node-neu"),
        json.dumps({"uptime_s": 12, "firmware": "1.5.0"}),
        qos=0,
    )
    for _ in range(40):
        await asyncio.sleep(0.05)
        if bridge.statistics.nodes_discovered:
            break

    node = await session.get(Node, "node-neu")
    assert node is not None
    assert node.status is NodeStatus.ONLINE
    assert node.firmware_version == "1.5.0"
    assert node.extra["discovered_via"] == "mqtt"


async def test_heartbeat_updates_last_seen(
    broker: MqttClient,
    bridge: MqttTelemetryBridge,
    grow_with_sensors: dict[str, str],
    session: AsyncSession,
) -> None:
    await broker.publish(
        broker.topics.node_status(GROW_KEY, NODE_ID),
        json.dumps({"uptime_s": 84213, "rssi": -61}),
        qos=0,
    )
    for _ in range(40):
        await asyncio.sleep(0.05)
        if bridge.statistics.heartbeats:
            break

    node = await session.get(Node, NODE_ID)
    assert node is not None
    await session.refresh(node)
    assert node.status is NodeStatus.ONLINE
    assert node.last_seen_at is not None
    assert node.extra["rssi"] == -61


async def test_last_will_marks_the_node_offline(
    broker: MqttClient,
    bridge: MqttTelemetryBridge,
    grow_with_sensors: dict[str, str],
    session: AsyncSession,
) -> None:
    """Bricht die Verbindung weg, setzt der Broker `available` selbst auf offline."""
    await broker.publish(
        broker.topics.node_available(GROW_KEY, NODE_ID), "offline", qos=1, retain=False
    )
    for _ in range(40):
        await asyncio.sleep(0.05)
        node = await session.get(Node, NODE_ID)
        if node is not None:
            await session.refresh(node)
            if node.status is NodeStatus.OFFLINE:
                break

    node = await session.get(Node, NODE_ID)
    assert node is not None
    await session.refresh(node)
    assert node.status is NodeStatus.OFFLINE


async def test_watchdog_marks_silent_nodes_offline(
    bridge: MqttTelemetryBridge, committed_session: AsyncSession, events: EventBus
) -> None:
    """Spec §37: bleibt der Heartbeat aus, fährt der Node sein Fallback-Profil.

    Der Hub kann das nicht erzwingen, nur feststellen und melden.
    """
    seen: list[Event] = []
    events.subscribe(SensorWentStale, seen.append)

    node = Node(
        id="node-still",
        name="Stumm",
        status=NodeStatus.ONLINE,
        heartbeat_timeout_s=60,
        last_seen_at=datetime.now(UTC) - timedelta(minutes=5),
    )
    committed_session.add(node)
    await committed_session.commit()

    stale = await bridge.check_stale_nodes()

    assert "node-still" in stale
    assert len(seen) == 1


async def test_watchdog_leaves_fresh_nodes_alone(
    bridge: MqttTelemetryBridge, committed_session: AsyncSession
) -> None:
    node = Node(
        id="node-frisch",
        name="Frisch",
        status=NodeStatus.ONLINE,
        heartbeat_timeout_s=60,
        last_seen_at=datetime.now(UTC),
    )
    committed_session.add(node)
    await committed_session.commit()

    assert await bridge.check_stale_nodes() == []


# ── Treiber am echten Broker ────────────────────────────────────────────────────


class _FakeNode:
    """Ein Node, der Befehle beantwortet — so wie es ein ESP32 tun muss."""

    def __init__(self, client: MqttClient, grow: str, device_id: str) -> None:
        self._client = client
        self._grow = grow
        self._device_id = device_id
        self.commands: list[dict[str, object]] = []

    async def listen(self) -> None:
        await self._client.subscribe(
            self._client.topics.device_set(self._grow, self._device_id), self._on_command, qos=1
        )

    async def _on_command(self, message: object) -> None:
        data = message.json()  # type: ignore[attr-defined]
        if not isinstance(data, dict):
            return
        self.commands.append(data)
        await self._client.publish(
            self._client.topics.device_state(self._grow, self._device_id),
            {
                "power": data.get("power", False),
                "output": data.get("output", 0.0),
                "power_w": float(data.get("output", 0.0)) * 0.85,
            },
            qos=1,
            retain=True,
        )


async def test_driver_switches_a_device_over_the_broker(broker: MqttClient, clock: Clock) -> None:
    node = _FakeNode(broker, GROW_KEY, "exhaust-it")
    await node.listen()

    driver = MqttDriver(
        device_id="exhaust-it",
        config={"grow": GROW_KEY, "command_timeout_s": 5.0},
        clock=SystemClock(),
        client=broker,
    )
    await driver.connect()

    reached = await driver.set_state(DeviceState(power=True, output=55.0))

    assert reached.output == pytest.approx(55.0)
    assert reached.power_w == pytest.approx(46.75)
    assert node.commands[0]["output"] == 55.0

    # Retained aufräumen, damit spätere Läufe nicht den alten Zustand sehen.
    await broker.publish(driver.state_topic, "", qos=1, retain=True)


async def test_driver_times_out_when_the_node_stays_silent(broker: MqttClient) -> None:
    from core.errors import DeviceUnavailableError

    driver = MqttDriver(
        device_id="exhaust-stumm",
        config={"grow": GROW_KEY, "command_timeout_s": 0.3},
        clock=SystemClock(),
        client=broker,
    )
    await driver.connect()
    with pytest.raises(DeviceUnavailableError, match="Bestätigung"):
        await driver.set_state(DeviceState(power=True, output=40.0))


# ── Client ──────────────────────────────────────────────────────────────────────


async def test_client_reports_its_statistics(
    broker: MqttClient, bridge: MqttTelemetryBridge, grow_with_sensors: dict[str, str]
) -> None:
    await broker.publish(broker.topics.telemetry(GROW_KEY, NODE_ID, "temperature"), "25.0", qos=0)
    await asyncio.sleep(0.2)
    statistics = broker.statistics
    assert statistics["published"] >= 1
    assert statistics["subscriptions"] >= 1
