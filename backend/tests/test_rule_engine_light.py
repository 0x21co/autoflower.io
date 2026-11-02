"""Lichtplan in der Automationsengine (Spec §12, §20).

Die Rechnung selbst steht in `test_lighting.py`. Hier geht es um die Einbindung: dass
der Plan aus der Phase kommt, dass ein Trigger ohne Messwert funktioniert, und dass ein
fehlender oder kaputter Plan nicht still zu „kein Licht" wird.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from zoneinfo import ZoneInfo

from automation.engine import EvaluationResult, GrowState, RuleEngine, Skip
from automation.lighting import LightSchedule
from automation.rules import (
    Action,
    Conditions,
    Constraints,
    LightAction,
    LightState,
    Rule,
    Source,
    Trigger,
)
from devices.manager import DeviceSnapshot
from devices.schemas import DeviceCapabilities, DeviceHealth, DeviceState, HealthStatus

PLAN = {"on": "06:00", "off": "00:00", "ramp_min": 20}


def _snapshot(
    output: float = 0.0, min_output: float = 0.0, max_output: float = 100.0
) -> DeviceSnapshot:
    return DeviceSnapshot(
        device_id="light-main",
        name="Hauptlicht",
        type="light",
        driver_type="simulation",
        grow_id=None,
        zone_id=None,
        enabled=True,
        state=DeviceState(power=output > 0.0, output=output),
        capabilities=DeviceCapabilities(
            dimming=True, min_output=0.0, max_output=100.0, control_modes=("on_off", "percent")
        ),
        health=DeviceHealth(status=HealthStatus.OK),
        min_output=min_output,
        max_output=max_output,
        driver_error=None,
    )


def _state(
    hour: int = 12,
    minute: int = 0,
    plan: dict[str, object] | None = PLAN,
    output: float = 0.0,
    min_output: float = 0.0,
    max_output: float = 100.0,
    phase: str | None = "vegetative",
    error: str | None = None,
) -> GrowState:
    return GrowState(
        now=datetime(2026, 8, 1, hour, minute, tzinfo=UTC),
        devices={"light-main": _snapshot(output, min_output, max_output)},
        phase=phase,
        lights=LightState.OFF,
        light_schedule=LightSchedule.model_validate(plan) if plan else None,
        light_schedule_error=error,
    )


def _rule(**overrides: object) -> Rule:
    base: dict[str, object] = {
        "name": "lichtplan",
        "trigger": Trigger(source=Source.CLOCK, continuous=True),
        "action": Action(device="light-main", light=LightAction()),
        "cooldown_s": 0,
    }
    return Rule.model_validate(base | overrides)


def _evaluate(rule: Rule, state: GrowState) -> EvaluationResult:
    engine = RuleEngine(session=None, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]
    return engine.evaluate_rules([(None, rule)], state)


def _skip(result: EvaluationResult) -> Skip:
    assert result.skipped, "keine übersprungene Regel"
    return result.skipped[0].skip


# ── Der Plan kommt aus der Phase ──────────────────────────────────────────────


def test_the_plan_drives_the_device() -> None:
    result = _evaluate(_rule(), _state(hour=12))
    assert len(result.actions) == 1
    action = result.actions[0]
    assert action.device_id == "light-main"
    assert action.output == 100.0
    assert action.power is True


def test_the_ramp_appears_as_a_partial_output() -> None:
    """20-Minuten-Rampe ab 06:00 — nach 5 Minuten ein Viertel."""
    result = _evaluate(_rule(), _state(hour=6, minute=5))
    assert result.actions[0].output == 25.0


def test_outside_the_window_the_light_goes_off() -> None:
    result = _evaluate(_rule(), _state(hour=3, output=100.0))
    assert result.actions[0].output == 0.0
    assert result.actions[0].power is False


def test_no_running_phase_means_no_plan() -> None:
    result = _evaluate(_rule(), _state(plan=None, phase=None))
    assert _skip(result) is Skip.NO_LIGHT_SCHEDULE
    assert "keine laufende Phase" in (result.skipped[0].detail or "")


def test_a_phase_without_a_plan_says_which_phase() -> None:
    result = _evaluate(_rule(), _state(plan=None, phase="flowering"))
    assert _skip(result) is Skip.NO_LIGHT_SCHEDULE
    assert "flowering" in (result.skipped[0].detail or "")


def test_a_broken_plan_is_reported_instead_of_being_ignored() -> None:
    """Still auszulassen würde bedeuten, dass die Lampe dunkel bleibt und niemand
    erfährt, warum. Dann sucht man am Gerät."""
    result = _evaluate(_rule(), _state(plan=None, error="on und off sind gleich"))
    assert _skip(result) is Skip.NO_LIGHT_SCHEDULE
    assert "on und off" in (result.skipped[0].detail or "")


# ── Trigger ohne Messwert ─────────────────────────────────────────────────────


def test_the_rule_fires_without_any_sensor_value() -> None:
    """Der Zustand hier hat gar keine Messwerte — eine Uhr-Regel darf daran nicht
    scheitern."""
    state = _state(hour=12)
    assert state.sensors == {}
    assert _evaluate(_rule(), state).actions


def test_conditions_still_apply() -> None:
    """Ein Lichtplan „nur in der Blüte" muss möglich sein."""
    rule = _rule(conditions=Conditions(phase="flowering"))
    result = _evaluate(rule, _state(hour=12, phase="vegetative"))
    assert _skip(result) is Skip.CONDITION_NOT_MET


# ── Grenzen ───────────────────────────────────────────────────────────────────


def test_the_action_cap_dims_without_touching_the_phase() -> None:
    """Zwei Lampen an einem Plan, eine kleiner — ohne den Plan zu ändern."""
    rule = _rule(action=Action(device="light-main", light=LightAction(maximum=60.0)))
    assert _evaluate(rule, _state(hour=12)).actions[0].output == 60.0


def test_the_cap_does_not_lift_a_ramp() -> None:
    """Die Obergrenze begrenzt, sie hebt nicht: bei 25 % Plan bleibt es bei 25 %."""
    rule = _rule(action=Action(device="light-main", light=LightAction(maximum=60.0)))
    assert _evaluate(rule, _state(hour=6, minute=5)).actions[0].output == 25.0


def test_the_device_limit_applies() -> None:
    result = _evaluate(_rule(), _state(hour=12, max_output=80.0))
    assert result.actions[0].output == 80.0


def test_the_rule_constraints_apply() -> None:
    rule = _rule(constraints=Constraints(max_output=70.0))
    assert _evaluate(rule, _state(hour=12)).actions[0].output == 70.0


def test_switching_off_beats_a_minimum_output() -> None:
    """Eine Lampe mit `min_output` darf am Ende der Rampe nicht bei 20 % hängen
    bleiben — das wäre kein Ausschalten."""
    result = _evaluate(_rule(), _state(hour=3, output=100.0, min_output=20.0))
    assert result.actions[0].output == 0.0


def test_an_unchanged_output_is_not_proposed() -> None:
    """Sonst füllt jeder Zyklus das Protokoll mit „100 % → 100 %"."""
    result = _evaluate(_rule(), _state(hour=12, output=100.0))
    assert _skip(result) is Skip.NO_CHANGE


# ── Erklärung ─────────────────────────────────────────────────────────────────


def test_the_reason_names_the_plan_and_the_time() -> None:
    """Spec §2: „warum ist das Licht auf 25 %" muss ohne Rechnen beantwortbar sein."""
    reason = _evaluate(_rule(), _state(hour=6, minute=5)).actions[0].reason
    assert "06:00–00:00" in reason
    assert "20 min Rampe" in reason
    assert "25 %" in reason


def test_the_inputs_carry_the_planned_value() -> None:
    inputs = _evaluate(_rule(), _state(hour=6, minute=10)).actions[0].inputs
    assert inputs["trigger"] == "clock"
    assert inputs["planned"] == 50.0
    assert inputs["phase"] == "vegetative"


# ── Ortszeit (nicht UTC) ──────────────────────────────────────────────────────
#
# Der gefährlichste Fund dieses Pakets: `state.now` ist UTC, ein Lichtplan ist Ortszeit
# gemeint. In UTC gerechnet läuft ein Plan in Mitteleuropa im Sommer zwei Stunden falsch
# und im Winter eine — ein Fehler, den man nicht am Code sieht, sondern nur an der
# Pflanze.


def _at_utc(hour: int, minute: int, zone: str) -> GrowState:
    return GrowState(
        now=datetime(2026, 8, 1, hour, minute, tzinfo=UTC),
        devices={"light-main": _snapshot()},
        phase="vegetative",
        lights=LightState.OFF,
        light_schedule=LightSchedule.model_validate(PLAN),
        zone=ZoneInfo(zone),
    )


def test_the_plan_is_read_in_local_time() -> None:
    """04:54 UTC ist 06:54 in Berlin — das Licht muss laufen."""
    result = _evaluate(_rule(), _at_utc(4, 54, "Europe/Berlin"))
    assert result.actions[0].output == 100.0


def test_the_same_instant_is_dark_in_utc() -> None:
    """Gegenprobe mit demselben Zeitpunkt: der Unterschied ist genau der Fehler, um den
    es geht."""
    result = _evaluate(_rule(), _at_utc(4, 54, "UTC"))
    assert _skip(result) is Skip.NO_CHANGE, "in UTC ist es noch vor 06:00"


def test_the_reason_names_the_local_time() -> None:
    """Sonst rechnet beim Lesen des Protokolls jemand falsch zurück."""
    reason = _evaluate(_rule(), _at_utc(4, 54, "Europe/Berlin")).actions[0].reason
    assert "06:54 Ortszeit" in reason


def test_the_condition_time_between_is_local_too() -> None:
    """Derselbe Fehler steckte in `conditions.time_between` aus WP-010 — „nur zwischen
    22:00 und 06:00" ist genauso Ortszeit gemeint."""
    rule = _rule(conditions=Conditions(time_between=(time(6, 30), time(23, 0))))
    assert _evaluate(rule, _at_utc(4, 54, "Europe/Berlin")).actions, "06:54 liegt im Fenster"

    result = _evaluate(rule, _at_utc(4, 54, "UTC"))
    assert _skip(result) is Skip.CONDITION_NOT_MET, "04:54 UTC liegt nicht im Fenster"


def test_a_winter_instant_shifts_by_one_hour() -> None:
    """Sommer- und Winterzeit fallen unterschiedlich aus — die Zone rechnet das selbst,
    ein fester Offset könnte es nicht."""
    winter = GrowState(
        now=datetime(2026, 1, 15, 5, 30, tzinfo=UTC),
        devices={"light-main": _snapshot()},
        phase="vegetative",
        lights=LightState.OFF,
        light_schedule=LightSchedule.model_validate(PLAN),
        zone=ZoneInfo("Europe/Berlin"),
    )
    # 05:30 UTC ist im Januar 06:30 in Berlin — 30 Minuten nach Beginn der Rampe,
    # also voller Ausgang. Im August wäre es 07:30, ebenfalls voll; der Test hält
    # darum zusätzlich die Ortszeit selbst fest.
    assert winter.local_time == time(6, 30)
    assert _evaluate(_rule(), winter).actions[0].output == 100.0
