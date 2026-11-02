"""MQTT-Treiber (Spec §9, §45; Format: `docs/MQTT.md`).

Schaltet Geräte über MQTT und liest ihren Zustand aus dem Retained-Topic.

Zwei Eigenschaften, die im Betrieb den Unterschied machen:

* **`set_state` wartet auf die Bestätigung.** Ein Befehl ohne Rückmeldung gilt nicht
  als ausgeführt. Ohne diese Wartezeit würde der Hub einen Zustand protokollieren, den
  das Gerät nie erreicht hat — und spätere Entscheidungen mit falschen Zahlen
  begründen (Spec §2).
* **Der Zustand kommt vom Gerät, nicht aus dem Gedächtnis.** Nach einem Neustart des
  Hubs liefert das Retained-Topic den echten Zustand, ohne dass geschaltet werden muss.
"""

from __future__ import annotations

import asyncio
from typing import Any

from core.clock import Clock
from core.errors import ConfigurationError, DeviceUnavailableError
from core.logging import get_logger
from devices.driver import BaseDriver
from devices.mqtt import (
    OFFLINE,
    ONLINE,
    QOS_COMMAND,
    MqttConnection,
    MqttMessage,
)
from devices.registry import DriverPlugin
from devices.schemas import (
    ControlMode,
    DeviceCapabilities,
    DeviceHealth,
    DeviceState,
    HealthStatus,
)

log = get_logger(__name__)

DRIVER_TYPE = "mqtt"
DEFAULT_TIMEOUT_S = 5.0


class MqttDriver(BaseDriver):
    """Gerät hinter einem MQTT-Node.

    Konfiguration (`driver_config`):

    | Feld | Pflicht | Bedeutung |
    |------|---------|-----------|
    | `grow` | ja | Topic-Segment des Grows, z. B. `001` |
    | `node` | nein | Node-Kennung, nur zur Anzeige |
    | `channel` | nein | Kanal am Node, wird im Befehl mitgesendet |
    | `dimming` | nein | ob stufenlos regelbar (Standard: ja) |
    | `min_output` / `max_output` | nein | technische Grenzen in Prozent |
    | `rated_power_w` | nein | Nennleistung |
    | `power_measurement` | nein | ob das Gerät Leistung meldet |
    | `command_timeout_s` | nein | Wartezeit auf die Bestätigung (Standard 5 s) |

    Der Client wird von außen übergeben — ein Client für den ganzen Hub. Der Treiber
    kennt nur `MqttConnection`, nicht die konkrete Klasse, und ist damit ohne Broker
    testbar.
    """

    driver_type = DRIVER_TYPE

    def __init__(
        self,
        device_id: str,
        config: dict[str, Any],
        clock: Clock,
        client: MqttConnection | None = None,
        **extra: object,
    ) -> None:
        super().__init__(device_id, config, clock, **extra)
        if client is None:
            raise ConfigurationError("MqttDriver braucht einen MqttClient", device_id=device_id)
        if "grow" not in config:
            raise ConfigurationError(
                "MqttDriver braucht 'grow' in der driver_config", device_id=device_id
            )
        self._client = client
        self._grow = str(config["grow"])
        self._state = DeviceState()
        self._available = True
        self._confirmed = asyncio.Event()
        self._subscribed = False

    # ── Topics ─────────────────────────────────────────────────────────────────

    @property
    def state_topic(self) -> str:
        return self._client.topics.device_state(self._grow, self._device_id)

    @property
    def set_topic(self) -> str:
        return self._client.topics.device_set(self._grow, self._device_id)

    @property
    def available_topic(self) -> str:
        return self._client.topics.device_available(self._grow, self._device_id)

    # ── Verbindung ─────────────────────────────────────────────────────────────

    async def _open(self) -> None:
        """Abonniert Zustand und Verfügbarkeit.

        Das Retained-Topic liefert den letzten bekannten Zustand sofort mit — deshalb
        muss der Hub nach einem Neustart nichts schalten, um zu wissen, wo er steht.
        """
        if self._subscribed:
            return
        await self._client.subscribe(self.state_topic, self._on_state, qos=QOS_COMMAND)
        await self._client.subscribe(self.available_topic, self._on_available, qos=QOS_COMMAND)
        self._subscribed = True

    async def _on_state(self, message: MqttMessage) -> None:
        state = self._parse_state(message)
        if state is None:
            log.warning(
                "Unlesbare Zustandsmeldung",
                extra={"device": self._device_id, "payload": message.text()[:120]},
            )
            return
        self._state = state
        self._confirmed.set()

    async def _on_available(self, message: MqttMessage) -> None:
        text = message.text().lower()
        was = self._available
        self._available = text != OFFLINE
        if was != self._available:
            log.info(
                "Geräteverfügbarkeit geändert",
                extra={"device": self._device_id, "available": self._available},
            )

    def _parse_state(self, message: MqttMessage) -> DeviceState | None:
        """Liest eine Zustandsmeldung. Akzeptiert die Kurzformen aus `docs/MQTT.md`."""
        data = message.json()
        if isinstance(data, dict):
            output = float(data.get("output", 0.0))
            power = bool(data.get("power", output > 0.0))
            return DeviceState(
                power=power,
                output=output if power else 0.0,
                power_w=(float(data["power_w"]) if data.get("power_w") is not None else None),
                attributes={
                    key: value
                    for key, value in data.items()
                    if key not in ("power", "output", "power_w")
                },
            )
        number = message.number()
        if number is not None:
            return DeviceState(power=number > 0.0, output=max(0.0, min(100.0, number)))
        text = message.text().upper()
        if text in ("ON", "OFF"):
            return DeviceState(power=text == "ON", output=100.0 if text == "ON" else 0.0)
        return None

    # ── Fähigkeiten und Zustand ────────────────────────────────────────────────

    def capabilities(self) -> DeviceCapabilities:
        dimming = bool(self._config.get("dimming", True))
        rated = self._config.get("rated_power_w")
        modes: tuple[ControlMode, ...] = (
            (ControlMode.ON_OFF, ControlMode.PERCENT) if dimming else (ControlMode.ON_OFF,)
        )
        return DeviceCapabilities(
            power=True,
            dimming=dimming,
            min_output=float(self._config.get("min_output", 0.0)),
            max_output=float(self._config.get("max_output", 100.0)),
            telemetry=True,
            power_measurement=bool(self._config.get("power_measurement", rated is not None)),
            control_modes=modes,
        )

    async def get_state(self) -> DeviceState:
        if not self._available:
            raise DeviceUnavailableError("Gerät meldet sich als offline", device_id=self._device_id)
        return self._state

    async def _apply(self, state: DeviceState) -> DeviceState:
        """Sendet den Befehl und wartet auf die Bestätigung des Nodes."""
        if not self._available:
            raise DeviceUnavailableError("Gerät meldet sich als offline", device_id=self._device_id)

        payload: dict[str, Any] = {"power": state.power, "output": state.output}
        channel = self._config.get("channel")
        if channel is not None:
            payload["channel"] = channel

        self._confirmed.clear()
        await self._client.publish(self.set_topic, payload, qos=QOS_COMMAND, retain=False)

        timeout = float(self._config.get("command_timeout_s", DEFAULT_TIMEOUT_S))
        try:
            await asyncio.wait_for(self._confirmed.wait(), timeout)
        except TimeoutError as error:
            # Nicht als erfolgreich melden: der Aufrufer muss erfahren, dass der
            # Zustand unbekannt ist (Spec §2).
            raise DeviceUnavailableError(
                "Keine Bestätigung des Geräts",
                device_id=self._device_id,
                timeout_s=timeout,
            ) from error
        return self._state

    async def health_check(self) -> DeviceHealth:
        if not self._client.connected:
            return DeviceHealth(
                status=HealthStatus.UNREACHABLE,
                detail=f"MQTT nicht verbunden: {self._client.last_error or 'unbekannt'}",
                checked_at=self._clock.now(),
            )
        if not self._available:
            return DeviceHealth(
                status=HealthStatus.UNREACHABLE,
                detail=f"Gerät meldet {OFFLINE}",
                checked_at=self._clock.now(),
            )
        return DeviceHealth(
            status=HealthStatus.OK,
            detail=f"{ONLINE} über {self.state_topic}",
            checked_at=self._clock.now(),
            last_seen_at=self._clock.now(),
        )


PLUGIN = DriverPlugin(
    driver_type=DRIVER_TYPE,
    factory=MqttDriver,
    version="0.1.0",
    description="Gerät hinter einem MQTT-Node (ESP32, Tasmota, ESPHome)",
    config_schema={
        "grow": {"type": "string", "required": True, "example": "001"},
        "node": {"type": "string", "required": False, "example": "node-01"},
        "channel": {"type": "integer", "required": False},
        "dimming": {"type": "boolean", "default": True},
        "min_output": {"type": "number", "default": 0, "unit": "percent"},
        "max_output": {"type": "number", "default": 100, "unit": "percent"},
        "rated_power_w": {"type": "number", "required": False, "unit": "watt"},
        "power_measurement": {"type": "boolean", "required": False},
        "command_timeout_s": {"type": "number", "default": DEFAULT_TIMEOUT_S},
    },
)
