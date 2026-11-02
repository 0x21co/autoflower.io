"""Home-Assistant-Integration (Spec §63, WP-035)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from automation.gateway import ActuationGateway
from automation.models import AuditEntry
from core.clock import FrozenClock
from core.database import Database
from core.events import EventBus
from devices.events import DeviceHealthChanged, DeviceStateChanged
from devices.manager import DeviceManager
from devices.models import ControlMode, Device
from devices.registry import DriverRegistry
from devices.schemas import DeviceState, HealthStatus
from grow.models import Grow, GrowStatus
from integrations.home_assistant import (
    HomeAssistantBridge,
    _device_discovery,
    _parse_command,
    _sensor_discovery,
)
from sensors.events import MeasurementRecorded
from sensors.models import Sensor, SensorType
from tests.conftest import ensure_sensor_types


class FakeMqtt:
    """Zeichnet auf, ohne einen Broker zu brauchen."""

    def __init__(self) -> None:
        self.published: list[tuple[str, Any, int, bool]] = []
        self.subscriptions: list[str] = []

    async def publish(self, topic: str, payload: Any, qos: int = 0, retain: bool = False) -> None:
        self.published.append((topic, payload, qos, retain))

    async def subscribe(self, filter_: str, handler: Any, qos: int = 1) -> None:
        self.subscriptions.append(filter_)

    def payload_for(self, topic_suffix: str) -> Any:
        matches = [
            payload for topic, payload, _, _ in self.published if topic.endswith(topic_suffix)
        ]
        topics = [topic for topic, *_ in self.published]
        assert matches, f"kein Publish endend auf {topic_suffix!r} unter {topics}"
        return matches[-1]


# ── Reine Funktionen: Discovery-Nutzlast, Befehlsformat ──────────────────────────


def test_a_switch_device_gets_switch_discovery() -> None:
    device = Device(
        id="light-main",
        name="Licht",
        type="light",
        driver_type="simulation",
        control_mode=ControlMode.ON_OFF,
        min_output=0.0,
        max_output=100.0,
    )
    component, payload = _device_discovery(device, None)
    assert component == "switch"
    assert payload["payload_on"] == "ON"
    assert payload["command_topic"] == "motherplant/ha/device/light-main/set"


def test_a_dimmable_device_gets_number_discovery() -> None:
    device = Device(
        id="exhaust-main",
        name="Abluft",
        type="exhaust",
        driver_type="simulation",
        control_mode=ControlMode.PERCENT,
        min_output=20.0,
        max_output=100.0,
    )
    component, payload = _device_discovery(device, None)
    assert component == "number"
    assert payload["min"] == 20.0
    assert payload["max"] == 100.0


def test_a_known_sensor_type_gets_its_device_class() -> None:
    sensor = Sensor(id="s1", name="Canopy", sensor_type_id="temperature", stale_after_s=90)
    sensor_type = SensorType(id="temperature", name="Temperatur", unit="celsius")
    payload = _sensor_discovery(sensor, sensor_type, None)
    assert payload["device_class"] == "temperature"
    assert payload["unit_of_measurement"] == "°C"
    assert payload["expire_after"] == 90


def test_an_unknown_sensor_type_gets_no_invented_device_class() -> None:
    """Ein Plugin-Sensor-Typ ohne Eintrag bekommt trotzdem eine Entität — nur ohne
    geratene device_class."""
    sensor = Sensor(id="s2", name="Custom", sensor_type_id="soil_ec", stale_after_s=90)
    sensor_type = SensorType(id="soil_ec", name="EC", unit="mS/cm")
    payload = _sensor_discovery(sensor, sensor_type, None)
    assert "device_class" not in payload
    assert payload["unit_of_measurement"] == "mS/cm"


def test_parse_command_on_off_and_number() -> None:
    device = Device(id="d", name="D", type="x", driver_type="simulation", max_output=100.0)
    assert _parse_command("ON", device) == 100.0
    assert _parse_command("OFF", device) == 0.0
    assert _parse_command("55", device) == 55.0
    assert _parse_command("Quatsch", device) == 0.0  # kein Rateversuch, sicherer Fallback


# ── HomeAssistantBridge: Discovery, Zustand, Befehl ───────────────────────────────


@pytest.fixture
def registry() -> DriverRegistry:
    instance = DriverRegistry()
    instance.discover()
    return instance


@pytest.fixture
async def manager(
    clean_database: Database, clock: FrozenClock, events: EventBus, registry: DriverRegistry
) -> AsyncIterator[DeviceManager]:
    instance = DeviceManager(
        session_factory=clean_database.session_factory,
        clock=clock,
        events=events,
        build_driver=lambda driver_type, device_id, config: registry.create(
            driver_type, device_id=device_id, config=config, clock=clock
        ),
    )
    try:
        yield instance
    finally:
        await instance.stop()


@pytest.fixture
def gateway(
    clean_database: Database, clock: FrozenClock, events: EventBus, manager: DeviceManager
) -> ActuationGateway:
    return ActuationGateway(
        session_factory=clean_database.session_factory, clock=clock, events=events, devices=manager
    )


async def _setup_grow_device_sensor(session: AsyncSession) -> tuple[str, str, str]:
    """Ein Grow mit einem dimmbaren Gerät und einem Sensor. Autonomie-Level 1, sonst
    blockt die Safety Policy jeden `user`-Wunsch nicht — Level 0 ist "keine Steuerung"
    (§3), aber `user` darf immer; der Level steht trotzdem realistisch."""
    await ensure_sensor_types(session)
    grow = Grow(
        number=900,
        name="HA-Test",
        status=GrowStatus.ACTIVE,
        started_at=datetime(2026, 8, 1).date(),
        autonomy_level=1,
    )
    session.add(grow)
    await session.flush()

    device = Device(
        id="exhaust-ha",
        grow_id=grow.id,
        name="Abluft",
        type="exhaust",
        driver_type="simulation",
        control_mode=ControlMode.PERCENT,
        driver_config={"initial_output": 0.0},
        min_output=0.0,
        max_output=100.0,
    )
    sensor = Sensor(grow_id=grow.id, sensor_type_id="temperature", name="Canopy")
    session.add_all([device, sensor])
    await session.commit()
    return grow.id, device.id, sensor.id


def _bridge(
    mqtt: FakeMqtt, clean_database: Database, events: EventBus, gateway: ActuationGateway
) -> HomeAssistantBridge:
    return HomeAssistantBridge(
        mqtt,  # type: ignore[arg-type]
        session_factory=clean_database.session_factory,
        events=events,
        gateway=gateway,
        enabled=True,
        discovery_prefix="homeassistant",
    )


async def test_disabled_bridge_publishes_nothing(
    clean_database: Database, events: EventBus, gateway: ActuationGateway
) -> None:
    async with clean_database.session_factory() as session:
        await _setup_grow_device_sensor(session)
    mqtt = FakeMqtt()
    bridge = HomeAssistantBridge(
        mqtt,  # type: ignore[arg-type]
        session_factory=clean_database.session_factory,
        events=events,
        gateway=gateway,
        enabled=False,
        discovery_prefix="homeassistant",
    )
    await bridge.start()
    assert mqtt.published == []
    assert mqtt.subscriptions == []


async def test_enabled_bridge_publishes_discovery_for_existing_entities(
    clean_database: Database, events: EventBus, gateway: ActuationGateway
) -> None:
    async with clean_database.session_factory() as session:
        grow_id, device_id, sensor_id = await _setup_grow_device_sensor(session)
    mqtt = FakeMqtt()
    bridge = _bridge(mqtt, clean_database, events, gateway)
    await bridge.start()

    device_topics = [t for t, *_ in mqtt.published if "number/motherplant_" in t]
    sensor_topics = [t for t, *_ in mqtt.published if "sensor/motherplant_" in t]
    assert device_topics == [f"homeassistant/number/motherplant_{device_id}/config"]
    assert sensor_topics == [f"homeassistant/sensor/motherplant_{sensor_id}/config"]
    assert "motherplant/ha/device/+/set" in mqtt.subscriptions

    device_payload = mqtt.payload_for(f"{device_id}/config")
    assert device_payload["device"]["identifiers"] == [f"motherplant-{grow_id}"]
    assert device_payload["device"]["name"] == "HA-Test"


async def test_measurement_event_publishes_sensor_state(
    clean_database: Database, events: EventBus, gateway: ActuationGateway
) -> None:
    async with clean_database.session_factory() as session:
        _, _, sensor_id = await _setup_grow_device_sensor(session)
    mqtt = FakeMqtt()
    bridge = _bridge(mqtt, clean_database, events, gateway)
    await bridge.start()

    await events.publish(
        MeasurementRecorded(
            occurred_at=datetime.now(UTC),
            sensor_id=sensor_id,
            sensor_type_id="temperature",
            value=24.567,
            unit="celsius",
        )
    )
    assert mqtt.payload_for(f"sensor/{sensor_id}/state") == "24.567"


async def test_device_state_event_publishes_percent_for_a_dimmable_device(
    clean_database: Database, events: EventBus, gateway: ActuationGateway
) -> None:
    async with clean_database.session_factory() as session:
        _, device_id, _ = await _setup_grow_device_sensor(session)
    mqtt = FakeMqtt()
    bridge = _bridge(mqtt, clean_database, events, gateway)
    await bridge.start()

    await events.publish(
        DeviceStateChanged(
            occurred_at=datetime.now(UTC),
            device_id=device_id,
            after=DeviceState(power=True, output=55.0),
        )
    )
    assert mqtt.payload_for(f"device/{device_id}/state") == "55.0"


async def test_device_health_event_publishes_availability(
    clean_database: Database, events: EventBus, gateway: ActuationGateway
) -> None:
    async with clean_database.session_factory() as session:
        _, device_id, _ = await _setup_grow_device_sensor(session)
    mqtt = FakeMqtt()
    bridge = _bridge(mqtt, clean_database, events, gateway)
    await bridge.start()

    await events.publish(
        DeviceHealthChanged(
            occurred_at=datetime.now(UTC),
            device_id=device_id,
            status=HealthStatus.UNREACHABLE,
        )
    )
    assert mqtt.payload_for(f"device/{device_id}/available") == "offline"


async def test_a_command_from_home_assistant_goes_through_the_actuation_gateway(
    clean_database: Database, events: EventBus, gateway: ActuationGateway
) -> None:
    """Der eigentliche Nachweis für WP-035: kein zweiter Pfad zur Hardware (ADR-0004) —
    der Wunsch nimmt denselben Weg wie `POST /devices/{id}/actuate`."""
    from devices.mqtt import MqttMessage

    async with clean_database.session_factory() as session:
        _, device_id, _ = await _setup_grow_device_sensor(session)
    mqtt = FakeMqtt()
    bridge = _bridge(mqtt, clean_database, events, gateway)
    await bridge.start()

    message = MqttMessage(topic=f"motherplant/ha/device/{device_id}/set", payload=b"55")
    await bridge._on_command(message)  # noqa: SLF001 — Testinfrastruktur, kein oeffentlicher Aufruf

    async with clean_database.session_factory() as session:
        refreshed = await session.get(Device, device_id)
        assert refreshed is not None
        assert refreshed.state is not None
        assert refreshed.state.output == 55.0

    async with clean_database.session_factory() as session:
        entries = (
            await session.scalars(select(AuditEntry).where(AuditEntry.subject_id == device_id))
        ).all()
        assert any(entry.actor_id == "home-assistant" for entry in entries)


async def test_a_command_for_an_unknown_device_is_ignored(
    clean_database: Database, events: EventBus, gateway: ActuationGateway
) -> None:
    from devices.mqtt import MqttMessage

    mqtt = FakeMqtt()
    bridge = _bridge(mqtt, clean_database, events, gateway)
    message = MqttMessage(topic="motherplant/ha/device/nirgendwo/set", payload=b"ON")
    await bridge._on_command(message)  # noqa: SLF001
