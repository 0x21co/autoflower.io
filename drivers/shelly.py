"""Shelly-Steckdosen-Treiber (Plus/Gen3) über MQTT (Spec §9, §45; WP-263).

Ein zweites MQTT-Vokabular auf demselben Broker, kein neuer Broker, keine Änderung am
Node-Protokoll — derselbe Fall wie die Home-Assistant-Integration (WP-035,
`integrations/home_assistant.py`). Ein Shelly Plus/Gen3 spricht kein `grow/...`
(`docs/MQTT.md`), sondern sein eigenes, herstellereigenes Schema:

* **Schalten per RPC.** `<topic_prefix>/rpc` nimmt eine JSON-RPC-2.0-Anfrage
  (`Switch.Set`) entgegen; die Antwort kommt auf `<src>/rpc`, wobei `<src>` das vom
  Aufrufer im Feld `src` genannte Präfix ist — hier ein eigener, gerätespezifischer
  Themenzweig (`motherplant/shelly/<device_id>`), damit keine zwei Steckdosen sich die
  Antwort teilen.
* **Zustand per Statusmeldung**, nicht aus der RPC-Antwort selbst: das Gerät
  veröffentlicht bei jeder **tatsächlichen Änderung** `<topic_prefix>/status/switch:{N}`
  mit `output` (an/aus) und, sofern gemessen, `apower` (Watt). Genau wie beim
  generischen `MqttDriver` (`drivers/mqtt.py`) gilt ein Schaltbefehl erst als
  ausgeführt, wenn diese Meldung eintrifft — eine RPC-Erfolgsantwort allein sagt nur,
  dass das Gerät den Befehl angenommen hat, nicht welchen Zustand es danach zeigt.
  **Ein Schaltbefehl auf den bereits geltenden Zustand bleibt ohne diese Meldung** —
  am echten Gerät beobachtet (2026-09-12): ein Shelly Plug S/Gen3 meldet keinen
  Status neu, wenn `Switch.Set` nichts ändert. `_apply` behandelt diesen Fall separat
  (kein Timeout für einen Befehl, der am Gerät gar nichts zu tun hätte).
* **Erreichbarkeit per Last-Will-Topic** `<topic_prefix>/online` (`true`/`false`,
  retained) — dasselbe Prinzip wie `docs/MQTT.md`s `node/.../available`. **Das allein
  reicht nicht** (WP-293): der Broker löst das Last-Will erst nach dessen eigenem
  Keepalive-Timeout aus, wenn die Verbindung zum Gerät nicht sauber getrennt wurde
  (Stromausfall) — das kann je nach Geräte-Konfiguration weit über
  `DEVICE_HEALTH_INTERVAL_S` (30 s, `backend/api/main.py`) hinausgehen oder ganz
  ausbleiben. Bis dahin gilt das Gerät ohne aktive Prüfung als erreichbar, mit seinem
  letzten — dann womöglich falschen — Zustand. `health_check()` fragt deshalb aktiv
  per `Switch.GetStatus`-RPC nach, solange das Last-Will noch nichts Gegenteiliges
  gemeldet hat, und aktualisiert dabei auch `_state`/`_state_known` — dieselbe
  Bestätigung, die auch nach `Switch.Set` verwendet wird, nur selbst angestossen statt
  abgewartet.
* Antworten auf **jede** RPC-Anfrage (`Switch.Set` wie `Switch.GetStatus`) kommen auf
  denselben `_reply_topic` zurück und werden über die `id` aus der Anfrage der
  wartenden Stelle zugeordnet (`_pending_replies`) — mehrere gleichzeitige Anfragen
  an dasselbe Gerät verwechseln sich so nicht.

`apower` fliesst in `DeviceState.power_w`: `devices/manager.py` verwendet einen
gemessenen Wert direkt (`estimated=False`) statt aus `rated_power_w` zu schätzen — für
die Energie-/Kostenkarte (WP-029) sind das dann echte statt geschätzte Zahlen, ohne
zusätzlichen Code (`docs/BENUTZERHANDBUCH.md:990`).
"""

from __future__ import annotations

import asyncio
import itertools
from typing import Any

from core.clock import Clock
from core.errors import ConfigurationError, DeviceUnavailableError
from core.logging import get_logger
from devices.driver import BaseDriver
from devices.mqtt import MqttConnection, MqttMessage
from devices.registry import DriverPlugin
from devices.schemas import (
    ControlMode,
    DeviceCapabilities,
    DeviceHealth,
    DeviceState,
    HealthStatus,
)

log = get_logger(__name__)

DRIVER_TYPE = "shelly"
DEFAULT_TIMEOUT_S = 5.0
REPLY_ROOT = "motherplant/shelly"
"""Eigener Themenzweig für RPC-Antworten, getrennt vom Node-Protokoll (`grow/...`) und
von der Home-Assistant-Brücke (`motherplant/ha`, `integrations/home_assistant.py`)."""

_request_ids = itertools.count(1)


class ShellyDriver(BaseDriver):
    """Shelly Plug S/Plus/Gen3 hinter dem gemeinsamen MQTT-Client.

    Konfiguration (`driver_config`):

    | Feld | Pflicht | Bedeutung |
    |------|---------|-----------|
    | `topic_prefix` | ja | am Shelly eingestelltes MQTT-Präfix (Geräte-Kennung) |
    | `switch_id` | nein | Nummer des Schaltkanals (Standard 0 — die einzige bei einer Steckdose) |
    | `rated_power_w` | nein | Nennleistung, nur als Rückfallwert ohne `apower` |
    | `command_timeout_s` | nein | Wartezeit auf die Statusbestätigung (Standard 5 s) |

    Kein `dimming`-Feld: eine Shelly-Steckdose ist rein an/aus, anders als ein
    ESP32-Kanal mit PWM. `power_measurement` ist ebenfalls keine Konfiguration —
    ob gemessen wird, zeigt die Statusmeldung selbst (`apower` vorhanden oder nicht),
    nicht eine vorab behauptete Fähigkeit.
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
            raise ConfigurationError("ShellyDriver braucht einen MqttClient", device_id=device_id)
        if "topic_prefix" not in config:
            raise ConfigurationError(
                "ShellyDriver braucht 'topic_prefix' in der driver_config", device_id=device_id
            )
        self._client = client
        self._prefix = str(config["topic_prefix"]).strip("/")
        self._switch_id = int(config.get("switch_id", 0))
        self._state = DeviceState()
        self._state_known = False
        self._power_measured = False
        self._available = True
        self._confirmed = asyncio.Event()
        self._subscribed = False
        self._pending_replies: dict[int, asyncio.Future[dict[str, Any]]] = {}

    # ── Topics ─────────────────────────────────────────────────────────────────

    @property
    def rpc_topic(self) -> str:
        return f"{self._prefix}/rpc"

    @property
    def status_topic(self) -> str:
        return f"{self._prefix}/status/switch:{self._switch_id}"

    @property
    def online_topic(self) -> str:
        return f"{self._prefix}/online"

    @property
    def _src(self) -> str:
        """Eigener Antwort-Themenzweig — je Gerät eindeutig, keine Verwechslung zweier
        Steckdosen bei gleichzeitigem Schalten."""
        return f"{REPLY_ROOT}/{self._device_id}"

    @property
    def _reply_topic(self) -> str:
        return f"{self._src}/rpc"

    # ── Verbindung ─────────────────────────────────────────────────────────────

    async def _open(self) -> None:
        if self._subscribed:
            return
        await self._client.subscribe(self.status_topic, self._on_status)
        await self._client.subscribe(self.online_topic, self._on_online)
        await self._client.subscribe(self._reply_topic, self._on_rpc_reply)
        self._subscribed = True

    async def _on_status(self, message: MqttMessage) -> None:
        data = message.json()
        if not isinstance(data, dict) or "output" not in data:
            log.warning(
                "Unlesbare Statusmeldung",
                extra={"device": self._device_id, "payload": message.text()[:120]},
            )
            return
        output = bool(data["output"])
        power_w = data.get("apower")
        self._power_measured = power_w is not None
        self._state = DeviceState(
            power=output,
            output=100.0 if output else 0.0,
            power_w=float(power_w) if power_w is not None else None,
        )
        self._state_known = True
        self._confirmed.set()

    async def _on_online(self, message: MqttMessage) -> None:
        was = self._available
        self._available = message.text().strip().lower() == "true"
        if was != self._available:
            log.info(
                "Geräteverfügbarkeit geändert",
                extra={"device": self._device_id, "available": self._available},
            )

    async def _on_rpc_reply(self, message: MqttMessage) -> None:
        """Ordnet jede RPC-Antwort per `id` der wartenden Anfrage zu (Modulkopf).

        Nach `Switch.Set` liefert das nach wie vor nur einen sofortigen Fehler vor —
        der tatsächliche Zustand kommt weiterhin über `status_topic`. Nach
        `Switch.GetStatus` (aus `_query_status`, für `health_check`) enthält die
        Antwort selbst das Ergebnis.
        """
        data = message.json()
        if not isinstance(data, dict):
            return
        request_id = data.get("id")
        future = (
            self._pending_replies.pop(request_id, None) if isinstance(request_id, int) else None
        )
        if future is not None and not future.done():
            future.set_result(data)
        if "error" in data:
            error = data["error"]
            log.warning(
                "Shelly lehnt Anfrage ab",
                extra={"device": self._device_id, "fehler": error},
            )

    async def _query_status(self, timeout_s: float) -> dict[str, Any]:
        """Fragt den Zustand aktiv per `Switch.GetStatus`-RPC ab.

        Anders als `get_state()` — reiner Cache aus der letzten Push-Meldung — prüft
        dies das Gerät jetzt gerade (Modulkopf, WP-293). Wirft `DeviceUnavailableError`,
        wenn keine Antwort innerhalb von `timeout_s` eintrifft.
        """
        request_id = next(_request_ids)
        future: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending_replies[request_id] = future
        request = {
            "id": request_id,
            "src": self._src,
            "method": "Switch.GetStatus",
            "params": {"id": self._switch_id},
        }
        try:
            await self._client.publish(self.rpc_topic, request, qos=1, retain=False)
            try:
                return await asyncio.wait_for(future, timeout_s)
            except TimeoutError as error:
                raise DeviceUnavailableError(
                    "Keine Antwort auf Zustandsabfrage",
                    device_id=self._device_id,
                    timeout_s=timeout_s,
                ) from error
        finally:
            self._pending_replies.pop(request_id, None)

    # ── Fähigkeiten und Zustand ────────────────────────────────────────────────

    def capabilities(self) -> DeviceCapabilities:
        rated = self._config.get("rated_power_w")
        return DeviceCapabilities(
            power=True,
            dimming=False,
            min_output=0.0,
            max_output=100.0,
            telemetry=True,
            power_measurement=self._power_measured or rated is not None,
            control_modes=(ControlMode.ON_OFF,),
        )

    async def get_state(self) -> DeviceState:
        if not self._available:
            raise DeviceUnavailableError("Gerät meldet sich als offline", device_id=self._device_id)
        return self._state

    async def _apply(self, state: DeviceState) -> DeviceState:
        if not self._available:
            raise DeviceUnavailableError("Gerät meldet sich als offline", device_id=self._device_id)

        if self._state_known and state.power == self._state.power:
            # Ein Shelly veröffentlicht `status/switch:{n}` nur bei einer tatsächlichen
            # Zustandsänderung — ein Schaltbefehl auf den bereits geltenden Zustand (etwa
            # "aus" auf ein bereits ausgeschaltetes Gerät) bekäme dann nie eine neue
            # Bestätigung und liefe unweigerlich in den Timeout, obwohl am Gerät nichts zu
            # tun ist. Der zuletzt bestätigte Zustand reicht hier als Antwort — dieselbe
            # Quelle, die auch `get_state()` verwendet, keine erfundene.
            return self._state

        request = {
            "id": next(_request_ids),
            "src": self._src,
            "method": "Switch.Set",
            "params": {"id": self._switch_id, "on": state.power},
        }

        self._confirmed.clear()
        await self._client.publish(self.rpc_topic, request, qos=1, retain=False)

        timeout = float(self._config.get("command_timeout_s", DEFAULT_TIMEOUT_S))
        try:
            await asyncio.wait_for(self._warten_auf(state.power), timeout)
        except TimeoutError as error:
            # Nicht als erfolgreich melden: der Aufrufer muss erfahren, dass der
            # Zustand unbekannt ist (Spec §2) — genau wie bei `MqttDriver`.
            raise DeviceUnavailableError(
                "Keine Statusbestätigung des Geräts",
                device_id=self._device_id,
                timeout_s=timeout,
            ) from error
        return self._state

    async def _warten_auf(self, power: bool) -> None:
        """Wartet auf eine Statusmeldung, die den **befohlenen** Zustand traegt.

        Ein Shelly meldet `status/switch:{n}` auch bei reinen Leistungsaenderungen
        (`apower`). Traf eine solche Meldung zwischen Befehl und tatsaechlichem Schalten
        ein, galt der Befehl bisher als bestaetigt — mit dem alten Zustand (beobachtet
        2026-09-20 an `shelly0`: befohlen „an", zurueckgemeldet und protokolliert „0").
        Erst eine Meldung mit passendem Zustand beendet das Warten.
        """
        while self._state.power != power or not self._state_known:
            # Erst leeren, dann erneut pruefen: eine Meldung, die zwischen Pruefung und
            # `wait()` eintraefe, ginge sonst verloren.
            self._confirmed.clear()
            if self._state_known and self._state.power == power:
                return
            await self._confirmed.wait()

    async def health_check(self) -> DeviceHealth:
        if not self._client.connected:
            return DeviceHealth(
                status=HealthStatus.UNREACHABLE,
                detail=f"MQTT nicht verbunden: {self._client.last_error or 'unbekannt'}",
                checked_at=self._clock.now(),
            )
        if not self._available:
            # Last-Will hat bereits "offline" gemeldet — eine zusätzliche Abfrage
            # bestätigte nur, was schon feststeht.
            return DeviceHealth(
                status=HealthStatus.UNREACHABLE,
                detail="Gerät meldet offline",
                checked_at=self._clock.now(),
            )

        timeout = float(self._config.get("command_timeout_s", DEFAULT_TIMEOUT_S))
        try:
            reply = await self._query_status(timeout)
        except DeviceUnavailableError as error:
            # Kein Last-Will, aber auch keine Antwort: derselbe Fall, den das
            # Last-Will eigentlich melden sollte (Modulkopf) — ohne diese aktive
            # Prüfung bliebe das Gerät fälschlich "erreichbar" mit seinem letzten,
            # unter Umständen längst falschen, Zustand (WP-293).
            return DeviceHealth(
                status=HealthStatus.UNREACHABLE,
                detail=str(error),
                checked_at=self._clock.now(),
            )

        result = reply.get("result")
        if not isinstance(result, dict) or "output" not in result:
            return DeviceHealth(
                status=HealthStatus.FAILED,
                detail="Unlesbare Antwort auf Zustandsabfrage",
                checked_at=self._clock.now(),
            )

        output = bool(result["output"])
        power_w = result.get("apower")
        self._power_measured = self._power_measured or power_w is not None
        self._state = DeviceState(
            power=output,
            output=100.0 if output else 0.0,
            power_w=float(power_w) if power_w is not None else None,
        )
        self._state_known = True
        return DeviceHealth(
            status=HealthStatus.OK,
            detail=f"online über {self.status_topic}",
            checked_at=self._clock.now(),
            last_seen_at=self._clock.now(),
        )


PLUGIN = DriverPlugin(
    driver_type=DRIVER_TYPE,
    factory=ShellyDriver,
    version="0.1.0",
    description="Shelly-Steckdose (Plus/Gen3) über ihr eigenes MQTT-Vokabular",
    config_schema={
        "topic_prefix": {"type": "string", "required": True, "example": "shellyplusplug-s-abc123"},
        "switch_id": {"type": "integer", "default": 0},
        "rated_power_w": {"type": "number", "required": False, "unit": "watt"},
        "command_timeout_s": {"type": "number", "default": DEFAULT_TIMEOUT_S},
    },
)
