"""Uhrzeitfenster-Trigger in der Automationsengine (Spec §18, WP-292).

Anders als der Lichtplan (`test_rule_engine_light.py`) hängt hier kein Plan der
Phase dahinter — der Trigger schaltet ein Gerät direkt zwischen zwei Uhrzeiten,
unabhängig davon, ob die Phase überhaupt einen Lichtplan kennt. Der typische Fall
ist eine Steckdose, die nicht über den Phasen-Lichtplan laufen soll (WP-264
erlaubte dafür bisher nur einen Schwellenwert-Trigger).
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from automation.engine import EvaluationResult, GrowState, RuleEngine, Skip
from automation.models import Automation
from automation.rules import Action, Conditions, LightState, Rule, Source, Trigger
from devices.manager import DeviceSnapshot
from devices.schemas import DeviceCapabilities, DeviceHealth, DeviceState, HealthStatus

NOW = datetime(2026, 8, 1, 23, 0, tzinfo=UTC)


def _snapshot(output: float = 0.0) -> DeviceSnapshot:
    return DeviceSnapshot(
        device_id="socket-main",
        name="Steckdose",
        type="socket",
        driver_type="simulation",
        grow_id=None,
        zone_id=None,
        enabled=True,
        state=DeviceState(power=output > 0.0, output=output),
        capabilities=DeviceCapabilities(
            dimming=False, min_output=0.0, max_output=100.0, control_modes=("on_off",)
        ),
        health=DeviceHealth(status=HealthStatus.OK),
        min_output=0.0,
        max_output=100.0,
        driver_error=None,
    )


def _state(now: datetime = NOW, output: float = 0.0, phase: str | None = "flowering") -> GrowState:
    return GrowState(
        now=now,
        devices={"socket-main": _snapshot(output)},
        phase=phase,
        lights=LightState.OFF,
    )


def _rule(**overrides: object) -> Rule:
    base: dict[str, object] = {
        "name": "steckdose-zeitfenster",
        "trigger": Trigger(source=Source.CLOCK, window=(time(22, 0), time(6, 0))),
        "action": Action(device="socket-main", power=True),
        "cooldown_s": 0,
    }
    return Rule.model_validate(base | overrides)


def _evaluate(rule: Rule, state: GrowState, row: Automation | None = None) -> EvaluationResult:
    engine = RuleEngine(session=None, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]
    return engine.evaluate_rules([(row, rule)], state)


def _skip(result: EvaluationResult) -> Skip:
    assert result.skipped, "keine übersprungene Regel"
    return result.skipped[0].skip


# ── Innerhalb / ausserhalb des Fensters ────────────────────────────────────────


def test_inside_the_window_the_device_switches_on() -> None:
    result = _evaluate(_rule(), _state(now=datetime(2026, 8, 1, 23, 0, tzinfo=UTC)))
    assert len(result.actions) == 1
    action = result.actions[0]
    assert action.device_id == "socket-main"
    assert action.power is True
    assert action.output == 100.0


def test_the_window_crosses_midnight() -> None:
    """22:00–06:00: 03:00 liegt im Fenster, obwohl `start > end`."""
    result = _evaluate(_rule(), _state(now=datetime(2026, 8, 1, 3, 0, tzinfo=UTC)))
    assert result.actions[0].power is True


def test_outside_the_window_a_running_device_switches_off() -> None:
    result = _evaluate(_rule(), _state(now=datetime(2026, 8, 1, 12, 0, tzinfo=UTC), output=100.0))
    assert result.actions[0].power is False
    assert result.actions[0].output == 0.0


def test_no_sensor_value_is_needed() -> None:
    """Der Trigger hängt an der Uhr — der Zustand hier hat keine Messwerte."""
    state = _state(now=datetime(2026, 8, 1, 23, 0, tzinfo=UTC))
    assert state.sensors == {}
    assert _evaluate(_rule(), state).actions


def test_an_unchanged_state_is_not_proposed() -> None:
    """Schon an, und die Uhr sagt weiter „an" — kein neuer Vorschlag."""
    result = _evaluate(_rule(), _state(now=datetime(2026, 8, 1, 23, 0, tzinfo=UTC), output=100.0))
    assert _skip(result) is Skip.NO_CHANGE


def test_conditions_still_apply() -> None:
    rule = _rule(conditions=Conditions(phase="vegetative"))
    result = _evaluate(rule, _state(now=datetime(2026, 8, 1, 23, 0, tzinfo=UTC)))
    assert _skip(result) is Skip.CONDITION_NOT_MET


# ── Cooldown ────────────────────────────────────────────────────────────────────


def test_cooldown_blocks_a_second_switch() -> None:
    rule = _rule(cooldown_s=300)
    row = Automation(
        name="steckdose-zeitfenster", trigger={}, conditions={}, action={}, cooldown_s=300
    )
    row.id = "auto-1"
    row.last_triggered_at = NOW - timedelta(seconds=100)
    result = _evaluate(rule, _state(now=NOW), row)
    assert _skip(result) is Skip.COOLDOWN


# ── Erklärung ─────────────────────────────────────────────────────────────────


def test_the_reason_names_the_window() -> None:
    reason = (
        _evaluate(_rule(), _state(now=datetime(2026, 8, 1, 23, 0, tzinfo=UTC))).actions[0].reason
    )
    assert "22:00–06:00" in reason


def test_the_action_does_not_read_measurements() -> None:
    """Die Blindflug-Sperre (§35) darf nicht wegen eines stillen Fühlers greifen, den
    dieser Trigger gar nicht braucht."""
    action = _evaluate(_rule(), _state(now=datetime(2026, 8, 1, 23, 0, tzinfo=UTC))).actions[0]
    assert action.reads_measurements is False
