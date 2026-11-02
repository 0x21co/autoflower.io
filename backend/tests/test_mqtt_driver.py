"""MQTT-Treiber (Spec §9, §45).

Gegen einen nachgebauten Client, damit das Verhalten ohne Broker prüfbar ist. Der
Zusammenspieltest mit echtem Broker steht in `test_mqtt_integration.py`.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from core.clock import FrozenClock
from core.errors import ConfigurationError, DeviceUnavailableError, DriverError
from devices.mqtt import MqttMessage, MqttTopics
from devices.schemas import DeviceState, HealthStatus
from drivers.mqtt import MqttDriver


class FakeClient:
    """Nachgebauter `MqttClient`: merkt sich Veröffentlichungen, liefert Nachrichten."""

    def __init__(self, connected: bool = True) -> None:
        self.topics = MqttTopics("grow")
        self.connected = connected
        self.last_error: str | None = None if connected else "kein Broker"
        self.published: list[tuple[str, Any, int, bool]] = []
        self._handlers: list[tuple[str, Any]] = []

    async def subscribe(self, filter_: str, handler: Any, qos: int = 0) -> None:
        self._handlers.append((filter_, handler))

    async def publish(self, topic: str, payload: Any, qos: int = 1, retain: bool = False) -> None:
        if not self.connected:
            raise DriverError("MQTT nicht verbunden", topic=topic)
        # Wie der echte Client: Dicts werden zu JSON. Sonst prüfen die Tests eine
        # andere Nutzlast als im Betrieb über die Leitung geht.
        body = json.dumps(payload) if isinstance(payload, dict) else payload
        self.published.append((topic, body, qos, retain))

    async def deliver(self, topic: str, payload: str, retained: bool = False) -> None:
        """Stellt eine Nachricht an alle passenden Abonnenten zu."""
        message = MqttMessage(topic=topic, payload=payload.encode(), retained=retained)
        for filter_, handler in self._handlers:
            if filter_ == topic:
                await handler(message)


def _driver(client: FakeClient, clock: FrozenClock, **config: Any) -> MqttDriver:
    return MqttDriver(
        device_id="exhaust-main",
        config={"grow": "001", **config},
        clock=clock,
        client=client,
    )


# ── Konfiguration ───────────────────────────────────────────────────────────────


def test_driver_needs_a_client(clock: FrozenClock) -> None:
    with pytest.raises(ConfigurationError, match="MqttClient"):
        MqttDriver(device_id="x", config={"grow": "001"}, clock=clock)


def test_driver_needs_the_grow_segment(clock: FrozenClock) -> None:
    """Ohne Grow-Segment liesse sich kein Topic bilden — das muss sofort auffallen."""
    with pytest.raises(ConfigurationError, match="grow"):
        MqttDriver(device_id="x", config={}, clock=clock, client=FakeClient())


def test_topics_are_derived_from_the_configuration(clock: FrozenClock) -> None:
    driver = _driver(FakeClient(), clock)
    assert driver.state_topic == "grow/001/device/exhaust-main/state"
    assert driver.set_topic == "grow/001/device/exhaust-main/set"
    assert driver.available_topic == "grow/001/device/exhaust-main/available"


def test_capabilities_come_from_the_configuration(clock: FrozenClock) -> None:
    driver = _driver(FakeClient(), clock, dimming=False, min_output=20, max_output=80)
    capabilities = driver.capabilities()
    assert capabilities.dimming is False
    assert capabilities.min_output == 20.0
    assert capabilities.max_output == 80.0


# ── Zustand lesen ───────────────────────────────────────────────────────────────


async def test_retained_state_is_adopted_without_switching(clock: FrozenClock) -> None:
    """Nach einem Neustart des Hubs kommt der Zustand vom Gerät, nicht aus dem
    Gedächtnis — und es muss nicht geschaltet werden."""
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()

    await client.deliver(
        driver.state_topic,
        json.dumps({"power": True, "output": 47.0, "power_w": 40.1}),
        retained=True,
    )

    state = await driver.get_state()
    assert state.output == 47.0
    assert state.power_w == pytest.approx(40.1)
    assert client.published == []


async def test_bare_number_is_accepted_as_state(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.state_topic, "55")
    assert (await driver.get_state()).output == 55.0


@pytest.mark.parametrize(("payload", "power"), [("ON", True), ("OFF", False)])
async def test_on_off_payloads_are_accepted(clock: FrozenClock, payload: str, power: bool) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.state_topic, payload)
    assert (await driver.get_state()).power is power


async def test_unreadable_state_is_ignored_not_adopted(clock: FrozenClock) -> None:
    """Ein kaputtes Retained-Topic darf nicht als "aus" gelten."""
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.state_topic, json.dumps({"power": True, "output": 60.0}))
    await client.deliver(driver.state_topic, "{kaputt")
    assert (await driver.get_state()).output == 60.0


async def test_extra_fields_are_kept_as_attributes(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(
        driver.state_topic, json.dumps({"power": True, "output": 50.0, "rpm": 1450})
    )
    assert (await driver.get_state()).attributes["rpm"] == 1450


# ── Schalten ────────────────────────────────────────────────────────────────────


async def _confirm_after(client: FakeClient, topic: str, payload: str, delay: float = 0.0) -> None:
    await asyncio.sleep(delay)
    await client.deliver(topic, payload)


async def test_set_state_publishes_and_waits_for_confirmation(clock: FrozenClock) -> None:
    """Ein Befehl ohne Rückmeldung gilt nicht als ausgeführt (Spec §2)."""
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()

    confirm = asyncio.create_task(
        _confirm_after(
            client, driver.state_topic, json.dumps({"power": True, "output": 55.0}), 0.01
        )
    )
    reached = await driver.set_state(DeviceState(power=True, output=55.0))
    await confirm

    assert reached.output == 55.0
    topic, payload, qos, retain = client.published[0]
    assert topic == driver.set_topic
    assert json.loads(payload) == {"power": True, "output": 55.0}
    assert qos == 1
    assert retain is False, "Retained wäre gefährlich: der Node führte den Befehl erneut aus"


async def test_channel_is_sent_along_when_configured(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock, channel=2)
    await driver.connect()
    confirm = asyncio.create_task(
        _confirm_after(
            client, driver.state_topic, json.dumps({"power": True, "output": 40.0}), 0.01
        )
    )
    await driver.set_state(DeviceState(power=True, output=40.0))
    await confirm
    assert json.loads(client.published[0][1])["channel"] == 2


async def test_missing_confirmation_is_an_error_not_a_success(clock: FrozenClock) -> None:
    """Sonst würde der Hub einen Zustand protokollieren, den das Gerät nie erreicht hat."""
    client = FakeClient()
    driver = _driver(client, clock, command_timeout_s=0.05)
    await driver.connect()

    with pytest.raises(DeviceUnavailableError, match="Bestätigung"):
        await driver.set_state(DeviceState(power=True, output=55.0))
    assert client.published, "der Befehl wurde abgesetzt"


async def test_technical_limits_are_applied_before_publishing(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock, min_output=20.0, command_timeout_s=0.05)
    await driver.connect()
    with pytest.raises(DeviceUnavailableError):
        await driver.set_state(DeviceState(power=True, output=5.0))
    assert json.loads(client.published[0][1])["output"] == 20.0


async def test_publishing_without_a_connection_fails_loudly(clock: FrozenClock) -> None:
    """Ein nicht abgesetzter Befehl darf nicht als ausgeführt gelten."""
    driver = _driver(FakeClient(connected=False), clock)
    with pytest.raises(DriverError, match="nicht verbunden"):
        await driver.set_state(DeviceState(power=True, output=50.0))


# ── Verfügbarkeit ───────────────────────────────────────────────────────────────


async def test_offline_device_refuses_reads_and_writes(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.available_topic, "offline", retained=True)

    with pytest.raises(DeviceUnavailableError):
        await driver.get_state()
    with pytest.raises(DeviceUnavailableError):
        await driver.set_state(DeviceState(power=True, output=50.0))


async def test_device_recovers_when_it_reports_online(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.available_topic, "offline")
    await client.deliver(driver.available_topic, "online")
    assert (await driver.get_state()).output == 0.0


# ── Health ──────────────────────────────────────────────────────────────────────


async def test_health_reports_a_missing_broker(clock: FrozenClock) -> None:
    health = await _driver(FakeClient(connected=False), clock).health_check()
    assert health.status is HealthStatus.UNREACHABLE
    assert health.detail is not None
    assert "MQTT" in health.detail


async def test_health_reports_an_offline_device(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.available_topic, "offline")
    health = await driver.health_check()
    assert health.status is HealthStatus.UNREACHABLE
    assert health.is_usable is False


async def test_health_is_ok_when_broker_and_device_are_there(clock: FrozenClock) -> None:
    driver = _driver(FakeClient(), clock)
    await driver.connect()
    health = await driver.health_check()
    assert health.status is HealthStatus.OK
    assert health.is_usable is True


async def test_subscriptions_are_made_once(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await driver.connect()
    assert len(client._handlers) == 2  # noqa: SLF001 — Zustand des Nachbaus
