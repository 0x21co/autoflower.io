"""MQTT-Anbindung des Hubs (Spec §6, §45; Format: `docs/MQTT.md`).

**Ein** Client für den ganzen Hub, nicht einer je Gerät. Bei zwanzig Geräten wären
zwanzig TCP-Verbindungen zum selben Broker reine Verschwendung, und ein Reconnect
müsste zwanzigmal einzeln behandelt werden.

Aufbau:

* `MqttTopics` — Topic-Bau und -Zerlegung, ohne Zustand und ohne Netz
* `MqttClient` — Verbindung, Reconnect, Subscriptions, Publish
* Treiber und Telemetrie-Brücke bauen darauf auf

Der Client bleibt bewusst dumm: er weiß nichts über Sensoren, Geräte oder Grows. Die
Zuordnung macht die Brücke (`devices.telemetry`).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import ssl
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

import aiomqtt

from core.clock import Clock
from core.config import Settings
from core.errors import DriverError
from core.logging import get_logger

log = get_logger(__name__)

MessageHandler = Callable[["MqttMessage"], Awaitable[None]]

QOS_TELEMETRY = 0
QOS_COMMAND = 1
"""QoS je Nachrichtenart. Begründung in `docs/MQTT.md`."""

ONLINE = "online"
OFFLINE = "offline"


@dataclass(frozen=True, slots=True)
class MqttMessage:
    """Eine empfangene Nachricht mit zerlegtem Topic."""

    topic: str
    payload: bytes
    retained: bool = False

    def text(self) -> str:
        return self.payload.decode("utf-8", errors="replace").strip()

    def json(self) -> Any:
        """Nutzlast als JSON, oder `None` wenn es keins ist.

        Wirft nicht: eine fehlerhafte Nachricht von einem Node darf die
        Nachrichtenverarbeitung nicht anhalten.
        """
        try:
            return json.loads(self.text())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None

    def number(self) -> float | None:
        """Nutzlast als Zahl, für die einfache Form aus `docs/MQTT.md`."""
        try:
            return float(self.text())
        except ValueError:
            return None


@dataclass(frozen=True, slots=True)
class TelemetryTopic:
    """Zerlegtes Telemetrie-Topic."""

    grow: str
    source: str
    quantity: str | None
    """`None`, wenn mehrere Werte in einer Nachricht kommen."""


@dataclass(frozen=True, slots=True)
class DeviceTopic:
    """Zerlegtes Geräte-Topic."""

    grow: str
    device_id: str
    suffix: str


class MqttTopics:
    """Baut und zerlegt Topics nach `docs/MQTT.md`.

    Ohne Zustand und ohne Netz, damit das Schema für sich testbar bleibt.
    """

    def __init__(self, base: str = "grow") -> None:
        self.base = base.strip("/")

    # ── Bauen ──────────────────────────────────────────────────────────────────

    @staticmethod
    def grow_key(number: int) -> str:
        """Grow-Nummer als Topic-Segment: `1` wird zu `001` (Spec §45)."""
        return f"{number:03d}"

    def telemetry(self, grow: str, source: str, quantity: str | None = None) -> str:
        parts = [self.base, grow, "node", source]
        if quantity:
            parts.append(quantity)
        return "/".join(parts)

    def node_status(self, grow: str, source: str) -> str:
        return f"{self.base}/{grow}/node/{source}/status"

    def node_available(self, grow: str, source: str) -> str:
        return f"{self.base}/{grow}/node/{source}/available"

    def device_state(self, grow: str, device_id: str) -> str:
        return f"{self.base}/{grow}/device/{device_id}/state"

    def device_set(self, grow: str, device_id: str) -> str:
        return f"{self.base}/{grow}/device/{device_id}/set"

    def device_available(self, grow: str, device_id: str) -> str:
        return f"{self.base}/{grow}/device/{device_id}/available"

    def hub_status(self, grow: str) -> str:
        return f"{self.base}/{grow}/hub/status"

    # ── Abonnements ────────────────────────────────────────────────────────────

    def all_nodes(self) -> str:
        return f"{self.base}/+/node/#"

    def all_device_states(self) -> str:
        return f"{self.base}/+/device/+/state"

    # ── Zerlegen ───────────────────────────────────────────────────────────────

    def parse_telemetry(self, topic: str) -> TelemetryTopic | None:
        """Zerlegt ein Telemetrie-Topic. `None`, wenn es keins ist.

        `status` und `available` sind keine Messwerte und werden hier bewusst nicht
        erkannt — sonst würde die Brücke versuchen, einen Heartbeat als Temperatur zu
        speichern.
        """
        parts = topic.strip("/").split("/")
        if len(parts) < 4 or parts[0] != self.base or parts[2] != "node":
            return None
        grow, source = parts[1], parts[3]
        if len(parts) == 4:
            return TelemetryTopic(grow=grow, source=source, quantity=None)
        if len(parts) == 5:
            if parts[4] in ("status", "available"):
                return None
            return TelemetryTopic(grow=grow, source=source, quantity=parts[4])
        return None

    def parse_node_meta(self, topic: str) -> tuple[str, str, str] | None:
        """Zerlegt `status`/`available` eines Nodes zu (grow, source, suffix)."""
        parts = topic.strip("/").split("/")
        if (
            len(parts) == 5
            and parts[0] == self.base
            and parts[2] == "node"
            and parts[4] in ("status", "available")
        ):
            return parts[1], parts[3], parts[4]
        return None

    def parse_device(self, topic: str) -> DeviceTopic | None:
        parts = topic.strip("/").split("/")
        if len(parts) == 5 and parts[0] == self.base and parts[2] == "device":
            return DeviceTopic(grow=parts[1], device_id=parts[3], suffix=parts[4])
        return None


class MqttConnection(Protocol):
    """Was ein Treiber vom MQTT-Client braucht.

    Ein Protokoll statt der konkreten Klasse: Treiber sollen ohne Broker testbar sein,
    und ein Treiber, der mehr als diese vier Dinge benutzt, greift zu tief.
    """

    topics: MqttTopics
    """Topic-Bau; ohne Zustand."""

    @property
    def connected(self) -> bool: ...

    @property
    def last_error(self) -> str | None: ...

    async def subscribe(self, filter_: str, handler: MessageHandler, qos: int = ...) -> None: ...

    async def publish(
        self,
        topic: str,
        payload: str | bytes | dict[str, Any],
        qos: int = ...,
        retain: bool = ...,
    ) -> None: ...


class TlsError(RuntimeError):
    """Die TLS-Konfiguration ist unbrauchbar — bevor irgendetwas verbunden wird."""


def tls_context(settings: Settings) -> ssl.SSLContext | None:
    """Baut den TLS-Kontext für die Broker-Verbindung, oder `None` für Klartext.

    **Früh und laut scheitern.** Ein fehlendes CA-Zertifikat würde sonst im Reconnect-Loop
    landen: alle paar Sekunden ein Versuch, jedes Mal derselbe Fehler, und `/health` meldet
    nur "nicht verbunden". Eine Anlage, die aus dem falschen Grund schweigt, ist schwerer zu
    reparieren als eine, die beim Start etwas sagt.
    """
    if settings.mqtt_tls_ca_file is None:
        return None

    ca = settings.mqtt_tls_ca_file
    if not ca.is_file():
        raise TlsError(
            f"MOTHERPLANT_MQTT_TLS_CA_FILE zeigt auf {ca}, dort liegt keine Datei. "
            "scripts/certs.sh erzeugt sie; im Container muss das Verzeichnis gemountet sein."
        )

    context = ssl.create_default_context(cafile=str(ca))
    if settings.mqtt_tls_insecure:
        # Reihenfolge: `check_hostname` muss vor `verify_mode` fallen, sonst wirft Python.
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


class MqttClient:
    """Verbindung zum Broker mit automatischem Reconnect.

    Der Client läuft als Hintergrundtask. Fällt der Broker aus, wird mit wachsendem
    Abstand neu verbunden und werden alle Abonnements wiederhergestellt — ohne das
    laufen die Nodes nach einem Broker-Neustart ins Leere.

    Local First (Spec §2): Ein nicht erreichbarer Broker ist kein Grund, den Hub zu
    stoppen. `connected` bleibt dann `False`, und `/health` meldet es.
    """

    RECONNECT_DELAYS = (1.0, 2.0, 5.0, 10.0, 30.0)

    def __init__(self, settings: Settings, clock: Clock) -> None:
        self._settings = settings
        self._clock = clock
        self.topics = MqttTopics(settings.mqtt_base_topic)
        self._client: aiomqtt.Client | None = None
        self._tls: ssl.SSLContext | None = None
        self._task: asyncio.Task[None] | None = None
        self._handlers: list[tuple[str, MessageHandler]] = []
        self._subscriptions: set[tuple[str, int]] = set()
        self._connected = asyncio.Event()
        self._stopping = False
        self._last_error: str | None = None
        self._messages_received = 0
        self._messages_published = 0

    # ── Lebenszyklus ───────────────────────────────────────────────────────────

    async def start(self) -> None:
        """Startet den Hintergrundtask. Kehrt sofort zurück.

        Der TLS-Kontext wird **hier** gebaut, nicht erst in `_session`: dort liegt er im
        Reconnect-Loop, und eine falsch gesetzte Zertifikatsdatei wäre dann eine Warnung
        alle paar Sekunden statt ein Fehler beim Start (WP-038c1).

        **Und trotzdem kein Abbruch.** Local First (Spec §2) gilt hier genauso wie für einen
        nicht erreichbaren Broker: eine falsche Zertifikatsangabe darf nicht die Oberfläche,
        den HTTP-Ingest und die Steuerung mitnehmen. Der Fehler landet deshalb in
        `last_error`, wird als Fehler protokolliert und steht in `/health` — die Anlage läuft
        ohne MQTT weiter und sagt, warum.
        """
        if self._task is not None:
            return
        try:
            self._tls = tls_context(self._settings)
        except TlsError as error:
            self._last_error = str(error)
            log.error("MQTT-TLS nicht benutzbar, MQTT bleibt aus", extra={"error": str(error)})
            return
        self._stopping = False
        self._task = asyncio.create_task(self._run(), name="mqtt-client")

    async def stop(self) -> None:
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        self._client = None
        self._connected.clear()

    async def wait_connected(self, timeout_s: float = 5.0) -> bool:
        """Wartet auf die Verbindung. `False` bei Zeitüberschreitung.

        Einheit im Namen, wie überall im Projekt (`stale_after_s`, `cooldown_s`).
        """
        try:
            await asyncio.wait_for(self._connected.wait(), timeout_s)
        except TimeoutError:
            return False
        return True

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    @property
    def last_error(self) -> str | None:
        return self._last_error

    @property
    def statistics(self) -> dict[str, int]:
        return {
            "received": self._messages_received,
            "published": self._messages_published,
            "subscriptions": len(self._subscriptions),
        }

    # ── Abonnieren und Senden ──────────────────────────────────────────────────

    async def subscribe(
        self, filter_: str, handler: MessageHandler, qos: int = QOS_TELEMETRY
    ) -> None:
        """Abonniert ein Topic-Filter und merkt es für den Reconnect vor."""
        self._handlers.append((filter_, handler))
        self._subscriptions.add((filter_, qos))
        if self._client is not None and self.connected:
            await self._client.subscribe(filter_, qos=qos)

    async def publish(
        self,
        topic: str,
        payload: str | bytes | dict[str, Any],
        qos: int = QOS_COMMAND,
        retain: bool = False,
    ) -> None:
        """Veröffentlicht eine Nachricht.

        Wirft `DriverError`, wenn keine Verbindung besteht. Absichtlich kein stilles
        Verwerfen: ein nicht abgesetzter Schaltbefehl muss der Aufrufer erfahren,
        damit er ihn nicht als ausgeführt protokolliert (Spec §2).
        """
        if self._client is None or not self.connected:
            raise DriverError("MQTT nicht verbunden", topic=topic, last_error=self._last_error)
        body = json.dumps(payload) if isinstance(payload, dict) else payload
        await self._client.publish(topic, body, qos=qos, retain=retain)
        self._messages_published += 1

    # ── Innenleben ─────────────────────────────────────────────────────────────

    async def _run(self) -> None:
        attempt = 0
        while not self._stopping:
            try:
                await self._session()
                attempt = 0
            except asyncio.CancelledError:
                raise
            except Exception as error:  # noqa: BLE001 — jeder Fehler führt zum Reconnect
                self._connected.clear()
                self._last_error = f"{type(error).__name__}: {error}"
                delay = self.RECONNECT_DELAYS[min(attempt, len(self.RECONNECT_DELAYS) - 1)]
                attempt += 1
                log.warning(
                    "MQTT-Verbindung verloren, neuer Versuch",
                    extra={"error": self._last_error, "retry_in_s": delay},
                )
                await asyncio.sleep(delay)

    async def _session(self) -> None:
        settings = self._settings
        async with aiomqtt.Client(
            hostname=settings.mqtt_host,
            port=settings.mqtt_port,
            username=settings.mqtt_username,
            password=settings.mqtt_password,
            identifier=settings.mqtt_client_id,
            tls_context=self._tls,
            keepalive=30,
        ) as client:
            self._client = client
            self._last_error = None
            for filter_, qos in self._subscriptions:
                await client.subscribe(filter_, qos=qos)
            self._connected.set()
            log.info(
                "MQTT verbunden",
                extra={
                    "host": settings.mqtt_host,
                    "port": settings.mqtt_port,
                    "tls": settings.mqtt_tls_ca_file is not None,
                    "subscriptions": len(self._subscriptions),
                },
            )
            if settings.mqtt_tls_ca_file is not None and settings.mqtt_tls_insecure:
                # Bei jedem Verbindungsaufbau, nicht nur beim ersten: der Schalter ist zum
                # Debuggen gedacht und wird danach vergessen (siehe `mqtt_tls_insecure`).
                log.warning(
                    "MQTT-TLS ohne Hostnamenpruefung — verschluesselt, aber ungeprueft, "
                    "mit welchem Server. MOTHERPLANT_MQTT_TLS_INSECURE abschalten und die "
                    "Adresse ins Zertifikat aufnehmen (HOSTS= in scripts/certs.sh).",
                    extra={"host": settings.mqtt_host},
                )
            async for message in client.messages:
                self._messages_received += 1
                await self._dispatch(message)

    async def _dispatch(self, message: aiomqtt.Message) -> None:
        topic = str(message.topic)
        payload = message.payload if isinstance(message.payload, bytes) else b""
        wrapped = MqttMessage(topic=topic, payload=payload, retained=message.retain)

        for filter_, handler in self._handlers:
            if not aiomqtt.Topic(topic).matches(filter_):
                continue
            try:
                await handler(wrapped)
            except Exception as error:
                log.exception(
                    "MQTT-Handler fehlgeschlagen",
                    extra={"topic": topic, "error": str(error)},
                )
