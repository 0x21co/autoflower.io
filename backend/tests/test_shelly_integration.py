"""Zusammenspiel mit einem echten Broker (Spec §6, §45; WP-263).

Braucht den Mosquitto aus dem Compose-Stack, wie `test_mqtt_integration.py`. Ohne
erreichbaren Broker überspringt sich der Test selbst.

Ein eigener, klar als Test erkennbarer `topic_prefix` (`motherplant-test-shelly-...`)
statt einer echten Shelly-Kennung — dieselbe Vorsicht wie bei `test_mqtt_integration.py`s
`grow-test`-Präfix: dieser Testlauf geht gegen den echten, gemeinsam genutzten Broker,
nicht gegen einen Wegwerf-Container.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import pytest

from core.clock import SystemClock
from core.config import Mode, Settings
from devices.mqtt import MqttClient, MqttMessage
from devices.schemas import DeviceState, HealthStatus
from drivers.shelly import ShellyDriver

PREFIX = "motherplant-test-shelly-1"


def _settings(base_url: str) -> Settings:
    return Settings(
        _env_file=None,
        mode=Mode.SIMULATION,
        log_format="text",
        log_level="WARNING",
        mqtt_enabled=True,
        mqtt_client_id="motherplant-test-shelly",
        database_url=base_url,
    )


@pytest.fixture
async def broker(migrated_database: str) -> AsyncIterator[MqttClient]:
    client = MqttClient(_settings(migrated_database), SystemClock())
    await client.start()
    if not await client.wait_connected(timeout_s=5.0):
        await client.stop()
        pytest.skip(f"kein MQTT-Broker erreichbar: {client.last_error}")
    try:
        yield client
    finally:
        await client.stop()


async def _simulate_device_status(
    broker: MqttClient, output: bool, apower: float | None = None, delay: float = 0.05
) -> None:
    """Steht hier für das echte Shelly-Gerät: veröffentlicht die Statusmeldung, die
    ein Plus/Gen3 nach einem `Switch.Set`-RPC-Aufruf selbst schicken würde."""
    await asyncio.sleep(delay)
    payload: dict[str, object] = {"id": 0, "output": output}
    if apower is not None:
        payload["apower"] = apower
    await broker.publish(f"{PREFIX}/status/switch:0", json.dumps(payload), qos=1)


async def _reply_to_get_status(
    broker: MqttClient, prefix: str, output: bool, apower: float | None = None
) -> None:
    """Steht fuer das echte Geraet: beantwortet die naechste `Switch.GetStatus`-Anfrage
    des Treibers (`health_check`, WP-293) auf ihrem eigenen Antwort-Thema."""

    async def _handler(message: MqttMessage) -> None:
        data = message.json()
        if not isinstance(data, dict) or data.get("method") != "Switch.GetStatus":
            return
        result: dict[str, object] = {"output": output}
        if apower is not None:
            result["apower"] = apower
        await broker.publish(
            f"{data['src']}/rpc", json.dumps({"id": data["id"], "result": result}), qos=1
        )

    await broker.subscribe(f"{prefix}/rpc", _handler)


async def test_switch_roundtrip_over_a_real_broker(broker: MqttClient) -> None:
    driver = ShellyDriver(
        device_id="it-shelly",
        config={"topic_prefix": PREFIX},
        clock=SystemClock(),
        client=broker,
    )
    await driver.connect()

    simulate = asyncio.create_task(_simulate_device_status(broker, output=True, apower=4.2))
    reached = await driver.set_state(DeviceState(power=True, output=100.0))
    await simulate

    assert reached.power is True
    assert reached.power_w == pytest.approx(4.2)

    await _reply_to_get_status(broker, PREFIX, output=True, apower=4.2)
    health = await driver.health_check()
    assert health.status is HealthStatus.OK


async def test_health_check_detects_a_silent_device_without_last_will(broker: MqttClient) -> None:
    """WP-293: das Geraet verstummt (etwa Stromausfall), ohne dass sein Last-Will
    `online:false` beim Broker ankommt (dessen Keepalive-Fenster ist noch nicht
    abgelaufen) — die reine Last-Will-Pruefung hielt das Geraet bisher unbegrenzt fuer
    erreichbar, mit seinem letzten, dann falschen Zustand."""
    driver = ShellyDriver(
        device_id="it-shelly-silent",
        config={"topic_prefix": f"{PREFIX}-silent", "command_timeout_s": 0.2},
        clock=SystemClock(),
        client=broker,
    )
    await driver.connect()

    health = await driver.health_check()

    assert health.status is HealthStatus.UNREACHABLE


async def test_last_will_topic_marks_the_device_unreachable(broker: MqttClient) -> None:
    driver = ShellyDriver(
        device_id="it-shelly-offline",
        config={"topic_prefix": f"{PREFIX}-offline"},
        clock=SystemClock(),
        client=broker,
    )
    await driver.connect()

    await broker.publish(f"{PREFIX}-offline/online", "false", qos=1, retain=True)
    for _ in range(50):
        await asyncio.sleep(0.05)
        health = await driver.health_check()
        if health.status is HealthStatus.UNREACHABLE:
            break
    else:
        pytest.fail("Gerät wurde nach dem Last-Will-Topic nicht als unerreichbar erkannt")

    # Aufräumen: das Retained-Topic würde sonst den nächsten Testlauf beeinflussen.
    await broker.publish(f"{PREFIX}-offline/online", "", qos=1, retain=True)
