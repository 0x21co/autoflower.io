"""Home-Assistant-Integration über MQTT Discovery (Spec §63, WP-035).

**Wo eine Integration sich einhängt — die von WP-033d offen gelassene Frage — ist hier
konkret beantwortet:** lesend am Event-Bus (`MeasurementRecorded`, `DeviceStateChanged`,
`DeviceHealthChanged`), schreibend **ausschliesslich** über `ActuationGateway.apply()`
(ADR-0004). Ein Schaltbefehl aus Home Assistant nimmt exakt denselben Weg wie ein Klick in
der eigenen Oberfläche (`api/v1/devices.actuate`) — Safety Policy, Audit Log, alles
unverändert. Es gibt keinen zweiten, kürzeren Pfad zur Hardware, nur weil die Anfrage von
aussen kommt.

**Ein eigener Themenbaum, getrennt vom Node-Protokoll.** `docs/MQTT.md` beschreibt, wie
ESP32-Nodes mit dem Hub sprechen (`grow/{grow}/...`); Home Assistant spricht mit dem Hub
über `motherplant/ha/...` und die von Home Assistant selbst vorgegebenen
`{discovery_prefix}/...`-Themen. Zwei Protokolle auf demselben Broker, aber nie
verwechselbar.

**Sensoren laufen über `expire_after`, Geräte über eine Verfügbarkeits-Meldung.** Ein Sensor
hat bereits eine Angabe, wie lange ein Wert gilt (`Sensor.stale_after_s`, Spec §35) — Home
Assistants eigener `expire_after`-Mechanismus markiert die Entität danach automatisch als
nicht verfügbar, ohne dass dieser Code eine zweite Uhr führen muss. Ein Gerät hat das nicht;
dafür gibt es hier eine eigene Verfügbarkeits-Meldung, gespeist aus `DeviceHealthChanged`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from automation.gateway import ActuationGateway
from automation.safety import Actor, ActuationRequest
from core.errors import NotFoundError
from core.events import EventBus
from core.logging import get_logger
from devices.events import DeviceHealthChanged, DeviceStateChanged
from devices.models import Device
from devices.mqtt import MqttClient, MqttMessage
from grow.models import Grow
from sensors.events import MeasurementRecorded
from sensors.models import Sensor, SensorType

log = get_logger(__name__)

TOPIC_ROOT = "motherplant/ha"
"""Eigener Themenbaum, getrennt von `grow/...` (Node-Protokoll, `docs/MQTT.md`)."""

_SENSOR_DEVICE_CLASSES: dict[str, tuple[str | None, str]] = {
    # sensor_type_id -> (Home-Assistant-device_class, unit_of_measurement)
    # Nur die eingebauten Typen (Spec §7); ein Plugin-Typ ohne Eintrag bekommt trotzdem
    # eine Entität — nur ohne besonderes Symbol/Diagramm in Home Assistant. Eine geratene
    # device_class für einen unbekannten Typ wäre die falsche Behauptung.
    "temperature": ("temperature", "°C"),
    "humidity": ("humidity", "%"),
    "co2": ("carbon_dioxide", "ppm"),
    "leaf_temperature": ("temperature", "°C"),
    "substrate_moisture": ("moisture", "%"),
    "water_temperature": ("temperature", "°C"),
    "pressure": ("pressure", "hPa"),
    "power": ("power", "W"),
    "ph": (None, "pH"),  # kein Home-Assistant-device_class fuer pH
}


def _sensor_topic(kind: str, sensor_id: str) -> str:
    return f"{TOPIC_ROOT}/sensor/{sensor_id}/{kind}"


def _device_topic(kind: str, device_id: str) -> str:
    return f"{TOPIC_ROOT}/device/{device_id}/{kind}"


@dataclass(frozen=True, slots=True)
class _HaDevice:
    """Die Gruppierung mehrerer Entitäten unter einer Karte in Home Assistant."""

    grow_id: str
    grow_name: str

    def as_dict(self) -> dict[str, object]:
        return {
            "identifiers": [f"motherplant-{self.grow_id}"],
            "name": self.grow_name,
            "manufacturer": "AutoFlower",
        }


def _sensor_discovery(
    sensor: Sensor, sensor_type: SensorType, ha_device: _HaDevice | None
) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": sensor.name,
        "unique_id": f"motherplant_sensor_{sensor.id}",
        "state_topic": _sensor_topic("state", sensor.id),
        "unit_of_measurement": sensor_type.unit,
        "expire_after": sensor.stale_after_s,
        "state_class": "measurement",
    }
    known = _SENSOR_DEVICE_CLASSES.get(sensor.sensor_type_id)
    if known is not None:
        device_class, unit = known
        payload["unit_of_measurement"] = unit
        if device_class is not None:
            payload["device_class"] = device_class
    if ha_device is not None:
        payload["device"] = ha_device.as_dict()
    return payload


def _device_discovery(device: Device, ha_device: _HaDevice | None) -> tuple[str, dict[str, object]]:
    """Baut die Discovery-Nutzlast — als `number` fuer dimmbare Geraete, `switch` sonst.

    `Device.is_dimmable` gibt es bereits (`control_mode is not ControlMode.ON_OFF`, Spec §9)
    — dieselbe Unterscheidung, die die Oberflaeche fuer den Schaltregler trifft.
    """
    common: dict[str, object] = {
        "name": device.name,
        "state_topic": _device_topic("state", device.id),
        "command_topic": _device_topic("set", device.id),
        "availability_topic": _device_topic("available", device.id),
        "payload_available": "online",
        "payload_not_available": "offline",
    }
    if ha_device is not None:
        common["device"] = ha_device.as_dict()

    if device.is_dimmable:
        component = "number"
        common.update(
            {
                "unique_id": f"motherplant_device_{device.id}",
                "min": device.min_output,
                "max": device.max_output,
                "step": 1,
                "unit_of_measurement": "%",
            }
        )
    else:
        component = "switch"
        common.update(
            {
                "unique_id": f"motherplant_device_{device.id}",
                "payload_on": "ON",
                "payload_off": "OFF",
                "state_on": "ON",
                "state_off": "OFF",
            }
        )
    return component, common


class HomeAssistantBridge:
    """Spiegelt Sensoren und Geraete nach Home Assistant und nimmt Schaltbefehle entgegen.

    Laeuft nur, wenn `MOTHERPLANT_HOME_ASSISTANT_ENABLED=true` — Vorgabe aus, wie bei Ollama
    (WP-034): eine Installation ohne Home Assistant soll nicht ungefragt
    Discovery-Nachrichten auf den eigenen Broker schreiben.
    """

    def __init__(
        self,
        mqtt: MqttClient,
        session_factory: async_sessionmaker[AsyncSession],
        events: EventBus,
        gateway: ActuationGateway,
        *,
        enabled: bool,
        discovery_prefix: str,
    ) -> None:
        self._mqtt = mqtt
        self._sessions = session_factory
        self._events = events
        self._gateway = gateway
        self._enabled = enabled
        self._prefix = discovery_prefix
        self._unsubscribers: list[Callable[[], None]] = []

    async def start(self) -> None:
        if not self._enabled:
            return

        async with self._sessions() as session:
            await self._publish_all_discovery(session)

        await self._mqtt.subscribe(f"{TOPIC_ROOT}/device/+/set", self._on_command)

        self._unsubscribers = [
            self._events.subscribe(MeasurementRecorded, self._on_measurement),
            self._events.subscribe(DeviceStateChanged, self._on_device_state),
            self._events.subscribe(DeviceHealthChanged, self._on_device_health),
        ]
        log.info("Home-Assistant-Bruecke gestartet", extra={"praefix": self._prefix})

    async def stop(self) -> None:
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers = []

    # ── Discovery ──────────────────────────────────────────────────────────────

    async def _grow_lookup(self, session: AsyncSession) -> dict[str, _HaDevice]:
        rows = (await session.execute(select(Grow.id, Grow.name))).all()
        return {grow_id: _HaDevice(grow_id=grow_id, grow_name=name) for grow_id, name in rows}

    async def _publish_all_discovery(self, session: AsyncSession) -> None:
        grows = await self._grow_lookup(session)

        sensor_types = {row.id: row for row in (await session.scalars(select(SensorType))).all()}
        sensors = (await session.scalars(select(Sensor).where(Sensor.enabled.is_(True)))).all()
        for sensor in sensors:
            sensor_type = sensor_types.get(sensor.sensor_type_id)
            if sensor_type is None:
                continue  # kann nur bei einer geloeschten Referenz passieren
            ha_device = grows.get(sensor.grow_id) if sensor.grow_id else None
            payload = _sensor_discovery(sensor, sensor_type, ha_device)
            topic = f"{self._prefix}/sensor/motherplant_{sensor.id}/config"
            await self._mqtt.publish(topic, payload, qos=1, retain=True)

        devices = (await session.scalars(select(Device).where(Device.enabled.is_(True)))).all()
        for device in devices:
            ha_device = grows.get(device.grow_id) if device.grow_id else None
            component, payload = _device_discovery(device, ha_device)
            topic = f"{self._prefix}/{component}/motherplant_{device.id}/config"
            await self._mqtt.publish(topic, payload, qos=1, retain=True)

        log.info(
            "Discovery veroeffentlicht",
            extra={"sensoren": len(sensors), "geraete": len(devices)},
        )

    # ── Zustand -> Home Assistant ─────────────────────────────────────────────

    async def _on_measurement(self, event: MeasurementRecorded) -> None:
        await self._mqtt.publish(
            _sensor_topic("state", event.sensor_id), f"{event.value:.3f}", qos=0, retain=True
        )

    async def _on_device_state(self, event: DeviceStateChanged) -> None:
        if event.after is None:
            return
        # Der Discovery-Typ (number vs. switch) entscheidet beim Anlegen ueber
        # `Device.is_dimmable` (Spec §9) — die Zustandsmeldung muss demselben Format folgen,
        # sonst zeigt Home Assistant "unbekannt" statt eines Werts.
        async with self._sessions() as session:
            device = await session.get(Device, event.device_id)
        if device is None:
            return
        payload = (
            f"{event.after.output:.1f}"
            if device.is_dimmable
            else ("ON" if event.after.power else "OFF")
        )
        await self._mqtt.publish(
            _device_topic("state", event.device_id), payload, qos=0, retain=True
        )

    async def _on_device_health(self, event: DeviceHealthChanged) -> None:
        availability = "offline" if event.became_unusable else "online"
        await self._mqtt.publish(
            _device_topic("available", event.device_id), availability, qos=1, retain=True
        )

    # ── Home Assistant -> Schaltbefehl ────────────────────────────────────────

    async def _on_command(self, message: MqttMessage) -> None:
        parts = message.topic.split("/")
        # motherplant/ha/device/{device_id}/set
        if len(parts) != 5 or parts[-1] != "set":
            return
        device_id = parts[3]

        async with self._sessions() as session:
            device = await session.get(Device, device_id)
            if device is None:
                log.warning(
                    "Home-Assistant-Befehl fuer unbekanntes Geraet", extra={"device": device_id}
                )
                return
            output = _parse_command(message.text(), device)

        try:
            result = await self._gateway.apply(
                ActuationRequest(
                    device_id=device_id,
                    output=output,
                    actor=Actor.USER,
                    actor_id="home-assistant",
                    reason="Über Home Assistant geschaltet",
                )
            )
        except NotFoundError:
            return
        log.info(
            "Home-Assistant-Befehl verarbeitet",
            extra={
                "device": device_id,
                "angefordert": output,
                "urteil": result.decision.verdict.value,
            },
        )


def _parse_command(payload: str, device: Device) -> float:
    """Uebersetzt eine Home-Assistant-Nutzlast in einen Ausgangsprozentwert.

    Dieselbe Drei-Formen-Idee wie beim ESP32-Node-Schaltbefehl (`docs/MQTT.md`,
    `firmware/esp32/core/mqtt_codec.cpp`), hier fuer switch/number statt Firmware: "ON"/"OFF"
    fuer Schalter, eine Zahl fuer den Regler.
    """
    text = payload.strip()
    if text.upper() == "ON":
        return device.max_output
    if text.upper() == "OFF":
        return 0.0
    try:
        return float(text)
    except ValueError:
        return 0.0
