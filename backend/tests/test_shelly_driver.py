"""Shelly-Treiber (Spec §9, §45; WP-263).

Gegen einen nachgebauten Client, wie `test_mqtt_driver.py` — der Zusammenspieltest mit
echtem Broker steht in `test_shelly_integration.py`.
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
from drivers.shelly import ShellyDriver


class FakeClient:
    """Nachgebauter `MqttClient` — identisch zu `test_mqtt_driver.py`s Fassung.
    `topics` bleibt ungenutzt (der Shelly-Treiber baut seine eigenen Topics selbst),
    steht aber für `MqttConnection` als Protokoll bereit."""

    def __init__(self, connected: bool = True) -> None:
        self.topics = MqttTopics("grow")
        self.connected = connected
        self.last_error: str | None = None if connected else "kein Broker"
        self.published: list[tuple[str, Any, int, bool]] = []
        self._handlers: list[tuple[str, Any]] = []
        self._published_event = asyncio.Event()

    async def subscribe(self, filter_: str, handler: Any, qos: int = 0) -> None:
        self._handlers.append((filter_, handler))

    async def publish(self, topic: str, payload: Any, qos: int = 1, retain: bool = False) -> None:
        if not self.connected:
            raise DriverError("MQTT nicht verbunden", topic=topic)
        body = json.dumps(payload) if isinstance(payload, dict) else payload
        self.published.append((topic, body, qos, retain))
        self._published_event.set()

    async def wait_for_publish(self) -> tuple[str, Any, int, bool]:
        """Wartet, bis der Treiber etwas veröffentlicht hat — steht fürs Gerät, das auf
        eine Anfrage antworten will, sobald sie tatsächlich abgesetzt wurde."""
        await self._published_event.wait()
        self._published_event.clear()
        return self.published[-1]

    async def deliver(self, topic: str, payload: str, retained: bool = False) -> None:
        message = MqttMessage(topic=topic, payload=payload.encode(), retained=retained)
        for filter_, handler in self._handlers:
            if filter_ == topic:
                await handler(message)


def _driver(client: FakeClient, clock: FrozenClock, **config: Any) -> ShellyDriver:
    return ShellyDriver(
        device_id="steckdose-1",
        config={"topic_prefix": "shellyplusplug-s-abc123", **config},
        clock=clock,
        client=client,
    )


async def _confirm_status(
    client: FakeClient, topic: str, payload: dict[str, Any], delay: float = 0.0
) -> None:
    await asyncio.sleep(delay)
    await client.deliver(topic, json.dumps(payload))


# ── Konfiguration ─────────────────────────────────────────────────────────────────


def test_driver_needs_a_client(clock: FrozenClock) -> None:
    with pytest.raises(ConfigurationError, match="MqttClient"):
        ShellyDriver(device_id="x", config={"topic_prefix": "p"}, clock=clock)


def test_driver_needs_the_topic_prefix(clock: FrozenClock) -> None:
    with pytest.raises(ConfigurationError, match="topic_prefix"):
        ShellyDriver(device_id="x", config={}, clock=clock, client=FakeClient())


def test_topics_are_derived_from_the_configuration(clock: FrozenClock) -> None:
    driver = _driver(FakeClient(), clock)
    assert driver.rpc_topic == "shellyplusplug-s-abc123/rpc"
    assert driver.status_topic == "shellyplusplug-s-abc123/status/switch:0"
    assert driver.online_topic == "shellyplusplug-s-abc123/online"


def test_switch_id_is_configurable(clock: FrozenClock) -> None:
    driver = _driver(FakeClient(), clock, switch_id=1)
    assert driver.status_topic == "shellyplusplug-s-abc123/status/switch:1"


async def test_capabilities_have_no_dimming(clock: FrozenClock) -> None:
    """Eine Shelly-Steckdose kennt kein Dimmen, anders als ein ESP32-PWM-Kanal."""
    capabilities = _driver(FakeClient(), clock).capabilities()
    assert capabilities.dimming is False
    assert capabilities.min_output == 0.0
    assert capabilities.max_output == 100.0


# ── Zustand lesen ─────────────────────────────────────────────────────────────────


async def test_status_message_is_adopted_without_switching(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()

    await client.deliver(driver.status_topic, json.dumps({"output": True, "apower": 6.4}))

    state = await driver.get_state()
    assert state.power is True
    assert state.output == 100.0
    assert state.power_w == pytest.approx(6.4)
    assert client.published == []


async def test_status_without_apower_leaves_power_w_unset(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.status_topic, json.dumps({"output": False}))
    state = await driver.get_state()
    assert state.power is False
    assert state.power_w is None


async def test_unreadable_status_is_ignored_not_adopted(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.status_topic, json.dumps({"output": True}))
    await client.deliver(driver.status_topic, "{kaputt")
    assert (await driver.get_state()).power is True


# ── Schalten ──────────────────────────────────────────────────────────────────────


async def test_set_state_sends_switch_set_rpc(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()

    confirm = asyncio.create_task(
        _confirm_status(client, driver.status_topic, {"output": True, "apower": 5.0}, 0.01)
    )
    reached = await driver.set_state(DeviceState(power=True, output=100.0))
    await confirm

    assert reached.power is True
    assert reached.power_w == pytest.approx(5.0)
    topic, payload, qos, retain = client.published[0]
    assert topic == driver.rpc_topic
    body = json.loads(payload)
    assert body["method"] == "Switch.Set"
    assert body["params"] == {"id": 0, "on": True}
    assert body["src"] == f"motherplant/shelly/{driver.device_id}"
    assert qos == 1
    assert retain is False, "Retained wiederholte den Befehl bei jedem Neustart des Brokers"


async def test_switching_to_the_already_confirmed_state_needs_no_new_status(
    clock: FrozenClock,
) -> None:
    """Am echten Gerät beobachtet (2026-09-12): ein Shelly Plug S/Gen3 veröffentlicht
    keine neue `status/switch:{n}`-Meldung, wenn `Switch.Set` nichts ändert — ein
    Schaltbefehl auf den bereits geltenden Zustand lief deshalb immer in den
    5-Sekunden-Timeout, obwohl am Gerät nichts zu tun war."""
    client = FakeClient()
    driver = _driver(client, clock, command_timeout_s=0.05)
    await driver.connect()
    await client.deliver(driver.status_topic, json.dumps({"output": False}))

    reached = await driver.set_state(DeviceState(power=False, output=0.0))

    assert reached.power is False
    assert client.published == [], "kein RPC noetig, wenn sich am Geraet nichts aendert"


async def test_switching_to_a_new_state_still_waits_for_confirmation(
    clock: FrozenClock,
) -> None:
    """Der Kurzschluss gilt nur fuer den bereits bestaetigten Zustand — eine
    tatsaechliche Aenderung braucht weiterhin die echte Statusmeldung."""
    client = FakeClient()
    driver = _driver(client, clock, command_timeout_s=0.05)
    await driver.connect()
    await client.deliver(driver.status_topic, json.dumps({"output": False}))

    with pytest.raises(DeviceUnavailableError, match="Statusbestätigung"):
        await driver.set_state(DeviceState(power=True, output=100.0))
    assert client.published, "der Befehl wurde abgesetzt"


async def test_a_power_only_status_with_the_old_state_does_not_confirm_the_command(
    clock: FrozenClock,
) -> None:
    """Am echten Geraet beobachtet (2026-09-20, `shelly0` an einem Shelly Pro Strip G4):
    das Geraet meldet `status/switch:{n}` auch bei reinen Leistungsaenderungen. Traf eine
    solche Meldung **zwischen** Befehl und tatsaechlichem Schalten ein, galt der Befehl
    als bestaetigt — mit dem alten Zustand. Das Protokoll hielt „angewendet, Ausgang 0"
    fest, obwohl „an" befohlen war, und die Zeitleiste liess den Wechsel weg (0 → 0).
    Bestaetigt ist erst eine Meldung, die den befohlenen Zustand traegt."""
    client = FakeClient()
    driver = _driver(client, clock, command_timeout_s=1.0)
    await driver.connect()
    await client.deliver(driver.status_topic, json.dumps({"output": False, "apower": 0.0}))

    async def geraet() -> None:
        await client.wait_for_publish()
        # zuerst nur eine Leistungsmeldung im alten Zustand, dann das echte Schalten
        await client.deliver(driver.status_topic, json.dumps({"output": False, "apower": 0.1}))
        await asyncio.sleep(0.05)
        await client.deliver(driver.status_topic, json.dumps({"output": True, "apower": 17.7}))

    aufgabe = asyncio.create_task(geraet())
    reached = await driver.set_state(DeviceState(power=True, output=100.0))
    await aufgabe

    assert reached.power is True
    assert reached.output == 100.0


async def test_missing_status_confirmation_is_an_error_not_a_success(clock: FrozenClock) -> None:
    """Eine angenommene RPC-Anfrage allein sagt nichts über den erreichten Zustand
    (Modulkopf) — ohne Statusmeldung bleibt der Zustand unbekannt (Spec §2)."""
    client = FakeClient()
    driver = _driver(client, clock, command_timeout_s=0.05)
    await driver.connect()

    with pytest.raises(DeviceUnavailableError, match="Statusbestätigung"):
        await driver.set_state(DeviceState(power=True, output=100.0))
    assert client.published, "der Befehl wurde abgesetzt"


async def test_publishing_without_a_connection_fails_loudly(clock: FrozenClock) -> None:
    driver = _driver(FakeClient(connected=False), clock)
    with pytest.raises(DriverError, match="nicht verbunden"):
        await driver.set_state(DeviceState(power=True, output=100.0))


async def test_rpc_error_reply_is_logged_but_still_waits_for_status(clock: FrozenClock) -> None:
    """Ein Fehler auf dem RPC-Antwortthema ersetzt die Statusmeldung nicht — der
    Treiber wartet weiter, bis entweder der Status kommt oder der Timeout greift."""
    client = FakeClient()
    driver = _driver(client, clock, command_timeout_s=0.05)
    await driver.connect()

    reply_topic = f"motherplant/shelly/{driver.device_id}/rpc"
    error_task = asyncio.create_task(
        _confirm_status(client, reply_topic, {"error": {"code": -103, "message": "kaputt"}}, 0.0)
    )
    with pytest.raises(DeviceUnavailableError):
        await driver.set_state(DeviceState(power=True, output=100.0))
    await error_task


# ── Verfügbarkeit ─────────────────────────────────────────────────────────────────


async def test_offline_device_refuses_reads_and_writes(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.online_topic, "false", retained=True)

    with pytest.raises(DeviceUnavailableError):
        await driver.get_state()
    with pytest.raises(DeviceUnavailableError):
        await driver.set_state(DeviceState(power=True, output=100.0))


async def test_device_recovers_when_it_reports_online(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.online_topic, "false")
    await client.deliver(driver.online_topic, "true")
    assert (await driver.get_state()).output == 0.0


# ── Health ────────────────────────────────────────────────────────────────────────


async def test_health_reports_a_missing_broker(clock: FrozenClock) -> None:
    health = await _driver(FakeClient(connected=False), clock).health_check()
    assert health.status is HealthStatus.UNREACHABLE
    assert health.detail is not None
    assert "MQTT" in health.detail


async def test_health_reports_an_offline_device(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.online_topic, "false")
    health = await driver.health_check()
    assert health.status is HealthStatus.UNREACHABLE
    assert health.is_usable is False


async def _reply_to_get_status(
    client: FakeClient, device_id: str, output: bool, apower: float | None = None
) -> None:
    """Wartet auf die naechste `Switch.GetStatus`-Anfrage des Treibers und beantwortet
    sie — steht hier fuer das echte Geraet, das auf `_query_status` antwortet."""
    _topic, payload, *_ = await client.wait_for_publish()
    request = json.loads(payload)
    result: dict[str, Any] = {"output": output}
    if apower is not None:
        result["apower"] = apower
    await client.deliver(
        f"motherplant/shelly/{device_id}/rpc",
        json.dumps({"id": request["id"], "result": result}),
    )


async def test_health_is_ok_when_broker_and_device_are_there(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()

    reply_task = asyncio.create_task(_reply_to_get_status(client, driver.device_id, True, 6.0))
    health = await driver.health_check()
    await reply_task

    assert health.status is HealthStatus.OK
    assert health.is_usable is True


async def test_health_check_actively_re_syncs_a_stale_cached_state(clock: FrozenClock) -> None:
    """WP-293: das Gerät wurde ausserhalb des Hubs ausgeschaltet und hat dabei keine
    Statusmeldung ausgeloest (am echten Geraet beobachtet) — `health_check` muss den
    wirklichen Zustand aktiv nachfragen, statt den zwischenzeitlich falschen
    Cache-Wert unveraendert zu lassen."""
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await client.deliver(driver.status_topic, json.dumps({"output": True, "apower": 5.0}))
    assert (await driver.get_state()).power is True

    reply_task = asyncio.create_task(_reply_to_get_status(client, driver.device_id, False))
    health = await driver.health_check()
    await reply_task

    assert health.status is HealthStatus.OK
    state = await driver.get_state()
    assert state.power is False
    assert state.power_w is None


async def test_health_check_reports_unreachable_without_any_reply(clock: FrozenClock) -> None:
    """Kein Last-Will, aber auch keine Antwort auf die aktive Nachfrage: derselbe Fall,
    den ein verlorenes Last-Will eigentlich melden sollte (WP-293) — vorher blieb ein
    Geraet ohne Last-Will unbegrenzt "erreichbar" mit seinem letzten Zustand."""
    client = FakeClient()
    driver = _driver(client, clock, command_timeout_s=0.05)
    await driver.connect()

    health = await driver.health_check()

    assert health.status is HealthStatus.UNREACHABLE
    assert health.is_usable is False


async def test_subscriptions_are_made_once(clock: FrozenClock) -> None:
    client = FakeClient()
    driver = _driver(client, clock)
    await driver.connect()
    await driver.connect()
    assert len(client._handlers) == 3  # noqa: SLF001 — Zustand des Nachbaus
