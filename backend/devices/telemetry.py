"""Brücke zwischen MQTT und Plattform (Spec §6, §45; Format: `docs/MQTT.md`).

Aufgaben:

1. Messwerte von den Node-Topics annehmen und über den **normalen** Ingest-Pfad
   schreiben — gleiche Kalibrierung, Plausibilitätsprüfung und Events wie bei
   Messwerten über die API (WP-004).
2. Heartbeat und Verfügbarkeit der Nodes verfolgen.
3. Unbekannte Nodes anlegen und melden — Geräte und Sensoren **nicht** (Spec §10
   verlangt eine bewusste Registrierung).

Zwei Entwurfsentscheidungen:

* **Gepuffert, nicht pro Nachricht.** Bei 100 Sensoren im 10-Sekunden-Takt wären das
  10 Datenbankschreibvorgänge pro Sekunde. Ein Puffer mit kurzem Flush-Intervall macht
  daraus einen.
* **Zuordnung mit Zwischenspeicher.** Jede Nachricht müsste sonst Grow, Zone und
  Sensor nachschlagen. Der Zwischenspeicher wird nach kurzer Zeit erneuert, damit ein
  neu angelegter Sensor auch ohne Neustart Werte bekommt.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.clock import Clock
from core.errors import TooManyError
from core.events import EventBus
from core.logging import get_logger
from devices.mqtt import MqttClient, MqttMessage
from grow.models import Grow, Zone
from sensors.events import SensorWentStale
from sensors.ingest import IngestService, IngestThrottle
from sensors.models import Sensor
from sensors.schemas import MeasurementIn

log = get_logger(__name__)

CACHE_TTL_S = 30.0
"""Wie lange die Zuordnung Topic → Sensor gilt. Kurz genug, dass ein neu angelegter
Sensor ohne Neustart Werte bekommt."""

FLUSH_INTERVAL_S = 1.0
MAX_BUFFER = 5000


@dataclass(slots=True)
class _Reading:
    """Ein noch nicht geschriebener Messwert."""

    grow_key: str
    source: str
    quantity: str
    value: float
    timestamp: datetime | None
    unit: str | None = None
    quality: float = 1.0


@dataclass(slots=True)
class BridgeStatistics:
    """Zahlen für `/health` und die Fehlersuche."""

    received: int = 0
    written: int = 0
    unresolved: int = 0
    """Messwerte ohne passenden Sensor. Werden gezählt, nicht verschwiegen."""

    malformed: int = 0
    throttled: int = 0
    """Messwerte, die die Mengenbegrenzung abgewiesen hat (WP-211, Punkt 5).

    **Gezaehlt und nicht verschwiegen** — dieselbe Haltung wie bei `unresolved`. Ein
    stiller Verlust saehe fuer den Betreiber aus wie ein Node, der nichts schickt.
    """

    nodes_discovered: int = 0
    heartbeats: int = 0
    grow_segment_fallback: int = 0
    """Werte, die über (Quelle, Größe) statt über das Grow-Segment zugeordnet wurden —
    der Node sendet noch unter dem Topic eines früheren Grows."""
    unresolved_topics: dict[str, int] = field(default_factory=dict)
    """Die Topics, zu denen kein Sensor gefunden wurde — damit ein Tippfehler in der
    Node-Konfiguration sichtbar wird, statt in einem Zähler zu verschwinden."""


class MqttTelemetryBridge:
    """Nimmt Telemetrie von MQTT an und schreibt sie in die Plattform."""

    def __init__(
        self,
        client: MqttClient,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        events: EventBus,
        throttle: IngestThrottle | None = None,
    ) -> None:
        self._client = client
        # **Dieselbe Begrenzung wie am HTTPS-Weg** (WP-183b, jetzt WP-211 Punkt 5).
        #
        # Sie fehlte hier, und das waere beim Umschalten auf MQTT ein Schutz gewesen, der
        # lautlos wegfaellt: `POST /measurements` weist ueber der Grenze mit 429 ab, MQTT
        # nahm alles an. Ein Node, der Amok laeuft, fuellt die Hypertable — und auf einer
        # Maschine mit mehreren Kunden trifft eine volle Platte **alle**.
        #
        # `None` heisst „keine Begrenzung" und ist die Vorgabe fuer Aufrufer, die keine
        # Settings haben (Tests, Simulation).
        self._throttle = throttle
        self._sessions = session_factory
        self._clock = clock
        self._events = events
        self._buffer: list[_Reading] = []
        self._lookup: dict[tuple[str, str, str], str] = {}
        self._fallback: dict[tuple[str, str], str] = {}
        self._lookup_filled_at: float | None = None
        self._flush_task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self.statistics = BridgeStatistics()

    # ── Lebenszyklus ───────────────────────────────────────────────────────────

    async def start(self) -> None:
        await self._client.subscribe(self._client.topics.all_nodes(), self._on_message)
        self._flush_task = asyncio.create_task(self._flush_loop(), name="mqtt-flush")
        log.info("Telemetrie-Brücke gestartet")

    async def stop(self) -> None:
        if self._flush_task is not None:
            self._flush_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._flush_task
            self._flush_task = None
        await self.flush()

    # ── Nachrichtenverarbeitung ────────────────────────────────────────────────

    async def _on_message(self, message: MqttMessage) -> None:
        topics = self._client.topics

        meta = topics.parse_node_meta(message.topic)
        if meta is not None:
            grow_key, source, suffix = meta
            await self._handle_node_meta(grow_key, source, suffix, message)
            return

        parsed = topics.parse_telemetry(message.topic)
        if parsed is None:
            return

        self.statistics.received += 1
        readings = self._extract(parsed.grow, parsed.source, parsed.quantity, message)
        if not readings:
            self.statistics.malformed += 1
            log.warning(
                "Unlesbare Telemetrie",
                extra={"topic": message.topic, "payload": message.text()[:120]},
            )
            return

        # **Je Node gezaehlt, nicht je Topic** — dieselbe Groesse wie am HTTPS-Weg. Der
        # Ursprung eines Messwerts ist `source`: ein Node oder eine Zone (`docs/MQTT.md`).
        # Ohne Node-Zuordnung ist es ein gemeinsamer Zaehler, wie beim namenlosen Ingest.
        #
        # **Abgewiesen wird der ganze Stapel**, nicht ein Teil davon: eine halbe Annahme
        # waere eine Bilanz, die niemand deuten kann. Ueber MQTT gibt es keine Antwort, mit
        # der man das dem Node sagen koennte — darum ein Zaehler und eine Warnung, damit es
        # nicht in der Stille verschwindet.
        if self._throttle is not None:
            try:
                self._throttle.check(parsed.source, len(readings))
            except TooManyError as grenze:
                self.statistics.throttled += len(readings)
                log.warning(
                    "Telemetrie abgewiesen (Mengenbegrenzung)",
                    extra={"quelle": parsed.source, "werte": len(readings), "grund": str(grenze)},
                )
                return

        async with self._lock:
            self._buffer.extend(readings)
            over_limit = len(self._buffer) >= MAX_BUFFER
        if over_limit:
            # Backpressure: lieber sofort schreiben als unbegrenzt puffern.
            await self.flush()

    def _extract(
        self, grow_key: str, source: str, quantity: str | None, message: MqttMessage
    ) -> list[_Reading]:
        """Liest die Nutzlastformen aus `docs/MQTT.md`."""
        data = message.json()

        if isinstance(data, dict) and isinstance(data.get("measurements"), dict):
            timestamp = _parse_timestamp(data.get("timestamp"))
            return [
                _Reading(
                    grow_key=grow_key,
                    source=source,
                    quantity=str(name),
                    value=float(value),
                    timestamp=timestamp,
                    quality=float(data.get("quality", 1.0)),
                )
                for name, value in data["measurements"].items()
                if isinstance(value, int | float)
            ]

        if quantity is None:
            return []

        if isinstance(data, dict) and "value" in data:
            try:
                value = float(data["value"])
            except (TypeError, ValueError):
                return []
            return [
                _Reading(
                    grow_key=grow_key,
                    source=source,
                    quantity=quantity,
                    value=value,
                    timestamp=_parse_timestamp(data.get("timestamp")),
                    unit=data.get("unit"),
                    quality=float(data.get("quality", 1.0)),
                )
            ]

        number = message.number()
        if number is None:
            return []
        return [
            _Reading(
                grow_key=grow_key,
                source=source,
                quantity=quantity,
                value=number,
                timestamp=None,
            )
        ]

    # ── Schreiben ──────────────────────────────────────────────────────────────

    async def _flush_loop(self) -> None:
        while True:
            await asyncio.sleep(FLUSH_INTERVAL_S)
            try:
                await self.flush()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.exception("Flush fehlgeschlagen", extra={"error": str(error)})

    async def flush(self) -> int:
        """Schreibt den Puffer. Liefert die Anzahl gespeicherter Werte."""
        async with self._lock:
            pending, self._buffer = self._buffer, []
        if not pending:
            return 0

        async with self._sessions() as session:
            lookup = await self._sensor_lookup(session)
            batch: list[MeasurementIn] = []
            for reading in pending:
                sensor_id = lookup.get((reading.grow_key, reading.source, reading.quantity))
                if sensor_id is None:
                    # Ein Node sendet oft weiter unter dem Grow-Segment des vorigen
                    # Grows, wenn die Sensoren umgezogen sind. Ist (Quelle, Größe)
                    # eindeutig, gilt der Wert trotzdem dem Sensor.
                    sensor_id = self._fallback.get((reading.source, reading.quantity))
                    if sensor_id is not None:
                        self.statistics.grow_segment_fallback += 1
                if sensor_id is None:
                    self.statistics.unresolved += 1
                    key = f"{reading.grow_key}/{reading.source}/{reading.quantity}"
                    self.statistics.unresolved_topics[key] = (
                        self.statistics.unresolved_topics.get(key, 0) + 1
                    )
                    continue
                batch.append(
                    MeasurementIn(
                        sensor_id=sensor_id,
                        timestamp=reading.timestamp,
                        value=reading.value,
                        unit=reading.unit,
                        quality=reading.quality,
                    )
                )

            if not batch:
                await session.commit()
                return 0

            service = IngestService(session=session, clock=self._clock, events=self._events)
            result = await service.ingest(batch)
            await session.commit()

        self.statistics.written += result.accepted
        if result.rejected:
            log.warning(
                "Messwerte aus MQTT abgelehnt",
                extra={"rejected": result.rejected, "reason": result.rejections[0].reason},
            )
        return result.accepted

    async def _sensor_lookup(self, session: AsyncSession) -> dict[tuple[str, str, str], str]:
        """Zuordnung (Grow-Segment, Quelle, Größe) → Sensor-ID.

        Jeder Sensor wird unter mehreren Schlüsseln geführt: Grow-Nummer und
        Grow-UUID, Node-ID und Zonen-Schlüssel. So funktionieren beide Formen aus
        `docs/MQTT.md` ohne Sonderfall in der Nachrichtenverarbeitung.
        """
        now = self._clock.monotonic()
        if self._lookup_filled_at is not None and now - self._lookup_filled_at < CACHE_TTL_S:
            return self._lookup

        rows = (
            await session.execute(
                select(Sensor, Grow.number, Grow.id, Zone.key)
                .join(Grow, Grow.id == Sensor.grow_id)
                .outerjoin(Zone, Zone.id == Sensor.zone_id)
                .where(Sensor.enabled.is_(True))
            )
        ).all()

        lookup: dict[tuple[str, str, str], str] = {}
        candidates: dict[tuple[str, str], set[str]] = {}
        topics = self._client.topics
        for sensor, number, grow_id, zone_key in rows:
            grow_keys = {topics.grow_key(number), str(number), grow_id}
            sources = {sensor.node_id, zone_key}
            quantities = {sensor.sensor_type_id, sensor.external_key}
            for grow_key in grow_keys:
                for source in sources:
                    for quantity in quantities:
                        if source and quantity:
                            lookup[(grow_key, source, quantity)] = sensor.id
                            candidates.setdefault((source, quantity), set()).add(sensor.id)

        self._lookup = lookup
        self._fallback = {
            key: next(iter(ids)) for key, ids in candidates.items() if len(ids) == 1
        }
        self._lookup_filled_at = now
        return lookup

    # ── Nodes ──────────────────────────────────────────────────────────────────

    async def _handle_node_meta(
        self, grow_key: str, source: str, suffix: str, message: MqttMessage
    ) -> None:
        from devices.models import Node, NodeStatus

        async with self._sessions() as session:
            node = await session.get(Node, source)

            if node is None:
                zone = await session.scalar(select(Zone).where(Zone.key == source))
                if zone is not None:
                    # Die Quelle ist eine Zone, kein Node — dann gibt es nichts zu
                    # entdecken.
                    return
                node = Node(
                    id=source,
                    name=source,
                    status=NodeStatus.OFFLINE,
                    extra={"discovered_via": "mqtt", "grow_topic": grow_key},
                )
                session.add(node)
                self.statistics.nodes_discovered += 1
                log.info("Neuer Node entdeckt", extra={"node": source})

            if suffix == "available":
                offline = message.text().lower() == "offline"
                node.status = NodeStatus.OFFLINE if offline else NodeStatus.ONLINE
                if not offline:
                    node.last_seen_at = self._clock.now()
            else:
                data = message.json()
                node.status = NodeStatus.ONLINE
                node.last_seen_at = self._clock.now()
                self.statistics.heartbeats += 1
                if isinstance(data, dict):
                    firmware = data.get("firmware")
                    if isinstance(firmware, str):
                        node.firmware_version = firmware
                    node.extra = {
                        **node.extra,
                        **{
                            key: value
                            for key, value in data.items()
                            if key in ("rssi", "uptime_s", "free_heap")
                        },
                    }

            await session.commit()

    async def check_stale_nodes(self) -> list[str]:
        """Setzt Nodes ohne Heartbeat auf offline (Spec §37).

        Der Node fährt in diesem Fall sein lokales Fallback-Profil — der Hub kann das
        nicht erzwingen, nur feststellen und melden.
        """
        from devices.models import Node, NodeStatus

        now = self._clock.now()
        stale: list[str] = []
        async with self._sessions() as session:
            nodes = (
                await session.scalars(select(Node).where(Node.status == NodeStatus.ONLINE))
            ).all()
            for node in nodes:
                if node.last_seen_at is None:
                    continue
                age = (now - node.last_seen_at).total_seconds()
                if age <= node.heartbeat_timeout_s:
                    continue
                node.status = NodeStatus.OFFLINE
                stale.append(node.id)
                log.warning(
                    "Node ohne Heartbeat",
                    extra={"node": node.id, "age_s": round(age, 1)},
                )
                await self._events.publish(
                    SensorWentStale(
                        occurred_at=now,
                        sensor_id=node.id,
                        sensor_type_id="node",
                        last_seen_at=node.last_seen_at,
                        stale_after_s=node.heartbeat_timeout_s,
                        details={"reason": "heartbeat_timeout"},
                    )
                )
            await session.commit()
        return stale


def _parse_timestamp(value: object) -> datetime | None:
    """Liest einen ISO-Zeitstempel. Ohne Zeitzone gilt er als ungültig.

    Ein Zeitstempel ohne Zeitzone ist nicht eindeutig — dann ist die Empfangszeit die
    ehrlichere Angabe.
    """
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None
