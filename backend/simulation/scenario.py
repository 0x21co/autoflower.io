"""Szenariodefinition (Spec §49).

Ein Szenario beschreibt einen Simulationslauf: Startbedingungen, Aussenklima, Geräte,
Lichtplan, Gerätevorgaben und Dauer. Es liegt als YAML in `simulations/scenarios/`,
damit ein Fall wie "RH-Spike nach Lights-Off" ohne Codeänderung reproduzierbar ist
und im Repository nachvollziehbar bleibt.

Vorgaben für Geräte sind bewusst einfach: konstanter Wert, Zeitplan oder an den
Lichtplan gekoppelt. Regelbasierte Steuerung übernimmt ab WP-010 die Rule Engine —
der Simulator soll sie testen, nicht ersetzen.
"""

from __future__ import annotations

from datetime import time
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from automation.pid import PidConfig, PidState
from automation.pid import step as pid_step
from simulation.model import (
    BoxGeometry,
    BoxState,
    DeviceSpec,
    Environment,
    GrowBox,
    PlantModel,
)


class LightSchedule(BaseModel):
    """Lichtplan (Spec §12).

    Zur Namenswahl: YAML 1.1 liest unquotierte `on:` und `off:` als Booleans `True`
    und `False` — die Schlüssel heissen dann nicht "on", sondern sind Wahrheitswerte.
    Deshalb heissen die Felder `lights_on`/`lights_off`, und der Validator unten nimmt
    zusätzlich die Boolean-Schlüssel an. Ein Szenario darf also `on: "07:00"`
    schreiben, ohne in die Falle zu laufen.
    """

    model_config = ConfigDict(extra="forbid")

    lights_on: time = time(7, 0)
    lights_off: time = time(19, 0)
    output: float = Field(default=100.0, ge=0.0, le=100.0)
    ramp_minutes: int = Field(default=0, ge=0)
    """Sanftes Auf- und Abdimmen. 0 heisst harter Schaltvorgang."""

    @model_validator(mode="before")
    @classmethod
    def _accept_yaml_booleans(cls, data: Any) -> Any:
        """Nimmt die von YAML 1.1 erzeugten Boolean-Schlüssel an."""
        if not isinstance(data, dict):
            return data
        mapped = dict(data)
        for key, target in (
            (True, "lights_on"),
            (False, "lights_off"),
            ("on", "lights_on"),
            ("off", "lights_off"),
        ):
            if key in mapped:
                mapped[target] = mapped.pop(key)
        return mapped

    def output_at(self, seconds_of_day: float) -> float:
        """Lichtausgang in Prozent zu einer Tageszeit."""
        on_s = self.lights_on.hour * 3600 + self.lights_on.minute * 60
        off_s = self.lights_off.hour * 3600 + self.lights_off.minute * 60
        ramp_s = self.ramp_minutes * 60

        # Lichtphase über Mitternacht: "on 18:00, off 12:00" ist ein gültiger Plan.
        if off_s <= on_s:
            lit = seconds_of_day >= on_s or seconds_of_day < off_s
            since_on = (seconds_of_day - on_s) % 86_400
            until_off = (off_s - seconds_of_day) % 86_400
        else:
            lit = on_s <= seconds_of_day < off_s
            since_on = seconds_of_day - on_s
            until_off = off_s - seconds_of_day

        if not lit:
            return 0.0
        if ramp_s <= 0:
            return self.output
        factor = min(1.0, max(0.0, min(since_on, until_off) / ramp_s))
        return self.output * factor


class DeviceSetpoint(BaseModel):
    """Vorgabe für ein Gerät im Szenario."""

    model_config = ConfigDict(extra="forbid")

    mode: Literal["constant", "light", "inverse_light", "schedule", "hysteresis", "pid"] = (
        "constant"
    )
    output: float = Field(default=0.0, ge=0.0, le=100.0)
    """Wert für `constant`, Maximalwert für `light`/`inverse_light`, Einschaltwert
    für `hysteresis`."""

    schedule: dict[str, float] = Field(default_factory=dict)
    """Für `mode: schedule` — Tageszeit `"HH:MM"` auf Ausgang. Gilt bis zum
    nächsten Eintrag."""

    # ── Rückgekoppelte Vorgaben ───────────────────────────────────────────────
    #
    # `hysteresis` und `pid` sind die beiden Formen, die auf eine **Messgröße**
    # reagieren statt auf die Uhr. Damit lässt sich die Frage aus Spec §20
    # beantworten: hält ein stetiger Regler die Größe näher am Ziel als eine
    # Schwellwertregel? Ohne diese Modi war der Vergleich im Simulator gar nicht
    # ausdrückbar.
    #
    # Der Zielwert steht hier im Szenario und nicht in einer Phase: ein Szenario ist
    # ein Prüfstand für den Regler, kein Grow. Im Betrieb kommt er aus der Phase
    # (Spec §12), siehe `automation/engine.py`.

    quantity: str | None = None
    """Welche Messgröße zurückgekoppelt wird, z. B. `air_temperature`."""

    target: float | None = None
    """Zielwert für `pid`."""

    pid: PidConfig | None = None

    on_above: float | None = None
    """Für `hysteresis`: einschalten, wenn der Messwert darüber liegt."""

    off_below: float | None = None
    """Für `hysteresis`: ausschalten, wenn der Messwert darunter liegt."""

    @model_validator(mode="after")
    def _mode_has_what_it_needs(self) -> Self:
        if self.mode == "schedule" and not self.schedule:
            raise ValueError("mode 'schedule' braucht Eintraege")
        if self.mode in {"hysteresis", "pid"} and self.quantity is None:
            raise ValueError(f"mode '{self.mode}' braucht eine quantity")
        if self.mode == "pid" and (self.pid is None or self.target is None):
            raise ValueError("mode 'pid' braucht pid und target")
        if self.mode == "hysteresis":
            if self.on_above is None or self.off_below is None:
                raise ValueError("mode 'hysteresis' braucht on_above und off_below")
            if self.off_below >= self.on_above:
                raise ValueError(
                    "off_below muss unter on_above liegen — sonst ist es eine einzige "
                    "Schwelle, und das Geraet flattert (Spec §19)"
                )
            if self.output <= 0.0:
                raise ValueError("mode 'hysteresis' braucht output > 0 als Einschaltwert")
        return self

    def output_at(self, seconds_of_day: float, light_output: float) -> float:
        """Vorgabe ohne Rückkopplung. Für `hysteresis` und `pid` nicht zuständig —
        die brauchen einen Messwert und laufen über `ControllerBank`."""
        match self.mode:
            case "constant":
                return self.output
            case "light":
                return self.output * light_output / 100.0
            case "inverse_light":
                return self.output * (1.0 - light_output / 100.0)
            case "schedule":
                return self._from_schedule(seconds_of_day)
            case "hysteresis" | "pid":
                raise AssertionError(
                    f"mode '{self.mode}' braucht einen Messwert — ueber ControllerBank laufen"
                )

    def _from_schedule(self, seconds_of_day: float) -> float:
        entries = sorted(
            (
                (int(key.split(":")[0]) * 3600 + int(key.split(":")[1]) * 60, value)
                for key, value in self.schedule.items()
            ),
            key=lambda item: item[0],
        )
        # Vor dem ersten Eintrag gilt der letzte des Vortags — der Plan ist zyklisch.
        current = entries[-1][1]
        for start, value in entries:
            if seconds_of_day >= start:
                current = value
        return current


class Evaluation(BaseModel):
    """Wie ein Lauf zu bewerten ist (Spec §42, §43).

    Ohne diesen Block vergleicht der Runner nur Spitzenwerte und Mittel. Für die Frage
    aus Spec §20 — hält ein Regler die Größe näher am Ziel? — braucht es die
    **Regelabweichung**, und dafür muss das Szenario sagen, welche Größe, welches
    Ziel und welches Fenster gemeint sind.

    Das Fenster ist wesentlich: die ersten Minuten nach Lights-On und die letzten vor
    Lights-Off sind Störungen, keine Regelgüte. Wer sie mitzählt, misst die Größe
    der Störung statt die Antwort darauf — und beide Regelungsarten würden gleich
    schlecht aussehen.
    """

    model_config = ConfigDict(extra="forbid")

    quantity: str = Field(min_length=1)
    target: float

    from_hour: float = Field(default=0.0, ge=0.0, lt=24.0)
    to_hour: float = Field(default=24.0, gt=0.0, le=24.0)
    """Tageszeitfenster. Ein Fenster über Mitternacht ist nicht vorgesehen — dafür
    gibt es bisher keinen Anlass, und eine ungenutzte Sonderbehandlung wäre eine
    Fehlerquelle."""

    label: str | None = None
    """Beschriftung in der Ausgabe. Ohne Angabe aus Größe und Ziel gebildet."""

    @model_validator(mode="after")
    def _window_is_usable(self) -> Self:
        if self.from_hour >= self.to_hour:
            raise ValueError("from_hour muss vor to_hour liegen")
        return self

    def describe(self) -> str:
        return self.label or f"Abweichung {self.quantity} von {self.target:g}"

    def covers(self, seconds_of_day: float) -> bool:
        return self.from_hour * 3600 <= seconds_of_day < self.to_hour * 3600


class DeviceDefinition(BaseModel):
    """Ein Gerät im Szenario, mit physikalischer Wirkung und Vorgabe."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    heat_w: float = 0.0
    airflow_m3_h: float = 0.0
    mixing: float = 0.0
    humidify_g_h: float = 0.0
    co2_g_h: float = 0.0
    water_ml_h: float = 0.0
    power_w: float = 0.0
    light_fraction: float = 0.0
    setpoint: DeviceSetpoint = Field(default_factory=DeviceSetpoint)

    def to_spec(self) -> DeviceSpec:
        return DeviceSpec(
            kind=self.kind,
            heat_w=self.heat_w,
            airflow_m3_h=self.airflow_m3_h,
            mixing=self.mixing,
            humidify_g_h=self.humidify_g_h,
            co2_g_h=self.co2_g_h,
            water_ml_h=self.water_ml_h,
            power_w=self.power_w,
            light_fraction=self.light_fraction,
        )


class BoxDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    width_m: float = 0.6
    depth_m: float = 0.6
    height_m: float = 1.8
    thermal_mass_kg: float = 25.0
    envelope_conductance: float = 3.5
    mass_coupling: float = 12.0
    substrate_capacity_ml: float = 8000.0

    def to_geometry(self) -> BoxGeometry:
        return BoxGeometry(
            width_m=self.width_m,
            depth_m=self.depth_m,
            height_m=self.height_m,
            thermal_mass_kg=self.thermal_mass_kg,
            envelope_conductance=self.envelope_conductance,
            mass_coupling=self.mass_coupling,
            substrate_capacity_ml=self.substrate_capacity_ml,
        )


class PlantDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    leaf_area_m2: float = 0.8
    stomatal_conductance: float = 0.006
    night_factor: float = 0.15
    co2_uptake_max: float = 0.9
    respiration: float = 0.08

    def to_model(self) -> PlantModel:
        return PlantModel(
            leaf_area_m2=self.leaf_area_m2,
            stomatal_conductance=self.stomatal_conductance,
            night_factor=self.night_factor,
            co2_uptake_max=self.co2_uptake_max,
            respiration=self.respiration,
        )


class OutsideDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    temperature_c: float = 21.0
    relative_humidity: float = 45.0
    co2_ppm: float = 420.0

    def to_environment(self) -> Environment:
        return Environment(
            temperature_c=self.temperature_c,
            relative_humidity=self.relative_humidity,
            co2_ppm=self.co2_ppm,
        )


class StartDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    air_temperature: float = 22.0
    relative_humidity: float = 55.0
    co2_ppm: float = 420.0
    substrate_moisture: float = 60.0
    water_temperature: float = 20.0
    time_of_day: time = time(6, 0)

    def to_state(self) -> BoxState:
        from core.psychrometrics import absolute_humidity

        return BoxState(
            air_temperature=self.air_temperature,
            absolute_humidity_g_m3=absolute_humidity(self.air_temperature, self.relative_humidity),
            co2_ppm=self.co2_ppm,
            mass_temperature=self.air_temperature,
            substrate_moisture=self.substrate_moisture,
            water_temperature=self.water_temperature,
        )


class Scenario(BaseModel):
    """Ein vollständiger Simulationslauf."""

    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    question: str = ""
    """Was der Lauf zeigen soll — dieselbe Idee wie beim Experiment in Spec §43."""

    duration_hours: float = Field(default=24.0, gt=0.0)
    step_seconds: float = Field(default=10.0, gt=0.0)
    seed: int = 42
    noise: float = Field(default=1.0, ge=0.0)

    box: BoxDefinition = Field(default_factory=BoxDefinition)
    plants: PlantDefinition = Field(default_factory=PlantDefinition)
    outside: OutsideDefinition = Field(default_factory=OutsideDefinition)
    start: StartDefinition = Field(default_factory=StartDefinition)
    light: LightSchedule = Field(default_factory=LightSchedule)
    devices: dict[str, DeviceDefinition] = Field(default_factory=dict)

    evaluate: Evaluation | None = None
    """Wie der Lauf zu bewerten ist (Spec §42). Zwei Szenarien, die verglichen werden
    sollen, müssen denselben Block tragen — sonst vergleicht die Ausgabe zwei
    verschiedene Fragen."""

    sensors: list[str] = Field(
        default_factory=lambda: [
            "temperature",
            "humidity",
            "co2",
            "vpd",
            "leaf_temperature",
            "substrate_moisture",
        ]
    )
    """Welche Größen als Messwerte erzeugt werden."""

    @property
    def steps(self) -> int:
        return int(self.duration_hours * 3600 / self.step_seconds)

    def build_box(self) -> GrowBox:
        return GrowBox(
            devices={
                device_id: definition.to_spec() for device_id, definition in self.devices.items()
            },
            geometry=self.box.to_geometry(),
            plants=self.plants.to_model(),
            outside=self.outside.to_environment(),
            state=self.start.to_state(),
            seed=self.seed,
            noise=self.noise,
        )

    def outputs_at(self, seconds_of_day: float) -> dict[str, float]:
        """Geräteausgänge zu einer Tageszeit, ohne Rückkopplung.

        Geräte mit `light_fraction > 0` folgen dem Lichtplan, sofern sie keine eigene
        Vorgabe haben — sonst müsste jeder Lichtplan doppelt gepflegt werden.

        Szenarien mit `mode: hysteresis` oder `mode: pid` brauchen einen Messwert und
        laufen über `ControllerBank.outputs()`.
        """
        light_output = self.light.output_at(seconds_of_day)
        outputs: dict[str, float] = {}
        for device_id, definition in self.devices.items():
            if (
                definition.light_fraction > 0.0
                and definition.setpoint.mode == "constant"
                and definition.setpoint.output == 0.0
            ):
                outputs[device_id] = light_output
            else:
                outputs[device_id] = definition.setpoint.output_at(seconds_of_day, light_output)
        return outputs

    @property
    def has_feedback(self) -> bool:
        return any(
            definition.setpoint.mode in {"hysteresis", "pid"}
            for definition in self.devices.values()
        )


class ControllerBank:
    """Führt die rückgekoppelten Vorgaben eines Szenarios über die Zeit.

    Eigene Klasse, weil diese Modi **Zustand** haben: der PID-Regler seinen Integrator,
    die Hysterese ihren Schaltzustand. `Scenario` selbst bleibt damit unveränderlich
    und wiederverwendbar — dasselbe Szenario lässt sich zweimal fahren, ohne dass der
    erste Lauf den zweiten beeinflusst.

    Gerechnet wird mit **`automation.pid.step`**, nicht mit einer Kopie: ein
    Simulationsergebnis, das eine andere Rechnung benutzt als der Betrieb, sagt nichts
    über den Betrieb aus (Spec §49).
    """

    def __init__(self, scenario: Scenario) -> None:
        self._scenario = scenario
        self._pid: dict[str, PidState] = {}
        self._on: dict[str, bool] = {}
        self._last: dict[str, float] = {}

    def outputs(
        self,
        seconds_of_day: float,
        measurements: dict[str, float],
        dt_s: float,
        applied: dict[str, float] | None = None,
    ) -> dict[str, float]:
        """Vorgaben für einen Zeitschritt.

        `applied` sind die Ausgänge, die die Geräte im vorigen Schritt wirklich
        erreicht haben. Sie gehen als Anti-Windup-Rückmeldung in den Regler — ein
        Gerät mit `max_output` unter dem Wunsch würde den Integrator sonst
        aufladen.
        """
        light_output = self._scenario.light.output_at(seconds_of_day)
        outputs: dict[str, float] = {}
        for device_id, definition in self._scenario.devices.items():
            setpoint = definition.setpoint
            if setpoint.mode == "pid":
                outputs[device_id] = self._pid_output(
                    device_id,
                    setpoint,
                    measurements,
                    dt_s,
                    (applied or {}).get(device_id),
                )
            elif setpoint.mode == "hysteresis":
                outputs[device_id] = self._hysteresis_output(device_id, setpoint, measurements)
            elif (
                definition.light_fraction > 0.0
                and setpoint.mode == "constant"
                and setpoint.output == 0.0
            ):
                outputs[device_id] = light_output
            else:
                outputs[device_id] = setpoint.output_at(seconds_of_day, light_output)
        return outputs

    def _pid_output(
        self,
        device_id: str,
        setpoint: DeviceSetpoint,
        measurements: dict[str, float],
        dt_s: float,
        applied: float | None = None,
    ) -> float:
        assert setpoint.pid is not None and setpoint.quantity is not None
        assert setpoint.target is not None
        value = measurements.get(setpoint.quantity)
        if value is None:
            return self._last.get(device_id, setpoint.pid.minimum)

        result = pid_step(
            setpoint.pid,
            self._pid.get(device_id, PidState()),
            measurement=value,
            target=setpoint.target,
            dt_s=dt_s,
            applied=applied,
        )
        self._pid[device_id] = result.state
        if result.output is not None:
            self._last[device_id] = result.output
        # Hält der Regler (Sample-Intervall, Totzone), bleibt der Ausgang stehen —
        # genauso wie im Betrieb, wo kein Vorschlag entsteht.
        return self._last.get(device_id, setpoint.pid.minimum)

    def _hysteresis_output(
        self, device_id: str, setpoint: DeviceSetpoint, measurements: dict[str, float]
    ) -> float:
        assert setpoint.quantity is not None
        assert setpoint.on_above is not None and setpoint.off_below is not None
        value = measurements.get(setpoint.quantity)
        if value is None:
            return self._last.get(device_id, 0.0)

        on = self._on.get(device_id, False)
        if value > setpoint.on_above:
            on = True
        elif value < setpoint.off_below:
            on = False
        self._on[device_id] = on
        output = setpoint.output if on else 0.0
        self._last[device_id] = output
        return output


def load_scenario(path: str | Path) -> Scenario:
    """Lädt ein Szenario aus einer YAML-Datei."""
    file = Path(path)
    data: Any = yaml.safe_load(file.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{file}: erwartet ein YAML-Objekt")
    return Scenario.model_validate(data)


def available_scenarios(directory: str | Path) -> list[Path]:
    return sorted(Path(directory).glob("*.yaml"))
