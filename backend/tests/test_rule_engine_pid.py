"""Stetige Regelung in der Automationsengine (Spec §20, §12).

Die Rechnung selbst steht in `test_pid.py`. Hier geht es um die Einbindung: woher der
Zielwert kommt, was ohne Zielwert passiert, wie der Reglerzustand über Zyklen
transportiert wird, und dass eine Probeauswertung den laufenden Regler nicht anfasst.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from automation.engine import EvaluationResult, GrowState, RuleEngine, Skip
from automation.models import Automation, Priority
from automation.pid import Direction, PidConfig, PidState
from automation.rules import Action, Conditions, Constraints, Hysteresis, LightState, Rule, Trigger
from devices.manager import DeviceSnapshot
from devices.schemas import DeviceCapabilities, DeviceHealth, DeviceState, HealthStatus
from sensors.metrics import TargetRange

NOW = datetime(2026, 8, 1, 19, 30, tzinfo=UTC)


def _snapshot(
    output: float = 0.0, max_output: float = 100.0, output_step: float | None = None
) -> DeviceSnapshot:
    return DeviceSnapshot(
        device_id="exhaust-main",
        name="Abluft",
        type="exhaust",
        driver_type="simulation",
        grow_id=None,
        zone_id=None,
        enabled=True,
        state=DeviceState(power=output > 0.0, output=output),
        capabilities=DeviceCapabilities(
            dimming=True,
            min_output=0.0,
            max_output=100.0,
            control_modes=("on_off", "percent"),
            output_step=output_step,
        ),
        health=DeviceHealth(status=HealthStatus.OK),
        min_output=0.0,
        max_output=max_output,
        driver_error=None,
    )


def _state(
    temperature: float = 26.2,
    targets: dict[str, TargetRange] | None = None,
    now: datetime = NOW,
    output: float = 0.0,
    max_output: float = 100.0,
    phase: str | None = "flowering",
    output_step: float | None = None,
) -> GrowState:
    if targets is None:
        targets = {"temperature": TargetRange(minimum=22.0, target=25.0, maximum=28.0)}
    return GrowState(
        now=now,
        sensors={("temperature", "canopy"): temperature},
        metrics={},
        devices={
            "exhaust-main": _snapshot(output=output, max_output=max_output, output_step=output_step)
        },
        phase=phase,
        lights=LightState.ON,
        targets=targets,
    )


def _rule(**pid: object) -> Rule:
    config: dict[str, object] = {"direction": Direction.INVERSE, "kp": 30.0}
    config.update(pid)
    return Rule(
        name="temperatur-pid",
        trigger=Trigger(key="temperature", zone="canopy", continuous=True),
        action=Action(device="exhaust-main", pid=PidConfig(**config)),
        cooldown_s=0,
    )


def _row(controller_state: dict[str, object] | None = None) -> Automation:
    """Eine Automation-Zeile ohne Datenbank — die Engine braucht nur die Felder."""
    row = Automation(
        id="pid-1",
        name="temperatur-pid",
        enabled=True,
        trigger={},
        conditions={},
        action={},
        constraints={},
        hysteresis={},
        cooldown_s=0,
        priority=Priority.NORMAL,
        controller_state=controller_state or {},
    )
    return row


def _evaluate(rule: Rule, state: GrowState, row: Automation | None = None) -> EvaluationResult:
    engine = RuleEngine(session=None, clock=None, devices=None, metrics=None)  # type: ignore[arg-type]
    return engine.evaluate_rules([(row, rule)], state)


def _skip(result: EvaluationResult) -> Skip:
    assert result.skipped, "keine übersprungene Regel"
    return result.skipped[0].skip


# ── Zielwert ──────────────────────────────────────────────────────────────────


def test_the_target_comes_from_the_running_phase() -> None:
    """Spec §12: Zielwerte stehen in der Phase, nicht in der Regel."""
    result = _evaluate(_rule(), _state(temperature=26.2), _row())
    assert len(result.actions) == 1
    action = result.actions[0]
    assert action.output > 0.0
    assert action.inputs["target"] == 25.0


def test_a_different_phase_target_gives_a_different_output() -> None:
    """Gegenprobe: der Zielwert wirkt wirklich und ist nicht fest verdrahtet."""
    warm = _evaluate(
        _rule(),
        _state(temperature=26.2, targets={"temperature": TargetRange(target=26.0)}),
        _row(),
    )
    cool = _evaluate(
        _rule(),
        _state(temperature=26.2, targets={"temperature": TargetRange(target=22.0)}),
        _row(),
    )
    assert cool.actions[0].output > warm.actions[0].output


def test_without_a_target_the_controller_does_nothing() -> None:
    """Einen Zielwert zu erfinden wäre genau das, was Spec §12 verbietet."""
    result = _evaluate(_rule(), _state(targets={}), _row())
    assert _skip(result) is Skip.NO_TARGET


def test_a_range_without_a_target_value_is_not_enough() -> None:
    """min/max allein sagen nicht, wohin geregelt werden soll."""
    result = _evaluate(
        _rule(),
        _state(targets={"temperature": TargetRange(minimum=22.0, maximum=28.0)}),
        _row(),
    )
    assert _skip(result) is Skip.NO_TARGET


# ── Zustand über Zyklen ───────────────────────────────────────────────────────


def test_the_controller_state_is_handed_back_for_persisting() -> None:
    result = _evaluate(_rule(), _state(), _row())
    assert "pid-1" in result.controller_states
    assert "pid" in result.controller_states["pid-1"]
    assert "at" in result.controller_states["pid-1"]


def test_the_state_is_also_handed_back_when_nothing_is_set() -> None:
    """Sonst kommt der Regler nie über sein Sample-Intervall: die verstrichene Zeit
    würde bei jedem Zyklus verloren gehen."""
    row = _row({"pid": PidState().as_json(), "at": NOW.isoformat()})
    result = _evaluate(_rule(sample_interval_s=600.0), _state(now=NOW + timedelta(seconds=30)), row)
    assert _skip(result) is Skip.CONTROLLER_HOLD
    assert result.controller_states["pid-1"]["pid"]["elapsed_s"] == pytest.approx(30.0)


def test_the_interval_accumulates_across_evaluations() -> None:
    """Der Scheduler läuft schneller als der Regler — das darf ihn nicht anhalten."""
    rule = _rule(sample_interval_s=120.0)
    row = _row()
    now = NOW
    for _ in range(4):
        result = _evaluate(rule, _state(now=now), row)
        row.controller_state = result.controller_states["pid-1"]
        now += timedelta(seconds=30)

    assert not result.actions, "vor 120 s darf nichts gestellt werden"
    final = _evaluate(rule, _state(now=now), row)
    assert final.actions, "nach 120 s muss der Regler stellen"


def test_an_unreadable_stored_state_does_not_stop_the_controller() -> None:
    result = _evaluate(_rule(), _state(), _row({"pid": "kaputt", "at": "vorgestern"}))
    assert result.actions, "der Regler muss trotzdem regeln"


# ── Probeauswertung ───────────────────────────────────────────────────────────


def test_a_rule_without_a_row_produces_no_state_to_persist() -> None:
    """`POST /automations/evaluate` rechnet auch noch nicht gespeicherte Regeln durch —
    dabei darf nichts geschrieben werden."""
    result = _evaluate(_rule(), _state(), None)
    assert result.controller_states == {}
    assert result.actions, "die Auswertung selbst muss trotzdem funktionieren"


# ── Grenzen und Bedingungen ───────────────────────────────────────────────────


def test_the_device_limit_caps_the_controller_output() -> None:
    """Gerätegrenzen gelten auch für einen Regler — er kennt sie selbst nicht."""
    result = _evaluate(_rule(kp=100.0), _state(temperature=40.0, max_output=60.0), _row())
    assert result.actions[0].output == 60.0


def test_conditions_are_checked_before_the_controller_runs() -> None:
    """Sonst lädt der Integrator sich auf, während die Regel gar nicht gelten soll —
    und beim Zutreffen der Bedingung springt der Ausgang."""
    rule = Rule(
        name="nur-bei-licht",
        trigger=Trigger(key="temperature", zone="canopy", continuous=True),
        conditions=Conditions(lights=LightState.OFF),
        action=Action(device="exhaust-main", pid=PidConfig(direction=Direction.INVERSE, kp=30.0)),
        cooldown_s=0,
    )
    row = _row()
    result = _evaluate(rule, _state(), row)
    assert _skip(result) is Skip.CONDITION_NOT_MET
    assert result.controller_states == {}, "ein nicht laufender Regler schreibt nichts"


def test_an_unchanged_output_is_not_proposed() -> None:
    """Ein Vorschlag, der nichts ändert, würde nur das Audit Log füllen."""
    settled = _evaluate(_rule(), _state(temperature=26.2), _row())
    output = settled.actions[0].output
    again = _evaluate(_rule(), _state(temperature=26.2, output=output), _row())
    assert _skip(again) is Skip.NO_CHANGE


def test_a_change_below_the_device_step_does_not_count_as_a_command() -> None:
    """WP-482: ein gestuftes Gerät (z. B. eine AC-Infinity-Abluft mit zehn Stufen)
    soll nicht für jede Kleinstverstellung neu angesteuert werden — derselbe
    Verschleissschutz, den früher allein die Totzone der Messgrösse trug."""
    settled = _evaluate(_rule(), _state(temperature=26.2, output_step=10.0), _row())
    output = settled.actions[0].output

    # 0,1 °C bei kp=30 verschiebt den Ausgang um etwa 3 Punkte — unter der halben
    # Gerätestufe (5), also keine neue Aktion wert.
    nudged = _evaluate(
        _rule(),
        _state(temperature=26.1, output=output, output_step=10.0),
        _row(),
    )
    assert _skip(nudged) is Skip.NO_CHANGE


def test_no_change_does_not_let_the_internal_state_drift_from_the_device() -> None:
    """Der zweite Fund am echten Vorfall vom 22.09.2026 (WP-482): ohne diese Korrektur
    weicht `last_output` im gespeicherten Reglerzustand bei jedem `NO_CHANGE`-Zyklus
    vom tatsächlich angewandten Ausgang ab — der interne, laufend neu gerechnete Wert
    driftet weg, obwohl am Gerät gar nichts befohlen wurde. Beim nächsten Zyklus hält
    das Anti-Windup dann fälschlich an (`not_following`), weil es genau diese
    Abweichung als „Gerät folgt nicht" liest, und der Integrator kommt nie mehr aus
    einer Sättigung heraus."""
    rule = _rule(kp=0.1, ki=0.4)
    row = _row(
        {"pid": PidState(integral=250.0, last_output=100.0).as_json(), "at": NOW.isoformat()}
    )

    # Der Messwert liegt knapp auf der guten Seite des Ziels (24,9 statt 25,0) — die
    # Abweichung ist negativ, klein genug, dass die ersten beiden Zyklen unter der
    # halben Geräteschrittweite (10) bleiben und als `NO_CHANGE` übersprungen werden,
    # aber der I-Anteil muss trotzdem jeden Zyklus sinken.
    now = NOW
    integral_verlauf = [250.0]
    for _ in range(2):
        now += timedelta(seconds=60)
        result = _evaluate(
            rule,
            _state(temperature=24.9, now=now, output=100.0, output_step=10.0),
            row,
        )
        assert _skip(result) is Skip.NO_CHANGE
        row.controller_state = result.controller_states["pid-1"]
        assert row.controller_state["pid"]["last_output"] == pytest.approx(
            100.0
        ), "last_output darf ohne Versand nicht vom angewandten Ausgang abweichen"
        integral_verlauf.append(row.controller_state["pid"]["integral"])

    assert integral_verlauf == sorted(integral_verlauf, reverse=True), (
        "der I-Anteil muss auch über NO_CHANGE-Zyklen hinweg durchgehend sinken — "
        "eine fälschlich ausgelöste `not_following`-Sperre würde ihn dazwischen anhalten"
    )
    assert integral_verlauf[-1] < integral_verlauf[0]

    # Ein Zyklus mit einer echten, grossen Abweichung auf der guten Seite (deutlich
    # kühler als das Ziel) muss trotzdem normal nach unten stellen — das Anti-Windup
    # darf durch die vorangegangenen NO_CHANGE-Zyklen nicht fälschlich ausgelöst
    # worden sein (sonst bliebe der Ausgang bei 100 % hängen, wie am echten Vorfall).
    now += timedelta(seconds=60)
    result = _evaluate(rule, _state(temperature=20.0, now=now, output=100.0, output_step=10.0), row)
    assert result.actions, "eine echte Abweichung muss trotz vorheriger NO_CHANGE-Zyklen stellen"
    assert result.actions[0].output < 100.0


# ── Bestätigungssperre gegen einen Grenzzyklus (WP-500) ───────────────────────


def test_confirm_cycles_zero_sends_immediately_like_before() -> None:
    """Vorgabe `confirm_cycles=0`: keine Verhaltensänderung gegenüber vorher."""
    result = _evaluate(_rule(confirm_cycles=0), _state(temperature=30.0, output_step=10.0), _row())
    assert result.actions, "ohne Bestätigungssperre geht eine echte Abweichung sofort raus"


def test_confirm_cycles_withholds_a_single_outlier() -> None:
    """Ein einzelner Zyklus, der eine Änderung anfordert, reicht bei
    `confirm_cycles=2` noch nicht — genau der Fall, der am echten Befeuchter
    (WP-500) alle 1-3 Minuten neu schaltete, obwohl die Feuchte innerhalb der
    Totzone lag."""
    result = _evaluate(_rule(confirm_cycles=2), _state(temperature=30.0, output_step=10.0), _row())
    assert _skip(result) is Skip.NO_CHANGE


def test_confirm_cycles_sends_after_the_required_number_of_matching_cycles() -> None:
    """Fordert derselbe Ausgang zweimal hintereinander an, wird er beim zweiten Mal
    tatsächlich verschickt — ein anhaltender Bedarf, kein Ausreisser."""
    rule = _rule(confirm_cycles=2)
    row = _row()

    first = _evaluate(rule, _state(temperature=30.0, now=NOW, output_step=10.0), row)
    assert _skip(first) is Skip.NO_CHANGE
    row.controller_state = first.controller_states["pid-1"]

    second = _evaluate(
        rule,
        _state(temperature=30.0, now=NOW + timedelta(seconds=60), output_step=10.0),
        row,
    )
    assert second.actions, "zwei übereinstimmende Zyklen müssen die Sperre lösen"


def test_confirm_cycles_survives_too_soon_ticks_between_real_cycles() -> None:
    """Fund vom 26.09.2026, live am Befeuchter beobachtet: der Scheduler tickt alle
    10 s (`automation/scheduler.py`), der Regler rechnet aber nur alle 60 s neu
    (`sample_interval_s`) — dazwischen liegen mehrere `Hold.TOO_SOON`-Zyklen. Der
    unbedingte Zustandsschreib-Aufruf am Anfang von `_evaluate_pid` lief auch für
    diese Zwischenzyklen und liess dabei ursprünglich den `confirm`-Zustand weg —
    das löschte den gerade erst gesetzten Zähler, bevor der nächste echte Zyklus ihn
    lesen konnte. Der Zähler kam dadurch nie über 1 hinaus, eine nötige Änderung wurde
    **nie** bestätigt und **nie** verschickt (am echten Gerät: der Befeuchter blieb
    trotz weit über dem Zielband liegender Feuchte auf 10 % hängen)."""
    rule = _rule(confirm_cycles=2)
    row = _row()

    first = _evaluate(rule, _state(temperature=30.0, now=NOW, output_step=10.0), row)
    assert _skip(first) is Skip.NO_CHANGE
    row.controller_state = first.controller_states["pid-1"]
    assert row.controller_state["confirm"] == {"output": pytest.approx(100.0), "cycles": 1}

    # Mehrere Zwischenzyklen, deutlich unter dem 60-Sekunden-Sample-Intervall — genau
    # das Muster aus dem 10-Sekunden-Scheduler.
    now = NOW
    for _ in range(4):
        now += timedelta(seconds=10)
        too_soon = _evaluate(rule, _state(temperature=30.0, now=now, output_step=10.0), row)
        assert (
            _skip(too_soon) is Skip.CONTROLLER_HOLD
        ), "noch nicht dran — das Sample-Intervall greift"
        row.controller_state = too_soon.controller_states["pid-1"]
        assert row.controller_state["confirm"] == {
            "output": pytest.approx(100.0),
            "cycles": 1,
        }, "ein Zwischenzyklus darf den Bestätigungszähler nicht löschen"

    now += timedelta(seconds=20)  # insgesamt 60 s seit dem ersten Zyklus
    second = _evaluate(rule, _state(temperature=30.0, now=now, output_step=10.0), row)
    assert second.actions, (
        "der zweite echte Zyklus muss die Sperre lösen, auch wenn dazwischen mehrere "
        "Scheduler-Ticks lagen"
    )


def test_confirm_cycles_resets_when_the_requested_output_changes() -> None:
    """Ein Grenzzyklus wechselt bei jedem Schritt die Richtung (WP-500-Befund am
    echten Gerät: Feuchte schiesst über das Ziel, der nächste Zyklus fordert das
    Gegenteil). Ein abweichender zweiter Zyklus darf den ersten daher nicht
    bestätigen — sonst löst die Sperre trotzdem bei jedem Wackeln aus."""
    rule = _rule(confirm_cycles=2)
    row = _row()

    first = _evaluate(rule, _state(temperature=30.0, now=NOW, output_step=10.0), row)
    assert _skip(first) is Skip.NO_CHANGE
    row.controller_state = first.controller_states["pid-1"]

    # Andere, aber weiterhin deutlich von 0 verschiedene Abweichung -> ein anderer
    # angeforderter Ausgang (90 statt 100 bei kp=30, target=25), nicht bloss ein
    # Zurückfallen auf den unveränderten Ausgang.
    second = _evaluate(
        rule,
        _state(temperature=28.0, now=NOW + timedelta(seconds=60), output_step=10.0),
        row,
    )
    assert _skip(second) is Skip.NO_CHANGE, "der neue Wert startet seinen eigenen Zähler bei 1"
    row.controller_state = second.controller_states["pid-1"]

    third = _evaluate(
        rule,
        _state(temperature=28.0, now=NOW + timedelta(seconds=120), output_step=10.0),
        row,
    )
    assert third.actions, "erst zwei Zyklen mit demselben angeforderten Ausgang lösen die Sperre"


def test_confirm_cycles_keeps_last_output_at_the_applied_value_while_pending() -> None:
    """Wie beim reinen Rundungsfilter (WP-482): solange kein Befehl rausgeht, darf
    `last_output` im gespeicherten Zustand nicht vom tatsächlich angewandten Ausgang
    abweichen, sonst hält das Anti-Windup beim nächsten Zyklus fälschlich an."""
    result = _evaluate(
        _rule(confirm_cycles=3),
        _state(temperature=30.0, output=0.0, output_step=10.0),
        _row(),
    )
    assert _skip(result) is Skip.NO_CHANGE
    assert result.controller_states["pid-1"]["pid"]["last_output"] == pytest.approx(0.0)


def test_confirm_cycles_freezes_the_integral_while_pending() -> None:
    """Fund vom 26.09.2026, live beobachtet: ohne diese Korrektur rechnet `pid.step()`
    während des Wartens auf Bestätigung ganz normal weiter, obwohl gar nichts verschickt
    wird — der I-Anteil summiert sich über mehrere zurückgehaltene Zyklen auf und
    schlägt beim endlichen Bestätigen mit einem viel größeren Ausgang durch, als die
    tatsächliche Abweichung rechtfertigt (am echten Befeuchter: Ausschläge 57–76 %
    statt der vorherigen 55–60 %, nachdem der reine Zähler-Fix schon behoben war)."""
    rule = _rule(kp=5.0, ki=1.0, confirm_cycles=3)
    row = _row()

    now = NOW
    integrale = []
    for _ in range(3):
        now += timedelta(seconds=60)
        result = _evaluate(rule, _state(temperature=30.0, now=now, output_step=10.0), row)
        row.controller_state = result.controller_states["pid-1"]
        integrale.append(row.controller_state["pid"]["integral"])

    assert integrale[0] == pytest.approx(
        0.0
    ), "der erste zurückgehaltene Zyklus darf nicht integrieren"
    assert integrale[1] == pytest.approx(
        0.0
    ), "auch ein zweiter zurückgehaltener Zyklus darf den I-Anteil nicht weiter aufsummieren"
    # Genau ein Zyklus: Abweichung 5 * dt 60s * ki 1.0 = 300 — ohne die Korrektur wären
    # es die Summe dreier zurückgehaltener Zyklen (900), nicht nur einer.
    assert integrale[2] == pytest.approx(
        300.0
    ), "nur ein Zyklus darf eingerechnet sein, nicht drei aufsummierte"


# ── Erklärung ─────────────────────────────────────────────────────────────────


def test_the_reason_names_measurement_target_and_the_three_parts() -> None:
    """Spec §2: eine automatische Aktion muss begründet sein. Bei einem Regler heisst
    das, dass die Zahl nachrechenbar ist."""
    result = _evaluate(_rule(ki=0.1, kd=5.0), _state(temperature=26.2), _row())
    reason = result.actions[0].reason
    assert "26.2" in reason
    assert "25" in reason
    assert "P " in reason and "I " in reason and "D " in reason


def test_the_inputs_carry_the_controller_parts() -> None:
    """Damit die Wirkungsmessung (§51) und die Oberfläche sie zeigen können."""
    result = _evaluate(_rule(ki=0.1), _state(), _row())
    inputs = result.actions[0].inputs
    assert set(inputs) >= {"pid_error", "pid_p", "pid_i", "pid_d", "pid_saturated", "target"}


# ── Anti-Windup gegen die Safety Policy (Spec §3, §34) ────────────────────────


def test_a_blocked_proposal_does_not_wind_up_the_integrator() -> None:
    """Bei Autonomie-Level 0 kommt kein Vorschlag an der Hardware an. Ohne
    Rückmeldung lädt sich der Integrator währenddessen auf — und beim Anheben des
    Levels springt der Ausgang. Gefunden am laufenden Stack, nicht im Test.
    """
    rule = _rule(ki=1.0)
    row = _row()
    now = NOW
    for _ in range(15):
        # Die Uhr muss laufen, sonst kommt der Regler nie über sein Sample-Intervall
        # und der Test prüft nichts.
        result = _evaluate(rule, _state(temperature=27.0, output=35.0, now=now), row)
        row.controller_state = result.controller_states["pid-1"]
        now += timedelta(seconds=60)

    integral = row.controller_state["pid"]["integral"]
    assert integral > 0.0, "sonst hat der Regler gar nicht gerechnet und der Test prüft nichts"
    assert integral < 200.0, "ein Zyklus darf hineinlaufen, fünfzehn nicht"


def test_a_following_device_keeps_the_integrator_running() -> None:
    """Gegenprobe: die Rückmeldung darf den I-Anteil nicht dauerhaft abwürgen."""
    rule = _rule(kp=1.0, ki=0.5)
    row = _row()
    integrals: list[float] = []
    output = 0.0
    now = NOW
    for _ in range(3):
        result = _evaluate(rule, _state(temperature=25.5, output=output, now=now), row)
        row.controller_state = result.controller_states["pid-1"]
        integrals.append(row.controller_state["pid"]["integral"])
        if result.actions:
            output = result.actions[0].output
        now += timedelta(seconds=60)

    assert integrals[-1] > integrals[0]


# ── Statusbericht für den Wächter (WP-467) ────────────────────────────────────


def test_a_saturated_controller_is_reported_in_the_status() -> None:
    """Der Wächter aus WP-467 braucht den Zustand auch dann, wenn der Ausgang sich nicht
    mehr ändert — genau dann entsteht nämlich kein Audit-Eintrag, und der Vorfall aus
    WP-466 blieb 15 Stunden unsichtbar."""
    result = _evaluate(_rule(), _state(temperature=29.5, output=100.0), _row())
    assert len(result.controllers) == 1
    status = result.controllers[0]
    assert status.saturated is True, "Kp=30 mal 4,5 K sind 135 % — mehr als das Gerät hergibt"
    assert status.device_id == "exhaust-main"
    assert status.target == 25.0
    assert status.output == 100.0


def test_a_controller_with_room_to_move_is_not_saturated() -> None:
    result = _evaluate(_rule(), _state(temperature=25.2, output=10.0), _row())
    assert len(result.controllers) == 1
    assert result.controllers[0].saturated is False


def test_a_base_load_from_constraints_does_not_change_the_saturation_status() -> None:
    """WP-469: die Abluft-Grundlast hebt nur den tatsächlich gesendeten Ausgang an
    (`Constraints.min_output`) — der PID selbst kennt sie nicht (`PidConfig.minimum`
    bleibt 0). WP-467s Wächter liest `ControllerStatus.saturated`, und der kommt allein
    aus dem PID; die Grundlast darf daran nichts ändern (sonst brächte eine eigentlich
    harmlose Grundlast einen neuen Fall von unnötigem Alarm mit).

    **Nicht Teil dieses Tests, aber dabei entdeckt:** `saturated` unterscheidet nicht,
    ob der Regler unten oder oben am Anschlag steht — ein Regler, der komfortabel unter
    dem Ziel ruht, zählt in der heutigen Rechnung genauso als „gesättigt" wie einer, der
    gegen eine physikalische Grenze kämpft. Das gilt unabhängig von dieser Änderung
    bereits mit `PidConfig.minimum=0` und ist als eigener Befund vermerkt (WP-470).
    """

    def _rule_with(min_output: float | None) -> Rule:
        return Rule(
            name="temperatur-pid",
            trigger=Trigger(key="temperature", zone="canopy", continuous=True),
            action=Action(
                device="exhaust-main",
                pid=PidConfig(direction=Direction.INVERSE, kp=30.0, tolerance=0.3),
            ),
            constraints=Constraints(min_output=min_output),
            cooldown_s=0,
        )

    # 24,5 °C bei Ziel 25,0 (±0,3 K Toleranz): deutlich auf der guten Seite. Startausgang
    # jeweils ungleich dem erwarteten Ergebnis, sonst überspringt die Engine (Skip.NO_CHANGE).
    ohne_grundlast = _evaluate(_rule_with(None), _state(temperature=24.5, output=5.0), _row())
    mit_grundlast = _evaluate(_rule_with(40.0), _state(temperature=24.5, output=5.0), _row())

    assert ohne_grundlast.controllers[0].saturated == mit_grundlast.controllers[0].saturated
    assert ohne_grundlast.actions[0].output == 0.0
    assert mit_grundlast.actions[0].output == 40.0, "Constraints.min_output hebt den Ausgang an"


def test_a_cycle_before_the_sample_interval_reports_no_status() -> None:
    """`Hold.TOO_SOON` sagt nichts über den Regler — stünde es als „nicht gesättigt" im
    Bericht, käme der Wächter bei einem schnelleren Scheduler nie über seine Schwelle."""
    row = _row()
    first = _evaluate(_rule(sample_interval_s=60.0), _state(temperature=28.0), row)
    row.controller_state = first.controller_states["pid-1"]

    again = _evaluate(_rule(sample_interval_s=60.0), _state(temperature=28.0), row)
    assert again.controllers == []


# ── Ein/Aus-Gerät im Dauerlauf (WP-468) ───────────────────────────────────────


def _hysteresis_rule() -> Rule:
    """Der Befeuchter aus dem Vorfall: an unter 62,12 %, aus über 68,43 %."""
    return Rule(
        name="ai:befeuchter:feuchte",
        trigger=Trigger(
            key="humidity",
            zone="canopy",
            hysteresis=Hysteresis(on_below=62.12, off_above=68.43),
        ),
        action=Action(device="exhaust-main", power=True),
        cooldown_s=0,
    )


def _humid_state(humidity: float, running: bool) -> GrowState:
    state = _state(temperature=25.0, output=100.0 if running else 0.0)
    state.sensors[("humidity", "canopy")] = humidity
    return state


def test_a_switching_device_that_keeps_running_is_reported() -> None:
    """Der Befeuchter aus WP-466 lief 15 h durch, ohne je über 68,43 % zu kommen — die
    Abluft auf Anschlag blies die Feuchte schneller raus, als er sie hob. Ohne diesen
    Bericht gäbe es dazu nichts: ein Gerät, das an bleibt, erzeugt keinen Audit-Eintrag."""
    result = _evaluate(_hysteresis_rule(), _humid_state(63.0, running=True), _row())
    assert len(result.controllers) == 1
    status = result.controllers[0]
    assert status.switching is True
    assert status.saturated is True
    assert status.target == 68.43, "Ziel ist hier die Ausschaltschwelle"
    assert status.measurement == 63.0


def test_a_switching_device_that_may_stop_is_not_reported_as_stuck() -> None:
    result = _evaluate(_hysteresis_rule(), _humid_state(70.0, running=True), _row())
    assert len(result.controllers) == 1
    assert result.controllers[0].saturated is False, "70 % liegt über der Ausschaltschwelle"


def test_a_switching_device_that_is_off_is_not_reported_as_stuck() -> None:
    result = _evaluate(_hysteresis_rule(), _humid_state(65.0, running=False), _row())
    assert len(result.controllers) == 1
    assert result.controllers[0].saturated is False
