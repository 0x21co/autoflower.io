"""Fährt ein Szenario (Spec §49).

Zwei Betriebsarten:

* **rein rechnend** — `SimulationRunner.run()` liefert die Kurven zurück, ohne
  Datenbank. Damit testen Modell- und Regeltests, ohne Infrastruktur zu brauchen.
* **in die Plattform** — `ingest_run()` schreibt die Messwerte über den normalen
  Ingest-Pfad. Damit sieht die Plattform simulierte Daten so, wie sie echte sehen
  würde: gleiche Kalibrierung, gleiche Plausibilitätsprüfung, gleiche Events.

Der Runner schaltet die Geräte über ihre **Treiber**, nicht direkt. Dadurch wirken
Gerätegrenzen (`min_output`) auch in der Simulation — ein Lüfter, der unter 20 %
nicht anläuft, verhält sich hier genauso.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import Clock
from core.events import EventBus
from core.logging import get_logger
from devices.driver import DeviceDriver
from devices.models import ControlMode, Device, Node
from devices.models import DeviceState as DeviceStateRow
from devices.registry import DriverRegistry
from devices.schemas import DeviceState
from grow.models import Grow, GrowStatus, Zone
from sensors.ingest import IngestService
from sensors.models import Sensor, SensorType
from sensors.schemas import MeasurementIn
from simulation.model import BoxState, GrowBox, StepResult
from simulation.scenario import ControllerBank, Scenario

log = get_logger(__name__)

SENSOR_UNITS: dict[str, tuple[str, str]] = {
    "temperature": ("Lufttemperatur", "celsius"),
    "humidity": ("Relative Luftfeuchtigkeit", "percent"),
    "co2": ("CO2", "ppm"),
    "vpd": ("VPD", "kpa"),
    "leaf_temperature": ("Blatttemperatur", "celsius"),
    "substrate_moisture": ("Substratfeuchtigkeit", "percent"),
    "water_temperature": ("Wassertemperatur", "celsius"),
    "light": ("Lichtintensitaet", "lux"),
    "ppfd": ("Photonenflussdichte", "umol_m2s"),
}
"""Anzeigename und Einheit je simulierter Größe. `vpd` und `ppfd` sind hier
enthalten, damit ein Szenario sie als Sensor führen kann — im Betrieb rechnet die
Derived Metrics Engine den VPD aus (WP-009)."""


@dataclass(slots=True)
class Sample:
    """Ein Abtastpunkt des Simulationslaufs."""

    at: datetime
    seconds_of_day: float
    outputs: dict[str, float]
    readings: dict[str, float]
    air_temperature: float
    relative_humidity: float
    vpd: float
    co2: float
    substrate_moisture: float
    power_w: float
    transpiration_g_h: float
    air_changes_per_hour: float
    condensation_g: float


@dataclass(slots=True)
class SimulationRun:
    """Ergebnis eines Laufs."""

    scenario: Scenario
    started_at: datetime
    samples: list[Sample] = field(default_factory=list)
    energy_wh: float = 0.0
    water_ml: float = 0.0
    condensation_g: float = 0.0

    @property
    def duration(self) -> timedelta:
        return timedelta(hours=self.scenario.duration_hours)

    def series(self, quantity: str) -> list[float]:
        """Eine Größe als Liste — für Auswertung und Tests."""
        return [sample.readings[quantity] for sample in self.samples]

    def peak(self, quantity: str) -> float:
        return max(self.series(quantity))

    def at_time(self, hour: int, minute: int = 0) -> Sample | None:
        """Der Abtastpunkt, der einer Tageszeit am nächsten liegt."""
        target = hour * 3600 + minute * 60
        if not self.samples:
            return None
        return min(self.samples, key=lambda s: abs(s.seconds_of_day - target))

    def window(self, from_hour: int, hours: float) -> list[Sample]:
        """Alle Abtastpunkte in einem Tageszeitfenster.

        Das Fenster darf über Mitternacht gehen — "ab 19 Uhr, drei Stunden" muss
        funktionieren, sonst lässt sich der Lights-Off-Peak nicht messen.
        """
        start = from_hour * 3600
        length = hours * 3600
        return [
            sample for sample in self.samples if (sample.seconds_of_day - start) % 86_400 < length
        ]

    def deviation(self) -> tuple[float, float, int] | None:
        """Regelabweichung nach dem `evaluate`-Block des Szenarios.

        Gibt Mittel, Maximum und die Zahl der bewerteten Proben zurück, oder `None`,
        wenn das Szenario keine Bewertung nennt. Die Zahl gehört dazu: ein Mittel aus
        drei Proben ist kein Mittel, und wer das nicht sieht, glaubt es trotzdem.
        """
        rule = self.scenario.evaluate
        if rule is None:
            return None
        deviations: list[float] = []
        for sample in self.samples:
            if not rule.covers(sample.seconds_of_day):
                continue
            value = _quantity_of(sample, rule.quantity)
            if value is None:
                continue
            deviations.append(abs(value - rule.target))
        if not deviations:
            return None
        return sum(deviations) / len(deviations), max(deviations), len(deviations)

    def humidity_peak_after_lights_off(self, hours: float = 3.0) -> float:
        """Höchste relative Feuchte in den Stunden nach Lights-Off.

        Das ist die "primary metric" des Experiments aus Spec §43 — und der Wert, um
        den es in der Empfehlung aus §31 geht.
        """
        lights_off = self.scenario.light.lights_off.hour
        window = self.window(lights_off, hours)
        return max((sample.relative_humidity for sample in window), default=0.0)


class SimulationRunner:
    """Rechnet ein Szenario durch."""

    def __init__(
        self,
        scenario: Scenario,
        drivers: dict[str, DeviceDriver] | None = None,
        start_at: datetime | None = None,
    ) -> None:
        self.scenario = scenario
        self.box: GrowBox = scenario.build_box()
        self._drivers = drivers or {}
        start = scenario.start.time_of_day
        self._start_at = start_at or datetime(2026, 8, 1, start.hour, start.minute, tzinfo=UTC)

    @property
    def start_at(self) -> datetime:
        """Virtueller Beginn des Laufs.

        Der angelegte Grow muss dazu passen: liegen die Messwerte vor seinem
        Startdatum, findet eine Abfrage über den "ganzen Grow" nichts (siehe
        `provision`).
        """
        return self._start_at

    async def run(self, sample_every_s: float | None = None) -> SimulationRun:
        """Fährt das Szenario und liefert die Kurven.

        `sample_every_s` verdichtet die Ausgabe: bei 10-Sekunden-Schritten über 24 h
        fallen 8640 Punkte an, für eine Auswertung reichen oft 60-Sekunden-Punkte.
        Gerechnet wird immer mit `scenario.step_seconds`.
        """
        scenario = self.scenario
        run = SimulationRun(scenario=scenario, started_at=self._start_at)
        interval = sample_every_s or scenario.step_seconds
        next_sample = 0.0
        # Eigene Instanz je Lauf: die rückgekoppelten Vorgaben haben Zustand
        # (Integrator, Schaltzustand), und derselbe Szenario-Objekt soll zweimal
        # fahrbar sein, ohne dass der erste Lauf den zweiten beeinflusst.
        controllers = ControllerBank(scenario)
        reached: dict[str, float] = {}

        for step in range(scenario.steps):
            elapsed = step * scenario.step_seconds
            moment = self._start_at + timedelta(seconds=elapsed)
            seconds_of_day = moment.hour * 3600 + moment.minute * 60 + moment.second

            requested = controllers.outputs(
                seconds_of_day, _feedback(self.box.state), scenario.step_seconds, reached
            )
            actual = await self._apply(requested)
            reached = actual
            result = self.box.step(actual, scenario.step_seconds)

            run.energy_wh += result.energy_wh
            run.condensation_g += result.condensation_g
            run.water_ml += (
                self.box.sum_effect(actual, "water_ml_h") * scenario.step_seconds / 3600.0
            )

            if elapsed >= next_sample:
                run.samples.append(self._sample(moment, seconds_of_day, actual, result))
                next_sample += interval

        return run

    async def _apply(self, requested: dict[str, float]) -> dict[str, float]:
        """Schaltet die Geräte und liefert die tatsächlich erreichten Ausgänge.

        Ohne Treiber wird die Anforderung übernommen — so laufen Modelltests ohne
        Geräteobjekte. Mit Treibern gilt, was der Treiber meldet.

        WP-012: Sobald das Actuation Gateway existiert, läuft dieser Aufruf darüber,
        damit auch der Simulator die Safety Policy passiert (ADR-0004).
        """
        if not self._drivers:
            return requested

        actual: dict[str, float] = {}
        for device_id, output in requested.items():
            driver = self._drivers.get(device_id)
            if driver is None:
                actual[device_id] = output
                continue
            reached = await driver.set_state(DeviceState(power=output > 0.0, output=output))
            actual[device_id] = reached.output
        return actual

    def _sample(
        self,
        moment: datetime,
        seconds_of_day: float,
        outputs: dict[str, float],
        result: StepResult,
    ) -> Sample:
        state = result.state
        mixing = self.box.sum_effect(outputs, "mixing")
        readings = {
            quantity: self.box.read(quantity, result.light_fraction, mixing)
            for quantity in self.scenario.sensors
        }
        return Sample(
            at=moment,
            seconds_of_day=seconds_of_day,
            outputs=dict(outputs),
            readings=readings,
            air_temperature=state.air_temperature,
            relative_humidity=state.relative_humidity,
            vpd=state.vpd,
            co2=state.co2_ppm,
            substrate_moisture=state.substrate_moisture,
            power_w=result.power_w,
            transpiration_g_h=result.transpiration_g_h,
            air_changes_per_hour=result.air_changes_per_hour,
            condensation_g=result.condensation_g,
        )


# ── Anbindung an die Plattform ──────────────────────────────────────────────────


@dataclass(slots=True)
class Provisioned:
    """Was für ein Szenario in der Datenbank angelegt wurde."""

    grow_id: str
    zone_id: str
    sensor_ids: dict[str, str]
    device_ids: list[str]


async def provision(
    session: AsyncSession,
    scenario: Scenario,
    grow_number: int = 9000,
    started_at: date | None = None,
) -> Provisioned:
    """Legt Grow, Zone, Sensoren und Geräte für ein Szenario an.

    Idempotent: ein zweiter Aufruf benutzt den vorhandenen Grow weiter.

    `started_at` muss zum Zeitraum des Laufs passen. Ohne diese Angabe bekäme der Grow
    das heutige Datum, während die Messwerte am virtuellen Startzeitpunkt des Szenarios
    liegen — und eine Abfrage über den "ganzen Grow" (Spec §24) fande nichts, obwohl
    Tausende Werte in der Datenbank stehen.
    """
    grow = await session.scalar(select(Grow).where(Grow.number == grow_number))
    if grow is not None and started_at is not None and grow.started_at > started_at:
        # Ein vorhandener Grow wird mitgezogen, wenn der Lauf weiter zurückreicht:
        # sonst bleiben die neuen Messwerte ausserhalb seiner Laufzeit.
        grow.started_at = started_at
    if grow is None:
        grow = Grow(
            number=grow_number,
            name=f"Simulation: {scenario.name}",
            status=GrowStatus.ACTIVE,
            started_at=started_at or datetime.now(UTC).date(),
            notes=scenario.description or scenario.question,
        )
        session.add(grow)
        await session.flush()

    zone = await session.scalar(select(Zone).where(Zone.grow_id == grow.id, Zone.key == "canopy"))
    if zone is None:
        zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
        session.add(zone)
        await session.flush()

    node = await session.get(Node, "node-sim")
    if node is None:
        node = Node(id="node-sim", name="Simulations-Node", location="Canopy")
        session.add(node)
        await session.flush()

    sensor_ids: dict[str, str] = {}
    for quantity in scenario.sensors:
        display_name, unit = SENSOR_UNITS.get(quantity, (quantity, ""))
        if await session.get(SensorType, quantity) is None:
            session.add(SensorType(id=quantity, name=display_name, unit=unit))
            await session.flush()
        sensor = await session.scalar(
            select(Sensor).where(Sensor.grow_id == grow.id, Sensor.sensor_type_id == quantity)
        )
        if sensor is None:
            sensor = Sensor(
                grow_id=grow.id,
                zone_id=zone.id,
                node_id=node.id,
                sensor_type_id=quantity,
                name=f"Canopy {display_name}",
                external_key=quantity,
            )
            session.add(sensor)
            await session.flush()
        sensor_ids[quantity] = sensor.id

    device_ids: list[str] = []
    for device_id, definition in scenario.devices.items():
        device = await session.get(Device, device_id)
        if device is None:
            device = Device(
                id=device_id,
                grow_id=grow.id,
                zone_id=zone.id,
                node_id=node.id,
                name=device_id.replace("-", " ").title(),
                type=definition.kind,
                driver_type="simulation",
                driver_config={
                    "rated_power_w": definition.power_w,
                    "dimming": True,
                },
                control_mode=ControlMode.PERCENT,
                rated_power_w=definition.power_w or None,
            )
            session.add(device)
            await session.flush()
            session.add(DeviceStateRow(device_id=device.id))
        device_ids.append(device_id)

    await session.flush()
    return Provisioned(
        grow_id=grow.id,
        zone_id=zone.id,
        sensor_ids=sensor_ids,
        device_ids=device_ids,
    )


def build_drivers(
    scenario: Scenario, registry: DriverRegistry, clock: Clock
) -> dict[str, DeviceDriver]:
    """Erzeugt für jedes Gerät des Szenarios einen Simulationstreiber."""
    return {
        device_id: registry.create(
            "simulation",
            device_id=device_id,
            config={"rated_power_w": definition.power_w, "dimming": True},
            clock=clock,
        )
        for device_id, definition in scenario.devices.items()
    }


async def ingest_run(
    session: AsyncSession,
    clock: Clock,
    events: EventBus,
    provisioned: Provisioned,
    samples: Sequence[Sample],
    batch_size: int = 2000,
) -> int:
    """Schreibt die Abtastpunkte eines Laufs über den normalen Ingest-Pfad."""
    service = IngestService(session=session, clock=clock, events=events)
    written = 0
    batch: list[MeasurementIn] = []

    for sample in samples:
        for quantity, value in sample.readings.items():
            sensor_id = provisioned.sensor_ids.get(quantity)
            if sensor_id is None:
                continue
            batch.append(MeasurementIn(sensor_id=sensor_id, timestamp=sample.at, value=value))
        if len(batch) >= batch_size:
            result = await service.ingest(batch)
            written += result.accepted
            batch.clear()

    if batch:
        result = await service.ingest(batch)
        written += result.accepted

    log.info("Simulationsdaten geschrieben", extra={"measurements": written})
    return written


def _feedback(state: BoxState) -> dict[str, float]:
    """Messwerte, auf die eine rückgekoppelte Vorgabe reagieren kann.

    Bewusst der **Zustand der Box** und nicht der Sensorwert mit Rauschen: hier wird
    der Regler geprüft, nicht die Sensorik. Rauschen und Kalibrierung sind eigene
    Fragen und würden das Ergebnis vermischen.
    """
    return {
        "air_temperature": state.air_temperature,
        "relative_humidity": state.relative_humidity,
        "vpd": state.vpd,
        "co2": state.co2_ppm,
        "substrate_moisture": state.substrate_moisture,
    }


def _quantity_of(sample: Sample, quantity: str) -> float | None:
    """Eine Größe aus einer Probe holen.

    Erst die Felder des Modellzustands, dann die Sensorwerte: `air_temperature` ist der
    Zustand der Box, `temperature` der daraus gelesene Sensorwert. Für die Bewertung
    eines Reglers ist der Zustand richtig — der Sensor trägt Rauschen und
    Kalibrierung, und das sind eigene Fragen.
    """
    direct = getattr(sample, quantity, None)
    if isinstance(direct, int | float):
        return float(direct)
    value = sample.readings.get(quantity)
    return float(value) if isinstance(value, int | float) else None
