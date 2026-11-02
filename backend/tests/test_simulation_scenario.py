"""Szenariodefinition und Lichtplan (Spec §12, §49)."""

from __future__ import annotations

from datetime import time
from pathlib import Path

import pytest
import yaml

from automation.pid import Direction, PidConfig
from simulation.scenario import (
    ControllerBank,
    DeviceSetpoint,
    Evaluation,
    LightSchedule,
    Scenario,
    available_scenarios,
    load_scenario,
)

SCENARIO_DIR = Path("/simulations/scenarios")


def _seconds(hour: int, minute: int = 0) -> float:
    return hour * 3600 + minute * 60


# ── Lichtplan ───────────────────────────────────────────────────────────────────


def test_light_is_on_between_the_switching_points() -> None:
    schedule = LightSchedule(lights_on=time(7, 0), lights_off=time(19, 0), output=100.0)
    assert schedule.output_at(_seconds(12)) == 100.0
    assert schedule.output_at(_seconds(6, 59)) == 0.0
    assert schedule.output_at(_seconds(19, 1)) == 0.0


def test_light_output_can_be_below_full() -> None:
    schedule = LightSchedule(lights_on=time(7, 0), lights_off=time(19, 0), output=82.0)
    assert schedule.output_at(_seconds(12)) == 82.0


def test_ramp_dims_up_and_down() -> None:
    """Sanftes Anfahren, damit die Regelung keinen Sprung sieht (Spec §12)."""
    schedule = LightSchedule(
        lights_on=time(7, 0), lights_off=time(19, 0), output=100.0, ramp_minutes=20
    )
    assert schedule.output_at(_seconds(7, 0)) == pytest.approx(0.0)
    assert schedule.output_at(_seconds(7, 10)) == pytest.approx(50.0)
    assert schedule.output_at(_seconds(7, 20)) == pytest.approx(100.0)
    assert schedule.output_at(_seconds(18, 50)) == pytest.approx(50.0)
    assert schedule.output_at(_seconds(12, 0)) == pytest.approx(100.0)


def test_light_phase_may_cross_midnight() -> None:
    """ "18/6 ab 18 Uhr" ist ein gültiger Plan und darf nicht als leer gelten."""
    schedule = LightSchedule(lights_on=time(18, 0), lights_off=time(12, 0), output=100.0)
    assert schedule.output_at(_seconds(20)) == 100.0
    assert schedule.output_at(_seconds(2)) == 100.0
    assert schedule.output_at(_seconds(11, 59)) == 100.0
    assert schedule.output_at(_seconds(14)) == 0.0


def test_yaml_boolean_keys_are_accepted() -> None:
    """YAML 1.1 liest unquotiertes `on:` als `True` — das Schema fängt das ab."""
    schedule = LightSchedule.model_validate(
        yaml.safe_load("on: '07:00'\noff: '19:00'\noutput: 90.0")
    )
    assert schedule.lights_on == time(7, 0)
    assert schedule.lights_off == time(19, 0)
    assert schedule.output == 90.0


def test_explicit_field_names_also_work() -> None:
    schedule = LightSchedule.model_validate({"lights_on": "06:00", "lights_off": "00:00"})
    assert schedule.lights_on == time(6, 0)


# ── Gerätevorgaben ─────────────────────────────────────────────────────────────


def test_constant_setpoint() -> None:
    setpoint = DeviceSetpoint(mode="constant", output=45.0)
    assert setpoint.output_at(_seconds(3), light_output=0.0) == 45.0
    assert setpoint.output_at(_seconds(14), light_output=100.0) == 45.0


def test_light_coupled_setpoint() -> None:
    setpoint = DeviceSetpoint(mode="light", output=80.0)
    assert setpoint.output_at(_seconds(12), light_output=100.0) == 80.0
    assert setpoint.output_at(_seconds(2), light_output=0.0) == 0.0
    assert setpoint.output_at(_seconds(7), light_output=50.0) == 40.0


def test_inverse_light_setpoint() -> None:
    """Für Geräte, die nachts arbeiten — etwa ein Entfeuchter."""
    setpoint = DeviceSetpoint(mode="inverse_light", output=60.0)
    assert setpoint.output_at(_seconds(2), light_output=0.0) == 60.0
    assert setpoint.output_at(_seconds(12), light_output=100.0) == 0.0


def test_schedule_setpoint_holds_until_the_next_entry() -> None:
    setpoint = DeviceSetpoint(
        mode="schedule", schedule={"00:00": 20.0, "18:30": 75.0, "22:00": 20.0}
    )
    assert setpoint.output_at(_seconds(10), 0.0) == 20.0
    assert setpoint.output_at(_seconds(19), 0.0) == 75.0
    assert setpoint.output_at(_seconds(23), 0.0) == 20.0


def test_schedule_wraps_around_midnight() -> None:
    """Vor dem ersten Eintrag gilt der letzte des Vortags."""
    setpoint = DeviceSetpoint(mode="schedule", schedule={"08:00": 50.0, "20:00": 10.0})
    assert setpoint.output_at(_seconds(3), 0.0) == 10.0


def test_empty_schedule_is_refused() -> None:
    with pytest.raises(ValueError, match="schedule"):
        DeviceSetpoint(mode="schedule")


def test_output_above_one_hundred_percent_is_refused() -> None:
    with pytest.raises(ValueError, match="less than or equal to 100"):
        DeviceSetpoint(output=140.0)


# ── Szenario ────────────────────────────────────────────────────────────────────


def _scenario(**overrides: object) -> Scenario:
    data: dict[str, object] = {
        "name": "test",
        "duration_hours": 2.0,
        "step_seconds": 10.0,
        "devices": {
            "light-main": {
                "kind": "light",
                "heat_w": 190.0,
                "power_w": 200.0,
                "light_fraction": 1.0,
            },
            "exhaust-main": {
                "kind": "exhaust",
                "airflow_m3_h": 180.0,
                "setpoint": {"mode": "constant", "output": 40.0},
            },
        },
    }
    return Scenario.model_validate(data | overrides)


def test_step_count_follows_duration_and_step_size() -> None:
    assert _scenario(duration_hours=1.0, step_seconds=10.0).steps == 360


def test_a_light_device_follows_the_light_plan_without_its_own_setpoint() -> None:
    """Sonst müsste jeder Lichtplan doppelt gepflegt werden."""
    scenario = _scenario(light={"lights_on": "07:00", "lights_off": "19:00"})
    assert scenario.outputs_at(_seconds(12))["light-main"] == 100.0
    assert scenario.outputs_at(_seconds(3))["light-main"] == 0.0


def test_an_explicit_setpoint_beats_the_light_plan() -> None:
    scenario = _scenario(
        devices={
            "light-main": {
                "kind": "light",
                "light_fraction": 1.0,
                "setpoint": {"mode": "constant", "output": 60.0},
            }
        }
    )
    assert scenario.outputs_at(_seconds(3))["light-main"] == 60.0


def test_other_devices_use_their_setpoint() -> None:
    assert _scenario().outputs_at(_seconds(12))["exhaust-main"] == 40.0


def test_unknown_field_in_a_scenario_is_refused() -> None:
    """Ein Tippfehler in einer Szenariodatei soll auffallen, nicht ignoriert werden."""
    with pytest.raises(ValueError, match="duratoin_hours"):
        _scenario(duratoin_hours=5)


def test_zero_duration_is_refused() -> None:
    with pytest.raises(ValueError, match="greater than 0"):
        _scenario(duration_hours=0)


def test_scenario_builds_a_box_with_its_devices() -> None:
    box = _scenario().build_box()
    assert set(box.devices) == {"light-main", "exhaust-main"}
    assert box.devices["exhaust-main"].airflow_m3_h == 180.0


def test_start_conditions_become_the_initial_state() -> None:
    scenario = _scenario(start={"air_temperature": 26.0, "relative_humidity": 65.0})
    state = scenario.build_box().state
    assert state.air_temperature == 26.0
    assert state.relative_humidity == pytest.approx(65.0, rel=1e-6)


def test_seed_is_passed_to_the_box() -> None:
    assert _scenario(seed=99).build_box().noise >= 0.0


# ── Dateien im Repository ───────────────────────────────────────────────────────


@pytest.mark.skipif(not SCENARIO_DIR.exists(), reason="simulations/ nicht gemountet")
def test_all_bundled_scenarios_are_valid() -> None:
    """Eine kaputte Szenariodatei soll im Test auffallen, nicht beim Vorführen."""
    paths = available_scenarios(SCENARIO_DIR)
    assert paths, "keine Szenarien gefunden"
    for path in paths:
        scenario = load_scenario(path)
        assert scenario.name == path.stem
        assert scenario.devices, f"{path.name}: keine Geraete"
        assert scenario.sensors, f"{path.name}: keine Sensoren"


@pytest.mark.skipif(not SCENARIO_DIR.exists(), reason="simulations/ nicht gemountet")
def test_the_experiment_pair_differs_only_in_ventilation() -> None:
    """Spec §42: ein Vergleich sagt nur etwas aus, wenn alles andere gleich ist."""
    baseline = load_scenario(SCENARIO_DIR / "humidity_spike_after_lights_off.yaml")
    experiment = load_scenario(SCENARIO_DIR / "predictive_ventilation.yaml")

    assert baseline.seed == experiment.seed
    assert baseline.outside == experiment.outside
    assert baseline.plants == experiment.plants
    assert baseline.light == experiment.light
    assert baseline.start == experiment.start
    assert set(baseline.devices) == set(experiment.devices)
    assert baseline.devices["exhaust-main"].setpoint != experiment.devices["exhaust-main"].setpoint


def test_loading_a_non_object_yaml_fails_clearly(tmp_path: Path) -> None:
    path = tmp_path / "kaputt.yaml"
    path.write_text("- eine Liste\n", encoding="utf-8")
    with pytest.raises(ValueError, match="YAML-Objekt"):
        load_scenario(path)


# ── Rückgekoppelte Vorgaben (Spec §19, §20) ─────────────────────────────────────


def test_a_pid_setpoint_needs_quantity_and_target() -> None:
    """Ohne Zielwert gibt es keine Abweichung — und einen zu erfinden wäre falsch."""
    with pytest.raises(ValueError, match="pid und target"):
        DeviceSetpoint(
            mode="pid",
            quantity="air_temperature",
            pid=PidConfig(direction=Direction.INVERSE, kp=20.0),
        )


def test_a_feedback_setpoint_needs_a_quantity() -> None:
    with pytest.raises(ValueError, match="quantity"):
        DeviceSetpoint(mode="hysteresis", on_above=26.0, off_below=24.0, output=100.0)


def test_a_hysteresis_setpoint_with_one_threshold_is_refused() -> None:
    """Spec §19: `on_above` und `off_below` auf demselben Wert ist genau das
    Gegenbeispiel aus der Spec."""
    with pytest.raises(ValueError, match="einzige Schwelle"):
        DeviceSetpoint(
            mode="hysteresis",
            quantity="air_temperature",
            on_above=25.0,
            off_below=25.0,
            output=100.0,
        )


def test_a_feedback_setpoint_refuses_the_stateless_path() -> None:
    """`output_at` kennt keinen Messwert — ein stiller Rückfall auf 0 % wäre schlimmer
    als ein Fehler, weil die Regelung dann einfach nicht stattfindet."""
    setpoint = DeviceSetpoint(
        mode="pid",
        quantity="air_temperature",
        target=25.0,
        pid=PidConfig(direction=Direction.INVERSE, kp=20.0),
    )
    with pytest.raises(AssertionError, match="ControllerBank"):
        setpoint.output_at(_seconds(12), 100.0)


def test_the_controller_bank_drives_a_pid_setpoint() -> None:
    scenario = load_scenario(SCENARIO_DIR / "temperature_pid.yaml")
    bank = ControllerBank(scenario)
    # Erster Aufruf rechnet: ohne gespeicherten Zustand gilt das Sample-Intervall.
    outputs = bank.outputs(_seconds(12), {"air_temperature": 27.0}, 10.0)
    assert outputs["exhaust-main"] > 0.0, "zu warm muss die Abluft anheben"


def test_the_controller_bank_holds_the_output_between_samples() -> None:
    """Genau wie im Betrieb: hält der Regler, bleibt das Gerät stehen."""
    scenario = load_scenario(SCENARIO_DIR / "temperature_pid.yaml")
    bank = ControllerBank(scenario)
    first = bank.outputs(_seconds(12), {"air_temperature": 27.0}, 10.0)["exhaust-main"]
    second = bank.outputs(_seconds(12), {"air_temperature": 27.0}, 1.0)["exhaust-main"]
    assert second == first


def test_the_controller_bank_switches_a_hysteresis_setpoint() -> None:
    scenario = load_scenario(SCENARIO_DIR / "temperature_threshold.yaml")
    bank = ControllerBank(scenario)
    assert bank.outputs(_seconds(12), {"air_temperature": 26.5}, 10.0)["exhaust-main"] == 100.0
    # Zwischen den Schwellen bleibt es an — das ist der Sinn der Hysterese.
    assert bank.outputs(_seconds(12), {"air_temperature": 25.0}, 10.0)["exhaust-main"] == 100.0
    assert bank.outputs(_seconds(12), {"air_temperature": 23.5}, 10.0)["exhaust-main"] == 0.0
    assert bank.outputs(_seconds(12), {"air_temperature": 25.0}, 10.0)["exhaust-main"] == 0.0


def test_a_bank_starts_fresh_for_every_run() -> None:
    """Sonst beeinflusst der erste Lauf den zweiten, und ein Vergleich sagt nichts."""
    scenario = load_scenario(SCENARIO_DIR / "temperature_threshold.yaml")
    first = ControllerBank(scenario)
    first.outputs(_seconds(12), {"air_temperature": 26.5}, 10.0)
    second = ControllerBank(scenario)
    assert second.outputs(_seconds(12), {"air_temperature": 25.0}, 10.0)["exhaust-main"] == 0.0


def test_a_missing_measurement_keeps_the_last_output() -> None:
    """Kein Messwert heisst nicht „aus": ein Ausfall des Sensors darf die Abluft nicht
    abschalten, während es warm ist."""
    scenario = load_scenario(SCENARIO_DIR / "temperature_threshold.yaml")
    bank = ControllerBank(scenario)
    bank.outputs(_seconds(12), {"air_temperature": 26.5}, 10.0)
    assert bank.outputs(_seconds(12), {}, 10.0)["exhaust-main"] == 100.0


# ── Bewertung (Spec §42) ────────────────────────────────────────────────────────


def test_the_evaluation_window_excludes_the_transitions() -> None:
    scenario = load_scenario(SCENARIO_DIR / "temperature_pid.yaml")
    assert scenario.evaluate is not None
    assert not scenario.evaluate.covers(_seconds(7, 0)), "Lights-On ist eine Störung"
    assert scenario.evaluate.covers(_seconds(12, 0))
    assert not scenario.evaluate.covers(_seconds(19, 0)), "Lights-Off ist eine Störung"


def test_an_inverted_evaluation_window_is_refused() -> None:
    with pytest.raises(ValueError, match="from_hour"):
        Evaluation(quantity="air_temperature", target=25.0, from_hour=18.0, to_hour=7.0)


def test_the_controller_pair_differs_only_in_the_setpoint() -> None:
    """Spec §42, und die Voraussetzung dafür, dass der Vergleich in WP-011b etwas
    aussagt."""
    pid = load_scenario(SCENARIO_DIR / "temperature_pid.yaml")
    threshold = load_scenario(SCENARIO_DIR / "temperature_threshold.yaml")

    assert pid.seed == threshold.seed
    assert pid.noise == threshold.noise
    assert pid.outside == threshold.outside
    assert pid.plants == threshold.plants
    assert pid.box == threshold.box
    assert pid.light == threshold.light
    assert pid.start == threshold.start
    assert pid.evaluate == threshold.evaluate, "sonst vergleicht die Ausgabe zwei Fragen"
    assert set(pid.devices) == set(threshold.devices)
    differing = [
        device_id
        for device_id in pid.devices
        if pid.devices[device_id] != threshold.devices[device_id]
    ]
    assert differing == ["exhaust-main"]
