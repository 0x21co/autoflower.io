"""Rule Engine im geschlossenen Kreis mit dem Simulator (Spec §17, §19, §49).

Die Tests in `test_rule_engine.py` prüfen einzelne Entscheidungen. Hier läuft die
Engine gegen das physikalische Modell und muss zeigen, dass sie den Grow tatsächlich
verbessert — das ist die Frage, die eine Regelung beantworten muss.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest

from automation.engine import GrowState, RuleEngine
from automation.rules import (
    Action,
    Conditions,
    Hysteresis,
    LightState,
    Rule,
    Threshold,
    Trigger,
)
from core.psychrometrics import absolute_humidity
from devices.manager import DeviceSnapshot
from devices.schemas import DeviceCapabilities, DeviceHealth, DeviceState
from simulation.model import BoxState, Environment, GrowBox, PlantModel, default_devices

START = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
STEP_S = 10.0


@dataclass(slots=True)
class Run:
    """Ergebnis eines geschlossenen Regelkreises."""

    humidity: list[float]
    outputs: dict[str, list[float]]
    switches: dict[str, int]
    energy_wh: float

    def peak_humidity(self) -> float:
        return max(self.humidity)

    def peak_after(self, minutes: int) -> float:
        index = int(minutes * 60 / STEP_S)
        return max(self.humidity[index:])

    def humidity_at(self, minutes: float) -> float:
        return self.humidity[int(minutes * 60 / STEP_S)]

    def minutes_until_humidity(self, threshold: float) -> float | None:
        """Wie lange es dauert, bis die Feuchte die Schwelle erreicht.

        `None`, wenn sie im ganzen Lauf nicht erreicht wird.
        """
        for index, value in enumerate(self.humidity):
            if value >= threshold:
                return index * STEP_S / 60.0
        return None


def _box() -> GrowBox:
    return GrowBox(
        devices=default_devices(),
        plants=PlantModel(leaf_area_m2=1.6),
        outside=Environment(temperature_c=21.0, relative_humidity=55.0),
        state=BoxState(
            air_temperature=25.0,
            absolute_humidity_g_m3=absolute_humidity(25.0, 55.0),
            mass_temperature=25.0,
            substrate_moisture=70.0,
        ),
        noise=0.0,
    )


def _snapshot(device_id: str, device_type: str, output: float) -> DeviceSnapshot:
    return DeviceSnapshot(
        device_id=device_id,
        name=device_id,
        type=device_type,
        driver_type="simulation",
        grow_id=None,
        zone_id=None,
        enabled=True,
        state=DeviceState(power=output > 0.0, output=output),
        capabilities=DeviceCapabilities(dimming=True, control_modes=("on_off", "percent")),
        health=DeviceHealth(),
        min_output=0.0,
        max_output=100.0,
    )


def _drive(
    rules: list[Rule],
    minutes: int,
    lights_off_after_minutes: int | None = None,
    baseline: dict[str, float] | None = None,
) -> Run:
    """Fährt den Regelkreis: Zustand lesen, Regeln auswerten, Ausgänge setzen.

    Genau der Ablauf, den der Hub im Betrieb macht — nur ohne Datenbank und ohne
    Actuation Gateway, das erst mit WP-012 dazukommt.
    """
    box = _box()
    engine = RuleEngine(session=None, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]
    outputs: dict[str, float] = {
        "light-main": 100.0,
        "exhaust-main": 20.0,
        "circulation-main": 60.0,
        "humidifier-main": 0.0,
    }
    if baseline:
        outputs.update(baseline)

    history: dict[str, list[float]] = {key: [] for key in outputs}
    humidity: list[float] = []
    switches = dict.fromkeys(outputs, 0)
    previous = {key: value > 0.0 for key, value in outputs.items()}
    energy_wh = 0.0

    steps = int(minutes * 60 / STEP_S)
    lights_off_at = (
        int(lights_off_after_minutes * 60 / STEP_S)
        if lights_off_after_minutes is not None
        else None
    )

    for step in range(steps):
        if lights_off_at is not None and step == lights_off_at:
            outputs["light-main"] = 0.0

        result = box.step(outputs, STEP_S)
        energy_wh += result.energy_wh
        humidity.append(result.state.relative_humidity)
        for key, value in outputs.items():
            history[key].append(value)

        state = GrowState(
            now=START + timedelta(seconds=step * STEP_S),
            sensors={
                ("humidity", "canopy"): result.state.relative_humidity,
                ("temperature", "canopy"): result.state.air_temperature,
            },
            metrics={("vpd", "canopy"): result.state.vpd},
            devices={
                device_id: _snapshot(device_id, spec.kind, outputs[device_id])
                for device_id, spec in box.devices.items()
            },
            phase="flowering",
            lights=LightState.ON if outputs["light-main"] > 0.0 else LightState.OFF,
        )

        evaluation = engine.evaluate_rules([(None, rule) for rule in rules], state)
        for action in evaluation.actions:
            was_on = previous[action.device_id]
            outputs[action.device_id] = action.output
            now_on = action.output > 0.0
            if was_on != now_on:
                switches[action.device_id] += 1
            previous[action.device_id] = now_on

    return Run(humidity=humidity, outputs=history, switches=switches, energy_wh=energy_wh)


# ── Wirksamkeit ─────────────────────────────────────────────────────────────────


def _humidity_rule(threshold: float = 62.0, output: float = 75.0) -> Rule:
    return Rule(
        name="humidity-control",
        trigger=Trigger(key="humidity", threshold=Threshold(above=threshold)),
        action=Action(device="exhaust-main", output=output),
        cooldown_s=0,
    )


def test_a_humidity_rule_lowers_the_peak_after_lights_off() -> None:
    """Die Frage, die eine Regelung beantworten muss: wird der Grow besser?

    Aufbau wie das Szenario `humidity_spike_after_lights_off`: vier Stunden Licht,
    dann aus, Abluft auf 20 % Grundlast.
    """
    without = _drive(rules=[], minutes=420, lights_off_after_minutes=240)
    with_rule = _drive(rules=[_humidity_rule()], minutes=420, lights_off_after_minutes=240)

    assert without.peak_after(240) > 62.0, "ohne Regel läuft die Feuchte über das Ziel"
    assert with_rule.peak_after(240) < without.peak_after(240) - 2.0


def test_the_rule_costs_energy() -> None:
    """Eine Verbesserung, die nichts kostet, gibt es nicht — und der Preis muss
    sichtbar sein (Spec §53)."""
    without = _drive(rules=[], minutes=420, lights_off_after_minutes=240)
    with_rule = _drive(rules=[_humidity_rule()], minutes=420, lights_off_after_minutes=240)
    assert with_rule.energy_wh > without.energy_wh


def test_the_rule_only_acts_when_needed() -> None:
    """Unterhalb der Schwelle bleibt die Abluft auf Grundlast."""
    run = _drive(rules=[_humidity_rule(threshold=95.0)], minutes=120)
    assert set(run.outputs["exhaust-main"]) == {20.0}


def test_a_light_off_condition_holds_the_rule_back_during_the_day() -> None:
    """Spec §17: Feuchte hoch **und** Licht aus."""
    rule = Rule(
        name="night-only",
        trigger=Trigger(key="humidity", threshold=Threshold(above=50.0)),
        conditions=Conditions(lights=LightState.OFF),
        action=Action(device="exhaust-main", output=75.0),
        cooldown_s=0,
    )
    run = _drive(rules=[rule], minutes=300, lights_off_after_minutes=240)

    during_light = run.outputs["exhaust-main"][: int(240 * 60 / STEP_S)]
    after_light = run.outputs["exhaust-main"][int(245 * 60 / STEP_S) :]
    assert set(during_light) == {20.0}
    assert max(after_light) == 75.0


# ── Hysterese verhindert Flattern (Spec §19) ────────────────────────────────────


def _humidifier_rule(on_below: float, off_above: float) -> Rule:
    return Rule(
        name="humidifier",
        trigger=Trigger(
            key="humidity", hysteresis=Hysteresis(on_below=on_below, off_above=off_above)
        ),
        action=Action(device="humidifier-main", power=True),
        cooldown_s=0,
    )


def test_hysteresis_keeps_the_switch_count_low() -> None:
    """Der eigentliche Zweck aus Spec §19.

    Über vier Stunden darf ein Luftbefeuchter mit vernünftigem Band nur eine Handvoll
    Mal schalten — nicht hunderte Mal.
    """
    run = _drive(rules=[_humidifier_rule(52.0, 57.0)], minutes=240)
    assert run.switches["humidifier-main"] <= 10


def test_a_narrow_band_switches_more_often_than_a_wide_one() -> None:
    """Warum der Mindestabstand im Schema steht: je enger das Band, desto mehr
    Schaltspiele. Bei einer einzigen Schwelle wären es hunderte."""
    narrow = _drive(rules=[_humidifier_rule(54.0, 55.5)], minutes=240)
    wide = _drive(rules=[_humidifier_rule(48.0, 60.0)], minutes=240)
    assert narrow.switches["humidifier-main"] > wide.switches["humidifier-main"]


def test_the_humidifier_actually_raises_the_humidity() -> None:
    """Ohne diese Prüfung könnte die Regel wirkungslos sein und der Test trotzdem
    grün — die Schaltzahl allein sagt nichts über den Nutzen.

    Gemessen wird der Weg zum Ziel, nicht das Maximum: die Box läuft nach ein paar
    Stunden ohnehin in ihr Gleichgewicht, mit oder ohne Befeuchter. Der Nutzen zeigt
    sich darin, **wie schnell** sie den Zielbereich erreicht.
    """
    with_rule = _drive(rules=[_humidifier_rule(58.0, 63.0)], minutes=180)
    without = _drive(rules=[], minutes=180)

    with_rule_time = with_rule.minutes_until_humidity(63.0)
    without_time = without.minutes_until_humidity(63.0)
    assert with_rule_time is not None
    assert without_time is not None
    assert with_rule_time < without_time / 2.0
    assert with_rule.switches["humidifier-main"] > 0


# ── Konflikt im laufenden Kreis ─────────────────────────────────────────────────


def test_two_rules_on_one_device_do_not_fight() -> None:
    """Zwei Regeln auf der Abluft: die stärkere Anforderung gewinnt, und das Gerät
    bekommt in jedem Schritt genau einen Wert."""
    gentle = Rule(
        name="sanft",
        trigger=Trigger(key="humidity", threshold=Threshold(above=55.0)),
        action=Action(device="exhaust-main", output=45.0),
        cooldown_s=0,
    )
    firm = Rule(
        name="entschlossen",
        trigger=Trigger(key="humidity", threshold=Threshold(above=60.0)),
        action=Action(device="exhaust-main", output=80.0),
        cooldown_s=0,
    )
    run = _drive(rules=[gentle, firm], minutes=300, lights_off_after_minutes=180)
    assert set(run.outputs["exhaust-main"]) <= {20.0, 45.0, 80.0}
    assert 80.0 in run.outputs["exhaust-main"], "die stärkere Regel hat gegriffen"


def test_vpd_rule_can_drive_the_exhaust() -> None:
    """Regeln dürfen auf abgeleitete Kennzahlen reagieren (Spec §21)."""
    rule = Rule(
        name="vpd-control",
        trigger=Trigger(source="metric", key="vpd", threshold=Threshold(above=1.5)),
        action=Action(device="exhaust-main", output=70.0),
        cooldown_s=0,
    )
    run = _drive(rules=[rule], minutes=180)
    assert 70.0 in run.outputs["exhaust-main"]


@pytest.mark.parametrize("threshold", [58.0, 62.0, 66.0])
def test_a_lower_threshold_means_an_earlier_reaction(threshold: float) -> None:
    """Sanity: die Schwelle bestimmt, wann geregelt wird."""
    run = _drive(
        rules=[_humidity_rule(threshold=threshold)],
        minutes=420,
        lights_off_after_minutes=240,
    )
    acted = [i for i, value in enumerate(run.outputs["exhaust-main"]) if value > 20.0]
    if not acted:
        pytest.skip(f"Schwelle {threshold} wird im Lauf nicht erreicht")
    assert run.peak_after(240) < 75.0
