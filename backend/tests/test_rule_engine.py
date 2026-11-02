"""Auswertung der Regeln (Spec §17, §18, §19).

Gegen einen von Hand gebauten Zustand: die Engine ist absichtlich so geschnitten, dass
sie ohne Datenbank und ohne Hardware entscheidet.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from automation.engine import (
    EvaluationResult,
    GrowState,
    ProposedAction,
    RuleEngine,
    Skip,
    SkippedRule,
    lights_from,
)
from automation.models import Automation
from automation.rules import (
    Action,
    Combine,
    Conditions,
    Constraints,
    Hysteresis,
    LightState,
    Priority,
    Rule,
    SecondaryCondition,
    Threshold,
    Trigger,
)
from core.clock import FrozenClock
from devices.manager import DeviceSnapshot
from devices.models import DeviceRole
from devices.schemas import DeviceCapabilities, DeviceHealth, DeviceState, HealthStatus

NOW = datetime(2026, 8, 1, 19, 30, tzinfo=UTC)


def _snapshot(
    device_id: str = "exhaust-main",
    device_type: str = "exhaust",
    output: float = 40.0,
    min_output: float = 0.0,
    max_output: float = 100.0,
    dimming: bool = True,
    enabled: bool = True,
    health: HealthStatus = HealthStatus.OK,
    driver_error: str | None = None,
    role: DeviceRole | None = None,
    grow_id: str | None = None,
) -> DeviceSnapshot:
    return DeviceSnapshot(
        device_id=device_id,
        name=device_id,
        type=device_type,
        driver_type="simulation",
        role=role,
        grow_id=grow_id,
        zone_id=None,
        enabled=enabled,
        state=DeviceState(power=output > 0.0, output=output),
        capabilities=DeviceCapabilities(
            dimming=dimming,
            min_output=0.0,
            max_output=100.0,
            control_modes=("on_off", "percent") if dimming else ("on_off",),
        ),
        health=DeviceHealth(status=health),
        min_output=min_output,
        max_output=max_output,
        driver_error=driver_error,
    )


def _state(
    humidity: float = 65.0,
    temperature: float = 25.0,
    devices: dict[str, DeviceSnapshot] | None = None,
    phase: str | None = "flowering",
    lights: LightState = LightState.OFF,
    now: datetime = NOW,
    metrics: dict[tuple[str, str], float] | None = None,
    grow_id: str | None = None,
) -> GrowState:
    return GrowState(
        now=now,
        sensors={("humidity", "canopy"): humidity, ("temperature", "canopy"): temperature},
        metrics=metrics or {},
        devices=devices or {"exhaust-main": _snapshot()},
        grow_id=grow_id,
        phase=phase,
        lights=lights,
    )


def _rule(**overrides: object) -> Rule:
    base: dict[str, object] = {
        "name": "humidity-control",
        "trigger": Trigger(key="humidity", threshold=Threshold(above=62.0)),
        "action": Action(device="exhaust-main", output=70.0),
        "cooldown_s": 0,
    }
    return Rule.model_validate(base | overrides)


def _evaluate(rule: Rule, state: GrowState, row: Automation | None = None) -> EvaluationResult:
    engine = RuleEngine(session=None, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]
    return engine.evaluate_rules([(row, rule)], state)


def _skip(result: EvaluationResult) -> Skip:
    assert result.skipped, "keine übersprungene Regel"
    return result.skipped[0].skip


# ── Trigger ─────────────────────────────────────────────────────────────────────


def test_the_example_rule_from_the_specification_fires() -> None:
    """Spec §18: `IF humidity > 62 THEN exhaust = 70`."""
    result = _evaluate(_rule(), _state(humidity=65.0))
    assert len(result.actions) == 1
    action = result.actions[0]
    assert action.device_id == "exhaust-main"
    assert action.output == 70.0
    assert action.from_output == 40.0
    assert action.trigger_value == 65.0


def test_below_the_threshold_nothing_happens() -> None:
    result = _evaluate(_rule(), _state(humidity=58.0))
    assert result.actions == []
    assert _skip(result) is Skip.TRIGGER_NOT_MET


async def test_adapted_pid_output_is_written_back_to_controller_state(
    session: AsyncSession,
) -> None:
    """Sonst hält der PID die eigene Adaption im nächsten Zyklus für eine Begrenzung."""
    row = Automation(
        name="adaptiver PID",
        trigger={},
        conditions={},
        action={},
        constraints={},
        hysteresis={},
        cooldown_s=0,
        controller_state={"pid": {"last_output": 55.0, "integral": 12.0}, "at": NOW.isoformat()},
    )
    session.add(row)
    await session.flush()
    action = ProposedAction(
        device_id="exhaust-main",
        output=61.5,
        power=True,
        reason="adaptiert",
        automation_id=row.id,
        automation_name=row.name,
        priority=Priority.NORMAL,
        from_output=40.0,
        trigger_value=65.0,
        inputs={"pid_error": 5.0},
    )
    engine = RuleEngine(session=session, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]

    await engine.align_controller_outputs([action])

    assert row.controller_state["pid"]["last_output"] == 61.5
    assert row.controller_state["pid"]["integral"] == 12.0


def test_the_reason_names_the_trigger_and_the_value() -> None:
    """Format aus Spec §2 — jede Änderung muss nachvollziehbar sein."""
    action = _evaluate(_rule(), _state(humidity=65.4)).actions[0]
    assert "humidity über 62" in action.reason
    assert "65.4" in action.reason
    assert "exhaust-main 40 % → 70 %" in action.describe()


def test_missing_value_is_not_a_trigger() -> None:
    """Ohne Messwert wird nicht geraten."""
    state = _state()
    state.sensors.clear()
    assert _skip(_evaluate(_rule(), state)) is Skip.NO_VALUE


def test_zone_specific_trigger() -> None:
    state = _state()
    state.sensors[("humidity", "root")] = 40.0
    rule = _rule(trigger=Trigger(key="humidity", zone="root", threshold=Threshold(above=62.0)))
    assert _evaluate(rule, state).actions == []

    rule_canopy = _rule(
        trigger=Trigger(key="humidity", zone="canopy", threshold=Threshold(above=62.0))
    )
    assert _evaluate(rule_canopy, state).actions


def test_trigger_on_a_derived_metric() -> None:
    """Spec §21: Regeln dürfen auf VPD und Trends reagieren."""
    state = _state(metrics={("vpd", "canopy"): 1.9})
    rule = _rule(
        trigger=Trigger(source="metric", key="vpd", threshold=Threshold(above=1.6)),
    )
    assert _evaluate(rule, state).actions[0].output == 70.0


# ── Bedingungen ─────────────────────────────────────────────────────────────────


def test_phase_condition() -> None:
    rule = _rule(conditions=Conditions(phase="flowering"))
    assert _evaluate(rule, _state(phase="flowering")).actions
    result = _evaluate(rule, _state(phase="vegetative"))
    assert _skip(result) is Skip.CONDITION_NOT_MET
    assert result.skipped[0].detail is not None
    assert "vegetative" in result.skipped[0].detail


def test_light_condition() -> None:
    """Der Fall aus Spec §17: Feuchte hoch **und** Licht aus."""
    rule = _rule(conditions=Conditions(lights=LightState.OFF))
    assert _evaluate(rule, _state(lights=LightState.OFF)).actions
    assert _evaluate(rule, _state(lights=LightState.ON)).actions == []


def test_time_window_condition() -> None:
    rule = _rule(conditions=Conditions(time_between=(time(18, 0), time(6, 0))))
    inside = _state(now=datetime(2026, 8, 1, 23, 0, tzinfo=UTC))
    outside = _state(now=datetime(2026, 8, 1, 12, 0, tzinfo=UTC))
    assert _evaluate(rule, inside).actions
    assert _evaluate(rule, outside).actions == []


def test_time_window_across_midnight_includes_early_morning() -> None:
    rule = _rule(conditions=Conditions(time_between=(time(18, 0), time(6, 0))))
    early = _state(now=datetime(2026, 8, 1, 3, 0, tzinfo=UTC))
    assert _evaluate(rule, early).actions


def test_trend_condition() -> None:
    """Spec §17: `humidity_trend > +1 % / 10min`."""
    from automation.rules import TrendCondition

    rule = _rule(
        conditions=Conditions(
            trend=TrendCondition(key="humidity_trend", threshold=Threshold(above=1.0))
        )
    )
    rising = _state(metrics={("humidity_trend", "canopy"): 1.8})
    steady = _state(metrics={("humidity_trend", "canopy"): 0.2})
    assert _evaluate(rule, rising).actions
    assert _evaluate(rule, steady).actions == []


def test_missing_trend_blocks_the_rule() -> None:
    """Eine Bedingung auf einen fehlenden Wert gilt nicht als erfüllt."""
    from automation.rules import TrendCondition

    rule = _rule(
        conditions=Conditions(
            trend=TrendCondition(key="humidity_trend", threshold=Threshold(above=1.0))
        )
    )
    assert _skip(_evaluate(rule, _state())) is Skip.CONDITION_NOT_MET


def test_no_conditions_means_always() -> None:
    assert _evaluate(_rule(conditions=Conditions()), _state()).actions


# ── Hysterese ───────────────────────────────────────────────────────────────────


def test_hysteresis_switches_on_when_dry() -> None:
    """Spec §19: Humidifier ON < 52 %."""
    rule = Rule(
        name="humidifier",
        trigger=Trigger(key="humidity", hysteresis=Hysteresis(on_below=52.0, off_above=57.0)),
        action=Action(device="humidifier-main", power=True),
        cooldown_s=0,
    )
    state = _state(
        humidity=50.0,
        devices={"humidifier-main": _snapshot("humidifier-main", "humidifier", output=0.0)},
    )
    action = _evaluate(rule, state).actions[0]
    assert action.output == 100.0
    assert action.power is True


def test_hysteresis_stays_off_inside_the_band() -> None:
    """Genau das verhindert das Flattern, das Spec §19 beschreibt."""
    rule = Rule(
        name="humidifier",
        trigger=Trigger(key="humidity", hysteresis=Hysteresis(on_below=52.0, off_above=57.0)),
        action=Action(device="humidifier-main", power=True),
        cooldown_s=0,
    )
    state = _state(
        humidity=55.0,
        devices={"humidifier-main": _snapshot("humidifier-main", "humidifier", output=0.0)},
    )
    assert _skip(_evaluate(rule, state)) is Skip.NO_CHANGE


def test_hysteresis_stays_on_inside_the_band() -> None:
    rule = Rule(
        name="humidifier",
        trigger=Trigger(key="humidity", hysteresis=Hysteresis(on_below=52.0, off_above=57.0)),
        action=Action(device="humidifier-main", power=True),
        cooldown_s=0,
    )
    state = _state(
        humidity=55.0,
        devices={"humidifier-main": _snapshot("humidifier-main", "humidifier", output=100.0)},
    )
    assert _skip(_evaluate(rule, state)) is Skip.NO_CHANGE


def test_hysteresis_switches_off_above_the_upper_threshold() -> None:
    rule = Rule(
        name="humidifier",
        trigger=Trigger(key="humidity", hysteresis=Hysteresis(on_below=52.0, off_above=57.0)),
        action=Action(device="humidifier-main", power=True),
        cooldown_s=0,
    )
    state = _state(
        humidity=59.0,
        devices={"humidifier-main": _snapshot("humidifier-main", "humidifier", output=100.0)},
    )
    action = _evaluate(rule, state).actions[0]
    assert action.output == 0.0
    assert action.power is False


# ── Zweite Bedingung: UND fürs Einschalten, ODER fürs Ausschalten (WP-296) ──────


def _combined_rule() -> Rule:
    """Ablüfter: an nur wenn Feuchte über 70 UND Temperatur über 27, aus sobald
    eine der beiden unter ihre eigene Aus-Schwelle fällt (Benutzerauftrag,
    WP-296)."""
    return Rule(
        name="abluft-kombiniert",
        trigger=Trigger(
            key="humidity",
            hysteresis=Hysteresis(on_above=70.0, off_below=65.0),
            secondary=SecondaryCondition(
                key="temperature", hysteresis=Hysteresis(on_above=27.0, off_below=20.0)
            ),
        ),
        action=Action(device="exhaust-main", power=True),
        cooldown_s=0,
    )


def _off_exhaust() -> dict[str, DeviceSnapshot]:
    return {"exhaust-main": _snapshot("exhaust-main", "exhaust", output=0.0)}


def _on_exhaust() -> dict[str, DeviceSnapshot]:
    return {"exhaust-main": _snapshot("exhaust-main", "exhaust", output=100.0)}


def test_combined_and_stays_off_when_only_humidity_is_high() -> None:
    """Nur eine der beiden Bedingungen erfüllt — echtes UND schaltet nicht ein."""
    state = _state(humidity=75.0, temperature=22.0, devices=_off_exhaust())
    assert _skip(_evaluate(_combined_rule(), state)) is Skip.NO_CHANGE


def test_combined_and_stays_off_when_only_temperature_is_high() -> None:
    state = _state(humidity=68.0, temperature=30.0, devices=_off_exhaust())
    assert _skip(_evaluate(_combined_rule(), state)) is Skip.NO_CHANGE


def test_combined_and_switches_on_when_both_are_high() -> None:
    state = _state(humidity=75.0, temperature=30.0, devices=_off_exhaust())
    action = _evaluate(_combined_rule(), state).actions[0]
    assert action.power is True
    assert action.output == 100.0
    assert "temperature=30" in action.reason


def test_combined_or_switches_off_when_humidity_drops_alone() -> None:
    """Läuft bereits, Temperatur bleibt hoch, aber die Feuchte fällt unter ihre
    eigene Aus-Schwelle — ein ODER fürs Ausschalten, ohne zweite Regel."""
    state = _state(humidity=60.0, temperature=30.0, devices=_on_exhaust())
    action = _evaluate(_combined_rule(), state).actions[0]
    assert action.power is False


def test_combined_or_switches_off_when_temperature_drops_alone() -> None:
    state = _state(humidity=75.0, temperature=15.0, devices=_on_exhaust())
    action = _evaluate(_combined_rule(), state).actions[0]
    assert action.power is False


def test_combined_stays_on_in_the_dead_zone_of_either_condition() -> None:
    """Feuchte im Band zwischen den beiden Schwellen (65–70), Temperatur weiterhin
    über ihrer Ein-Schwelle — keine der beiden verlangt "aus", also bleibt es an."""
    state = _state(humidity=67.0, temperature=28.0, devices=_on_exhaust())
    assert _skip(_evaluate(_combined_rule(), state)) is Skip.NO_CHANGE


def test_combined_condition_needs_both_values() -> None:
    """Fehlt die zweite Messgröße ganz, ist die Entscheidung nicht sicher zu
    treffen — kein Blindflug (Spec §35)."""
    rule = _combined_rule()
    state = GrowState(
        now=NOW,
        sensors={("humidity", "canopy"): 75.0},
        metrics={},
        devices=_off_exhaust(),
        grow_id=None,
        phase="flowering",
        lights=LightState.OFF,
    )
    assert _skip(_evaluate(rule, state)) is Skip.NO_VALUE


# ── Zweite Bedingung: ODER fürs Einschalten, UND fürs Ausschalten (WP-297) ──────


def _or_combined_rule() -> Rule:
    """Ablüfter: an, sobald Feuchte über 70 ODER Temperatur über 26 ist, aus erst
    wenn beide wieder unter ihre eigene Aus-Schwelle gefallen sind.

    Anlass: dieselbe Anlage soll auch bei reiner Hitze ohne hohe Feuchte kühlen —
    mit der WP-296-Verknüpfung (UND fürs Einschalten) bliebe der Ablüfter dafür
    stumm, weil die Feuchte-Bedingung immer mitverlangt würde."""
    return Rule(
        name="abluft-oder",
        trigger=Trigger(
            key="humidity",
            hysteresis=Hysteresis(on_above=70.0, off_below=65.0),
            secondary=SecondaryCondition(
                key="temperature",
                hysteresis=Hysteresis(on_above=26.0, off_below=24.0),
                combine=Combine.OR_ON_AND_OFF,
            ),
        ),
        action=Action(device="exhaust-main", power=True),
        cooldown_s=0,
    )


def test_or_combined_switches_on_when_only_humidity_is_high() -> None:
    """Eine der beiden Bedingungen reicht — echtes ODER schaltet ein."""
    state = _state(humidity=75.0, temperature=22.0, devices=_off_exhaust())
    action = _evaluate(_or_combined_rule(), state).actions[0]
    assert action.power is True


def test_or_combined_switches_on_when_only_temperature_is_high() -> None:
    """Reine Hitze ohne hohe Feuchte — genau der Fall, der mit UND stumm bliebe."""
    state = _state(humidity=50.0, temperature=30.0, devices=_off_exhaust())
    action = _evaluate(_or_combined_rule(), state).actions[0]
    assert action.power is True


def test_or_combined_stays_off_when_neither_is_high() -> None:
    state = _state(humidity=50.0, temperature=22.0, devices=_off_exhaust())
    assert _skip(_evaluate(_or_combined_rule(), state)) is Skip.NO_CHANGE


def test_or_combined_stays_on_while_only_one_condition_still_wants_on() -> None:
    """Läuft bereits wegen der Temperatur; die Feuchte ist längst niedrig und
    würde für sich allein 'aus' verlangen — das UND fürs Ausschalten verhindert
    das, solange die Temperatur weiter 'an' sagt (die Falle, die die zwei
    getrennten Live-Automationen tatsächlich gezeigt haben)."""
    state = _state(humidity=50.0, temperature=30.0, devices=_on_exhaust())
    assert _skip(_evaluate(_or_combined_rule(), state)) is Skip.NO_CHANGE


def test_or_combined_switches_off_only_when_both_conditions_want_off() -> None:
    state = _state(humidity=50.0, temperature=22.0, devices=_on_exhaust())
    action = _evaluate(_or_combined_rule(), state).actions[0]
    assert action.power is False


def test_or_combined_condition_needs_both_values() -> None:
    """Auch hier kein Blindflug: fehlt die zweite Messgröße, wird nicht geraten."""
    rule = _or_combined_rule()
    state = GrowState(
        now=NOW,
        sensors={("humidity", "canopy"): 50.0},
        metrics={},
        devices=_off_exhaust(),
        grow_id=None,
        phase="flowering",
        lights=LightState.OFF,
    )
    assert _skip(_evaluate(rule, state)) is Skip.NO_VALUE


# ── Aktion und Grenzen ──────────────────────────────────────────────────────────


def test_relative_action() -> None:
    """Spec §17: `exhaust += 10 %`."""
    rule = _rule(action=Action(device="exhaust-main", delta=10.0))
    assert _evaluate(rule, _state()).actions[0].output == 50.0


def test_relative_action_can_lower_the_output() -> None:
    rule = _rule(action=Action(device="exhaust-main", delta=-15.0))
    assert _evaluate(rule, _state()).actions[0].output == 25.0


def test_rule_constraints_are_applied() -> None:
    rule = _rule(
        action=Action(device="exhaust-main", output=90.0),
        constraints=Constraints(max_output=60.0),
    )
    assert _evaluate(rule, _state()).actions[0].output == 60.0


def test_device_limits_are_applied() -> None:
    """Gerätegrenzen schützen das Gerät; die Safety Policy schützt den Grow (§34)."""
    devices = {"exhaust-main": _snapshot(max_output=55.0)}
    assert _evaluate(_rule(), _state(devices=devices)).actions[0].output == 55.0


def test_device_minimum_is_respected_when_running() -> None:
    devices = {"exhaust-main": _snapshot(output=0.0, min_output=30.0)}
    rule = _rule(action=Action(device="exhaust-main", output=10.0))
    assert _evaluate(rule, _state(devices=devices)).actions[0].output == 30.0


def test_switching_off_ignores_the_minimum() -> None:
    """`min_output` gilt für den Betrieb, nicht für das Ausschalten."""
    devices = {"exhaust-main": _snapshot(output=50.0, min_output=30.0)}
    rule = _rule(action=Action(device="exhaust-main", delta=-100.0))
    assert _evaluate(rule, _state(devices=devices)).actions[0].output == 0.0


def test_a_proposal_that_changes_nothing_is_dropped() -> None:
    """Sonst füllt sich das Audit Log mit Nicht-Änderungen."""
    devices = {"exhaust-main": _snapshot(output=70.0)}
    assert _skip(_evaluate(_rule(), _state(devices=devices))) is Skip.NO_CHANGE


def test_duration_becomes_an_expiry() -> None:
    """Spec §3, Level 3: "Duration 30 minutes"."""
    rule = _rule(action=Action(device="exhaust-main", output=70.0, duration_s=1800))
    action = _evaluate(rule, _state()).actions[0]
    assert action.expires_at == NOW + timedelta(minutes=30)


# ── Geräte ──────────────────────────────────────────────────────────────────────


def test_unknown_device_is_reported() -> None:
    rule = _rule(action=Action(device="gibt-es-nicht", output=70.0))
    assert _skip(_evaluate(rule, _state())) is Skip.UNKNOWN_DEVICE


def test_unusable_device_blocks_the_rule() -> None:
    """Auf einem ausgefallenen Gerät wird nicht geregelt (Spec §36)."""
    devices = {"exhaust-main": _snapshot(health=HealthStatus.UNREACHABLE)}
    assert _skip(_evaluate(_rule(), _state(devices=devices))) is Skip.DEVICE_UNUSABLE


def test_disabled_device_blocks_the_rule() -> None:
    devices = {"exhaust-main": _snapshot(enabled=False)}
    assert _skip(_evaluate(_rule(), _state(devices=devices))) is Skip.DEVICE_UNUSABLE


def test_disabled_rule_is_skipped() -> None:
    assert _skip(_evaluate(_rule(enabled=False), _state())) is Skip.DISABLED


# ── Cooldown ────────────────────────────────────────────────────────────────────


def _automation(last_triggered_at: datetime | None = None) -> Automation:
    row = Automation(
        name="humidity-control",
        trigger={},
        conditions={},
        action={},
        cooldown_s=300,
    )
    row.id = "auto-1"
    row.last_triggered_at = last_triggered_at
    return row


def test_cooldown_blocks_a_second_action() -> None:
    rule = _rule(cooldown_s=300)
    row = _automation(last_triggered_at=NOW - timedelta(seconds=100))
    result = _evaluate(rule, _state(), row)
    assert _skip(result) is Skip.COOLDOWN
    assert result.skipped[0].detail is not None
    assert "100s von 300s" in result.skipped[0].detail


def test_cooldown_expires() -> None:
    rule = _rule(cooldown_s=300)
    row = _automation(last_triggered_at=NOW - timedelta(seconds=400))
    assert _evaluate(rule, _state(), row).actions


def test_zero_cooldown_never_blocks() -> None:
    rule = _rule(cooldown_s=0)
    row = _automation(last_triggered_at=NOW)
    assert _evaluate(rule, _state(), row).actions


# ── Konflikte ───────────────────────────────────────────────────────────────────


def _engine() -> RuleEngine:
    return RuleEngine(session=None, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]


def test_higher_priority_wins() -> None:
    low = _rule(name="niedrig", action=Action(device="exhaust-main", output=50.0))
    high = _rule(
        name="hoch", action=Action(device="exhaust-main", output=80.0), priority=Priority.HIGH
    )
    result = _engine().evaluate_rules([(None, low), (None, high)], _state())

    assert len(result.actions) == 1
    assert result.actions[0].automation_name == "hoch"
    lost = next(item for item in result.skipped if item.skip is Skip.LOST_CONFLICT)
    assert lost.automation_name == "niedrig"
    assert lost.detail is not None
    assert "hoch" in lost.detail


def test_higher_priority_wins_even_with_a_lower_output() -> None:
    """Priorität steht über der Stärke der Anforderung."""
    strong = _rule(name="stark", action=Action(device="exhaust-main", output=90.0))
    important = _rule(
        name="wichtig",
        action=Action(device="exhaust-main", output=55.0),
        priority=Priority.CRITICAL,
    )
    result = _engine().evaluate_rules([(None, strong), (None, important)], _state())
    assert result.actions[0].automation_name == "wichtig"
    assert result.actions[0].output == 55.0


def test_equal_priority_takes_the_stronger_demand() -> None:
    """Zu viel Lüftung kostet Energie, zu wenig kostet den Grow."""
    weak = _rule(name="schwach", action=Action(device="exhaust-main", output=50.0))
    strong = _rule(name="stark", action=Action(device="exhaust-main", output=80.0))
    result = _engine().evaluate_rules([(None, weak), (None, strong)], _state())
    assert result.actions[0].automation_name == "stark"


def test_a_won_conflict_holds_the_output_in_the_next_cycle() -> None:
    """WP-367: der eigentliche Fehler aus dem `site-001`-Vorfall (WP-364).

    Zyklus 1: eine HIGH-Regel (z.B. Schwellwert bei zu hoher Feuchte) und eine
    NORMAL-Regel (z.B. ein PID-Regler) wollen beide dasselbe Gerät — HIGH gewinnt und
    stellt es auf ihren Wert. Zyklus 2: das Gerät steht jetzt schon auf dem
    HIGH-Zielwert, die HIGH-Regel hat also nichts mehr zu befehlen — ohne WP-367 wäre
    sie damit aus dem Rennen, und die NORMAL-Regel würde unwidersprochen zurückdrehen.
    Mit WP-367 verteidigt die HIGH-Regel ihren gehaltenen Ausgang weiterhin.
    """
    high = _rule(
        name="feuchte-hoch",
        action=Action(device="exhaust-main", output=90.0),
        priority=Priority.HIGH,
    )
    normal = _rule(name="temperatur-pid", action=Action(device="exhaust-main", output=0.0))

    zyklus1 = _engine().evaluate_rules(
        [(None, normal), (None, high)], _state(devices={"exhaust-main": _snapshot(output=20.0)})
    )
    assert len(zyklus1.actions) == 1
    assert zyklus1.actions[0].automation_name == "feuchte-hoch"
    assert zyklus1.actions[0].output == 90.0

    zyklus2 = _engine().evaluate_rules(
        [(None, normal), (None, high)], _state(devices={"exhaust-main": _snapshot(output=90.0)})
    )
    assert zyklus2.actions == [], "die NORMAL-Regel darf das Gerät nicht zurückdrehen"
    held = next(item for item in zyklus2.skipped if item.skip is Skip.HELD)
    assert held.automation_name == "feuchte-hoch"
    lost = next(item for item in zyklus2.skipped if item.skip is Skip.LOST_CONFLICT)
    assert lost.automation_name == "temperatur-pid"


def test_an_uncontested_held_output_is_still_labeled_no_change() -> None:
    """Ohne echte Konkurrentin bleibt die alte Bezeichnung — kein Verhaltenssprung für
    den Normalfall einer einzelnen Regel, die ihr Ziel schon erreicht hat."""
    rule = _rule(name="allein", action=Action(device="exhaust-main", output=70.0))
    result = _engine().evaluate_rules(
        [(None, rule)], _state(devices={"exhaust-main": _snapshot(output=70.0)})
    )
    assert result.actions == []
    assert result.skipped[0].skip is Skip.NO_CHANGE


def test_a_held_output_does_not_block_a_higher_priority_change() -> None:
    """Ein gehaltener Ausgang gewinnt nur gegen niedrigere oder gleiche Priorität."""
    held = _rule(name="gehalten", action=Action(device="exhaust-main", output=70.0))
    urgent = _rule(
        name="dringend",
        action=Action(device="exhaust-main", output=100.0),
        priority=Priority.CRITICAL,
    )
    result = _engine().evaluate_rules(
        [(None, held), (None, urgent)],
        _state(devices={"exhaust-main": _snapshot(output=70.0)}),
    )
    assert len(result.actions) == 1
    assert result.actions[0].automation_name == "dringend"
    lost = next(item for item in result.skipped if item.automation_name == "gehalten")
    assert lost.skip is Skip.LOST_CONFLICT


def test_rules_on_different_devices_do_not_conflict() -> None:
    devices = {
        "exhaust-main": _snapshot(),
        "circulation-main": _snapshot("circulation-main", "circulation", output=30.0),
    }
    first = _rule(name="abluft", action=Action(device="exhaust-main", output=70.0))
    second = _rule(name="umluft", action=Action(device="circulation-main", output=60.0))
    result = _engine().evaluate_rules([(None, first), (None, second)], _state(devices=devices))
    assert len(result.actions) == 2
    assert result.skipped == []


def test_result_can_be_queried_per_device() -> None:
    result = _evaluate(_rule(), _state())
    assert result.for_device("exhaust-main") is not None
    assert result.for_device("gibt-es-nicht") is None


def test_evaluated_at_is_recorded() -> None:
    assert _evaluate(_rule(), _state()).evaluated_at == NOW


def test_inputs_carry_the_context() -> None:
    """Für die Erklärung nach Spec §2."""
    action = _evaluate(_rule(), _state(phase="flowering", lights=LightState.OFF)).actions[0]
    assert action.inputs["trigger"] == "humidity"
    assert action.inputs["phase"] == "flowering"
    assert action.inputs["lights"] == "off"


# ── „Licht an" während einer Rampe (WP-011c) ────────────────────────────────────


def test_a_dimmed_light_counts_as_on() -> None:
    """Festlegung aus WP-011c: jeder Ausgang über 0 gilt als „an".

    Die Begründung steht im Docstring von `lights_from`. Kurz: die Lampe zieht Strom
    und gibt Wärme ab, auch bei 20 %, und jede Schwelle dazwischen wäre erfunden.
    Dieser Test hält die Entscheidung fest — wer sie ändert, ändert das Verhalten
    **jeder** Regel mit `lights`-Bedingung.
    """
    dimmed = _snapshot(device_id="light-main", device_type="light", output=20.0)
    assert lights_from([_snapshot(), dimmed]) is LightState.ON


def test_a_light_at_zero_counts_as_off() -> None:
    """Gegenprobe: erst am Ende der Abblende ist es aus."""
    off = _snapshot(device_id="light-main", device_type="light", output=0.0)
    assert lights_from([_snapshot(), off]) is LightState.OFF


def test_a_running_exhaust_is_not_light() -> None:
    """Der Gerätetyp entscheidet, nicht der Zustand allein."""
    assert lights_from([_snapshot(output=100.0)]) is LightState.OFF


# ── Rollen-Ziel: eine Regel für mehrere Geräte (WP-267) ─────────────────────────


def _role_rule(**overrides: object) -> Rule:
    base: dict[str, object] = {
        "name": "exhaust-role",
        "trigger": Trigger(key="humidity", hysteresis=Hysteresis(on_above=62.0, off_below=58.0)),
        "action": Action(role=DeviceRole.EXHAUST, power=True),
        "cooldown_s": 0,
    }
    return Rule.model_validate(base | overrides)


def test_a_role_target_fires_every_matching_device_independently() -> None:
    """Zwei Abluftventilatoren, beide aus — beide sollen anspringen, nicht nur einer."""
    devices = {
        "exhaust-a": _snapshot(device_id="exhaust-a", role=DeviceRole.EXHAUST, output=0.0),
        "exhaust-b": _snapshot(device_id="exhaust-b", role=DeviceRole.EXHAUST, output=0.0),
    }
    result = _evaluate(_role_rule(), _state(humidity=65.0, devices=devices))
    assert {action.device_id for action in result.actions} == {"exhaust-a", "exhaust-b"}
    assert result.skipped == []


def test_a_role_target_treats_devices_by_their_own_current_state() -> None:
    """Ein Ventilator läuft schon, der andere nicht — nur der zweite muss schalten."""
    devices = {
        "exhaust-a": _snapshot(device_id="exhaust-a", role=DeviceRole.EXHAUST, output=100.0),
        "exhaust-b": _snapshot(device_id="exhaust-b", role=DeviceRole.EXHAUST, output=0.0),
    }
    result = _evaluate(_role_rule(), _state(humidity=65.0, devices=devices))
    assert [action.device_id for action in result.actions] == ["exhaust-b"]
    assert len(result.skipped) == 1
    assert result.skipped[0].skip is Skip.NO_CHANGE


def test_a_role_without_any_matching_device_is_skipped_with_reason() -> None:
    devices = {"light-main": _snapshot(device_id="light-main", role=DeviceRole.LIGHT)}
    result = _evaluate(_role_rule(), _state(humidity=65.0, devices=devices))
    assert result.actions == []
    assert result.skipped[0].skip is Skip.UNKNOWN_DEVICE
    assert "exhaust" in (result.skipped[0].detail or "")


def test_a_device_added_later_is_picked_up_without_changing_the_rule() -> None:
    """Der ganze Sinn von „Rolle statt fester ID-Liste" (WP-267)."""
    devices = {
        "exhaust-a": _snapshot(device_id="exhaust-a", role=DeviceRole.EXHAUST, output=0.0),
        "exhaust-new": _snapshot(device_id="exhaust-new", role=DeviceRole.EXHAUST, output=0.0),
    }
    result = _evaluate(_role_rule(), _state(humidity=65.0, devices=devices))
    assert {action.device_id for action in result.actions} == {"exhaust-a", "exhaust-new"}


def test_a_role_rule_and_a_device_rule_conflict_on_the_shared_device() -> None:
    """WP-456a: dieselbe Konkurrenz wie bei zwei Geräte-Regeln (WP-364), nur dass eine
    der beiden ihr Ziel über eine Rolle statt eine feste ID nennt. Die Engine muss das
    ohnehin richtig auflösen — `_resolve_conflicts` gruppiert nach `device_id`, egal
    woher der Vorschlag kam —, aber vor WP-456a hätte niemand die Regelkombination beim
    Anlegen als Warnung gesehen (`automation.consistency`)."""
    role_rule = _role_rule(name="abluft-rolle", priority=Priority.HIGH)
    device_rule = _rule(
        name="abluft-geraet",
        trigger=Trigger(key="temperature", threshold=Threshold(above=26.0)),
        action=Action(device="exhaust-a", output=40.0),
        priority=Priority.NORMAL,
    )
    devices = {
        "exhaust-a": _snapshot(device_id="exhaust-a", role=DeviceRole.EXHAUST, output=0.0),
    }
    state = _state(humidity=65.0, temperature=27.0, devices=devices)

    result = _engine().evaluate_rules([(None, role_rule), (None, device_rule)], state)

    assert [a.automation_name for a in result.actions] == ["abluft-rolle"]
    lost = next(item for item in result.skipped if item.skip is Skip.LOST_CONFLICT)
    assert lost.automation_name == "abluft-geraet"


def test_a_role_target_is_scoped_to_the_evaluated_grow() -> None:
    """Ohne diese Filterung träfe „Rolle Abluft" auch Geräte fremder Grows."""
    devices = {
        "exhaust-own": _snapshot(
            device_id="exhaust-own", role=DeviceRole.EXHAUST, output=0.0, grow_id="grow-1"
        ),
        "exhaust-other": _snapshot(
            device_id="exhaust-other", role=DeviceRole.EXHAUST, output=0.0, grow_id="grow-2"
        ),
    }
    result = _evaluate(_role_rule(), _state(humidity=65.0, devices=devices, grow_id="grow-1"))
    assert [action.device_id for action in result.actions] == ["exhaust-own"]


def test_role_target_cooldown_is_independent_per_device() -> None:
    """Zwei Ventilatoren an zwei Zonen dürfen unabhängig takten (WP-267)."""
    row = Automation(name="exhaust-role", trigger={}, conditions={}, action={}, cooldown_s=300)
    row.id = "auto-role-1"
    row.controller_state = {
        "device_cooldowns": {"exhaust-a": (NOW - timedelta(seconds=100)).isoformat()}
    }
    devices = {
        "exhaust-a": _snapshot(device_id="exhaust-a", role=DeviceRole.EXHAUST, output=0.0),
        "exhaust-b": _snapshot(device_id="exhaust-b", role=DeviceRole.EXHAUST, output=0.0),
    }
    result = _evaluate(_role_rule(cooldown_s=300), _state(humidity=65.0, devices=devices), row)
    fired = {action.device_id for action in result.actions}
    assert fired == {"exhaust-b"}
    cooled_down = [item for item in result.skipped if item.skip is Skip.COOLDOWN]
    assert len(cooled_down) == 1


async def test_mark_triggered_writes_a_cooldown_per_device(session: AsyncSession) -> None:
    row = Automation(
        name="exhaust-role",
        trigger={"key": "humidity", "hysteresis": {"on_above": 62.0, "off_below": 58.0}},
        conditions={},
        action={"role": "exhaust", "power": True},
        constraints={},
        hysteresis={},
        cooldown_s=0,
    )
    session.add(row)
    await session.flush()

    engine = RuleEngine(session=session, clock=FrozenClock(NOW), devices=None, metrics=None)  # type: ignore[arg-type]
    actions = [
        ProposedAction(
            device_id="exhaust-a",
            output=100.0,
            power=True,
            reason="Test",
            automation_id=row.id,
            automation_name=row.name,
            priority=Priority.NORMAL,
            from_output=0.0,
            trigger_value=65.0,
        )
    ]
    await engine.mark_triggered(actions)

    assert row.trigger_count == 1
    assert row.last_triggered_at is None, "ein Rollen-Ziel nutzt die geräteweite Spalte nicht"
    assert row.controller_state["device_cooldowns"]["exhaust-a"] is not None


# ── Grundlast / kontinuierlich ohne PID (WP-381) ─────────────────────────────────
#
# Live-Vorfall auf `seed.motherplant.io` (2026-09-16): eine von der Regelsynthese
# erzeugte Grundlast-Regel (`ai:ventidimmer:grundlast`, `Trigger(continuous=True)`
# ohne PID/Hysterese/Schwellwert) liess `_evaluate_for_device`s `assert` scheitern.
# `evaluate_rules()` fing das nicht pro Regel ab — der komplette Automationslauf für
# den Grow brach ab, jede andere Regel (u. a. der Lichtplan) wurde in jedem Zyklus
# gar nicht mehr ausgewertet. Diese Tests bilden genau das nach.


def _grundlast_rule(**overrides: object) -> Rule:
    """Wie `automation/synthesis.py::_base_load_rules` sie erzeugt: kein PID, keine
    Hysterese, kein Schwellwert — nur ein fester Ausgang, solange die Phase passt."""
    base: dict[str, object] = {
        "name": "ai:circulation-main:grundlast",
        "trigger": Trigger(key="temperature", continuous=True),
        "action": Action(device="circulation-main", output=40.0),
        "priority": Priority.LOW,
        "cooldown_s": 0,
    }
    return Rule.model_validate(base | overrides)


def _circulation_snapshot(output: float = 0.0) -> DeviceSnapshot:
    return _snapshot(device_id="circulation-main", device_type="circulation", output=output)


def test_a_continuous_rule_without_pid_applies_its_fixed_output() -> None:
    """Grundlast/Dauerbetrieb: kein Ein/Aus, einfach den vorgegebenen Ausgang anwenden."""
    state = _state(devices={"circulation-main": _circulation_snapshot(output=0.0)})
    result = _evaluate(_grundlast_rule(), state)

    assert not result.skipped, result.skipped
    assert len(result.actions) == 1
    action = result.actions[0]
    assert action.device_id == "circulation-main"
    assert action.output == 40.0
    assert action.from_output == 0.0


def test_a_continuous_rule_already_at_target_reports_no_change() -> None:
    """`Trigger.continuous`s Versprechen: „die Engine meldet NO_CHANGE, sobald der
    Ausgang schon stimmt" — auch ohne Konkurrentin (WP-367: sonst `HELD`)."""
    state = _state(devices={"circulation-main": _circulation_snapshot(output=40.0)})
    result = _evaluate(_grundlast_rule(), state)

    assert not result.actions
    assert _skip(result) is Skip.NO_CHANGE


def test_grundlast_rule_next_to_a_light_plan_reproduces_the_production_incident() -> None:
    """Der exakte Produktivvorfall: eine Grundlast-Regel (Umluft) und eine normale
    Regel (hier: Schwellwert auf der Abluft, stellvertretend für „jede andere Regel
    desselben Grows") im selben Zyklus — beide müssen ohne Ausnahme ausgewertet und
    angewendet werden."""
    devices = {
        "circulation-main": _circulation_snapshot(output=0.0),
        "exhaust-main": _snapshot(output=40.0),
    }
    state = _state(humidity=65.0, devices=devices)
    result = _engine().evaluate_rules([(None, _grundlast_rule()), (None, _rule())], state)

    assert not result.skipped, result.skipped
    fired = {action.device_id: action.output for action in result.actions}
    assert fired == {"circulation-main": 40.0, "exhaust-main": 70.0}


def test_grundlast_rule_respects_cooldown_and_priority_like_any_other_rule() -> None:
    """Die Grundlast-Regel nutzt dieselbe gemeinsame Maschinerie (Cooldown,
    Konfliktauflösung) wie jede andere Regel — kein Sonderpfad, nur der fehlende
    Auslöse-Zweig war das Problem."""
    strong = _grundlast_rule(name="stark", action=Action(device="circulation-main", output=90.0))
    important = _rule(
        name="wichtig",
        trigger=Trigger(key="temperature", continuous=True),
        action=Action(device="circulation-main", output=55.0),
        priority=Priority.CRITICAL,
    )
    state = _state(devices={"circulation-main": _circulation_snapshot(output=0.0)})
    result = _engine().evaluate_rules([(None, strong), (None, important)], state)
    assert result.actions[0].automation_name == "wichtig"
    assert result.actions[0].output == 55.0


# ── Fehlerisolation je Regel (WP-381) ─────────────────────────────────────────────


def test_a_failing_rule_does_not_block_the_others_in_the_same_batch() -> None:
    """Kernsicherheitseigenschaft von WP-381: ein Programmfehler in einer Regel darf
    nicht die Auswertung der übrigen Regeln desselben Grows verhindern — insbesondere
    nicht die von Temperatur/Feuchte (Spec §2, Safety First).

    Der Fehler wird über eine `RuleEngine`-Unterklasse erzwungen, die `_evaluate_one`
    für eine einzelne, namentlich benannte Regel scheitern lässt und für jede andere
    unverändert delegiert — das steht stellvertretend für jede künftige Regelform oder
    jeden Programmfehler, der die Engine überrascht, nicht nur die bereits behobene
    `continuous`-Lücke selbst."""

    class SurprisingEngine(RuleEngine):
        def _evaluate_one(
            self, row: Automation | None, rule: Rule, state: GrowState
        ) -> list[ProposedAction | SkippedRule]:
            if rule.name == "kaputt":
                raise RuntimeError("unerwartete Regelform")
            return super()._evaluate_one(row, rule, state)

    working = _rule(name="funktioniert", action=Action(device="exhaust-main", output=70.0))
    broken = _grundlast_rule(name="kaputt")

    devices = {"exhaust-main": _snapshot(output=40.0), "circulation-main": _circulation_snapshot()}
    state = _state(humidity=65.0, devices=devices)
    engine = SurprisingEngine(session=None, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]
    result = engine.evaluate_rules([(None, broken), (None, working)], state)

    assert [a.automation_name for a in result.actions] == ["funktioniert"]
    errors = [item for item in result.skipped if item.skip is Skip.EVALUATION_ERROR]
    assert len(errors) == 1
    assert errors[0].automation_name == "kaputt"
    assert "RuntimeError" in (errors[0].detail or "")
    assert "unerwartete Regelform" in (errors[0].detail or "")


# ── Halten bis zur Freigabeschwelle (WP-433) ────────────────────────────────────


def _feuchte_mit_halten(release: float | None = 59.0) -> Rule:
    return _rule(
        name="feuchte-hoch",
        trigger=Trigger(key="humidity", threshold=Threshold(above=62.0, release=release)),
        action=Action(device="exhaust-main", output=90.0),
        priority=Priority.HIGH,
    )


def _pid_ersatz() -> Rule:
    """Steht für den Temperaturregler: schlägt in jedem Zyklus etwas vor (hier: 0 %)."""
    return _rule(
        name="temperatur-pid",
        trigger=Trigger(key="temperature", threshold=Threshold(above=0.0)),
        action=Action(device="exhaust-main", output=0.0),
    )


def test_the_rule_keeps_the_output_while_the_value_is_between_release_and_threshold() -> None:
    """Der `site-001`-Fall: die Feuchte fällt durch die laufende Abluft knapp unter 62 %.
    Ohne Halten verstummt die Regel, und der Temperaturregler dreht die Abluft auf 0 %."""
    regeln = [(None, _pid_ersatz()), (None, _feuchte_mit_halten())]
    state = _state(humidity=60.5, devices={"exhaust-main": _snapshot(output=90.0)})

    result = _engine().evaluate_rules(regeln, state)

    assert result.actions == [], "der Temperaturregler darf die Abluft nicht zurückdrehen"
    held = next(item for item in result.skipped if item.skip is Skip.HELD)
    assert held.automation_name == "feuchte-hoch"


def test_without_release_the_same_situation_lets_the_other_rule_win() -> None:
    """Das bisherige Verhalten bleibt für Regeln ohne `release` unverändert."""
    regeln = [(None, _pid_ersatz()), (None, _feuchte_mit_halten(release=None))]
    state = _state(humidity=60.5, devices={"exhaust-main": _snapshot(output=90.0)})

    result = _engine().evaluate_rules(regeln, state)

    assert [a.automation_name for a in result.actions] == ["temperatur-pid"]
    assert result.actions[0].output == 0.0


def test_the_rule_lets_go_once_the_value_reaches_release() -> None:
    regeln = [(None, _pid_ersatz()), (None, _feuchte_mit_halten())]
    state = _state(humidity=58.5, devices={"exhaust-main": _snapshot(output=90.0)})

    result = _engine().evaluate_rules(regeln, state)

    assert [a.automation_name for a in result.actions] == ["temperatur-pid"]


def test_the_rule_does_not_hold_an_output_it_does_not_own() -> None:
    """Steht die Abluft nicht auf 90 % (ein Mensch hat sie verstellt), holt die Regel sie nicht
    gegen dessen Willen zurück, nur weil die Feuchte noch zwischen den Schwellen liegt."""
    state = _state(humidity=60.5, devices={"exhaust-main": _snapshot(output=20.0)})

    result = _engine().evaluate_rules([(None, _feuchte_mit_halten())], state)

    assert result.actions == []
    assert _skip(result) is Skip.TRIGGER_NOT_MET


def test_crossing_the_threshold_still_fires_normally_with_release() -> None:
    state = _state(humidity=63.0, devices={"exhaust-main": _snapshot(output=20.0)})

    result = _engine().evaluate_rules([(None, _feuchte_mit_halten())], state)

    assert result.actions[0].output == 90.0
    assert "wird gehalten" not in result.actions[0].reason


def test_a_held_rule_explains_itself_in_the_reason() -> None:
    """Fürs Audit: warum bleibt die Abluft auf 90 %, obwohl die Schwelle nicht überschritten ist."""
    state = _state(humidity=60.5, devices={"exhaust-main": _snapshot(output=90.0)})
    engine = _engine()
    outcome = engine._evaluate_for_device(  # noqa: SLF001
        None,
        _feuchte_mit_halten(),
        state,
        "exhaust-main",
        (None, "feuchte-hoch"),
    )
    assert getattr(outcome, "asserted_only", False) is True
    assert "wird gehalten" in getattr(outcome, "reason", "")
    assert getattr(outcome, "inputs", {}).get("holding") is True
