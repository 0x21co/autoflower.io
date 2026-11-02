"""PID-Regler (Spec §20).

Der Regler ist eine reine Rechnung — darum steht hier alles, was an ihm schiefgehen
kann, als Zahl und nicht als Simulation.
"""

from __future__ import annotations

from dataclasses import replace
from itertools import pairwise

import pytest

from automation.pid import (
    MAX_DT_FACTOR,
    Direction,
    Hold,
    PidConfig,
    PidState,
    step,
)


def exhaust(**overrides: object) -> PidConfig:
    """Abluft: mehr Ausgang senkt die Temperatur."""
    values: dict[str, object] = {
        "direction": Direction.INVERSE,
        "kp": 10.0,
        "sample_interval_s": 60.0,
    }
    values.update(overrides)
    return PidConfig(**values)


def heater(**overrides: object) -> PidConfig:
    values: dict[str, object] = {
        "direction": Direction.DIRECT,
        "kp": 10.0,
        "sample_interval_s": 60.0,
    }
    values.update(overrides)
    return PidConfig(**values)


# ── Konfiguration ─────────────────────────────────────────────────────────────


def test_a_controller_without_any_gain_is_refused() -> None:
    """Kp=Ki=Kd=0 ist kein Regler, sondern eine Regel, die nie greift."""
    with pytest.raises(ValueError, match="nie aendern"):
        exhaust(kp=0.0, ki=0.0, kd=0.0)


def test_an_inverted_output_range_is_refused() -> None:
    with pytest.raises(ValueError, match="kleiner als maximum"):
        exhaust(minimum=80.0, maximum=20.0)


def test_the_direction_has_no_default() -> None:
    """Sie ist nicht erratbar (siehe Modul-Docstring) und muss darum angegeben werden."""
    with pytest.raises(ValueError, match="direction"):
        PidConfig(kp=1.0)  # type: ignore[call-arg]


# ── Richtung ──────────────────────────────────────────────────────────────────


def test_an_exhaust_ramps_up_when_it_is_too_warm() -> None:
    result = step(exhaust(), PidState(), measurement=26.2, target=25.0, dt_s=60.0)
    assert result.output is not None
    assert result.output > 0.0, "zu warm muss bei einer Abluft mehr Ausgang bedeuten"


def test_a_heater_ramps_up_when_it_is_too_cold() -> None:
    result = step(heater(), PidState(), measurement=18.0, target=22.0, dt_s=60.0)
    assert result.output is not None
    assert result.output > 0.0


def test_a_heater_stays_down_when_it_is_too_warm() -> None:
    """Die häufigste Verwechslung: derselbe Zustand, entgegengesetzte Reaktion."""
    result = step(heater(), PidState(), measurement=26.0, target=22.0, dt_s=60.0)
    assert result.output == 0.0


def test_the_example_from_the_spec_is_reproduced() -> None:
    """Spec §20: Target 25.0 °C, Current 26.2 °C, Controller output Exhaust 47 %.

    Mit Kp ≈ 39 trifft der reine P-Anteil die 47 % aus dem Beispiel. Der Test hält
    fest, dass die Rechnung dieselbe Richtung und Größenordnung hat — nicht, dass
    genau diese Parameter richtig wären.
    """
    result = step(exhaust(kp=39.0), PidState(), measurement=26.2, target=25.0, dt_s=60.0)
    assert result.output == pytest.approx(46.8, abs=0.5)


# ── Sample-Intervall ──────────────────────────────────────────────────────────


def test_nothing_happens_before_the_sample_interval_is_up() -> None:
    result = step(exhaust(), PidState(), measurement=26.0, target=25.0, dt_s=10.0)
    assert result.output is None
    assert result.hold is Hold.TOO_SOON
    assert result.state.elapsed_s == 10.0


def test_the_interval_accumulates_across_ticks() -> None:
    """Der Scheduler darf schneller laufen als der Regler."""
    state = PidState()
    for _ in range(5):
        result = step(exhaust(), state, measurement=26.0, target=25.0, dt_s=10.0)
        state = result.state
        assert result.output is None

    result = step(exhaust(), state, measurement=26.0, target=25.0, dt_s=10.0)
    assert result.output is not None, "nach 60 s muss der Regler rechnen"
    assert result.state.elapsed_s == 0.0


def test_a_faster_scheduler_does_not_inflate_the_derivative() -> None:
    """Regression: `last_measurement` darf zwischen den Zyklen nicht mitlaufen.

    Sonst rechnet der D-Anteil die Änderung eines Ticks auf die Zeit eines ganzen
    Intervalls — der Ausgang hängt dann an der Taktrate des Schedulers.
    """
    config = exhaust(kp=0.0, ki=0.0, kd=100.0, sample_interval_s=60.0)

    # Einmal rechnen, damit `last_measurement` gesetzt ist.
    once = step(config, PidState(), measurement=25.0, target=25.0, dt_s=60.0)

    slow = step(config, once.state, measurement=26.0, target=25.0, dt_s=60.0)

    state = once.state
    for value in (25.2, 25.4, 25.6, 25.8):
        state = step(config, state, measurement=value, target=25.0, dt_s=12.0).state
    fast = step(config, state, measurement=26.0, target=25.0, dt_s=12.0)

    assert slow.output is not None
    assert fast.output is not None
    assert fast.output == pytest.approx(slow.output, abs=0.01)


# ── Totzone ───────────────────────────────────────────────────────────────────


def test_a_deviation_inside_the_deadband_is_flagged_but_still_computed() -> None:
    """Seit WP-482 friert die Totzone die Rechnung nicht mehr ein (siehe unten) — sie
    ist nur noch ein Status am fertigen Ergebnis. Ob ein Befehl verschickt wird,
    entscheidet der Aufrufer (`Skip.NO_CHANGE` in `automation/engine.py`)."""
    result = step(exhaust(deadband=0.5), PidState(), measurement=25.2, target=25.0, dt_s=60.0)
    assert result.output is not None
    assert result.hold is Hold.IN_DEADBAND


def test_the_deadband_resets_the_interval() -> None:
    """Ein Zyklus in der Totzone ist ein Zyklus — sonst rechnet der nächste mit einem
    zu grossen `dt`."""
    result = step(exhaust(deadband=0.5), PidState(), measurement=25.2, target=25.0, dt_s=60.0)
    assert result.state.elapsed_s == 0.0
    assert result.state.last_measurement == 25.2


def test_the_deadband_no_longer_freezes_a_saturated_integral() -> None:
    """Der Vorfall vom 22.09.2026 (WP-482): eine Abluft lief mit vollem Ausgang, der
    I-Anteil lief dabei auf 258 auf. Als die Temperatur zurückkam, sprang der Messwert
    binnen eines Zyklus direkt in die Totzone — vor WP-482 blieb der I-Anteil dort für
    immer stehen, und mit ihm der Ausgang bei 100 %, obwohl die Temperatur längst am
    Ziel war. Seither muss der I-Anteil auch **innerhalb** der Totzone normal
    weiterlaufen, sobald die Abweichung negativ ist (auf der guten Seite)."""
    config = exhaust(kp=20.0, ki=0.4, deadband=0.2, tolerance=0.3)
    state = PidState(integral=258.0, last_output=100.0)

    erster = step(config, state, measurement=25.25, target=25.0, dt_s=60.0, applied=100.0)
    assert erster.hold is Hold.IN_DEADBAND
    assert erster.error < 0.0, "auf der guten Seite der Kante ist die Abweichung negativ"
    assert erster.state.integral < state.integral, (
        "der I-Anteil muss auch in der Totzone abbauen, sonst bleibt der Ausgang "
        "am alten, zu hohen Wert stehen"
    )

    # Ein einzelner Zyklus baut den Riesen-Integral von 258 nicht sofort ab (der
    # Ausgang bleibt geklemmt bei 100 %) — aber nach genug Zyklen in der Totzone muss
    # er sinken. Vor WP-482 wäre er für immer bei 100 % stehengeblieben.
    for _ in range(30):
        state = erster.state
        erster = step(config, state, measurement=25.25, target=25.0, dt_s=60.0, applied=100.0)
    assert erster.output is not None and erster.output < 100.0


# ── Toleranzband (WP-466) ─────────────────────────────────────────────────────


def test_without_a_tolerance_the_controller_aims_at_the_target() -> None:
    """Vorgabe ist das alte Verhalten — sonst änderte sich jede bestehende Regel."""
    result = step(exhaust(), PidState(), measurement=25.4, target=25.0, dt_s=60.0)
    assert result.effective_target == 25.0


def test_an_exhaust_aims_at_the_upper_edge_of_the_tolerance() -> None:
    """Ein kühlendes Gerät darf den Messwert bis zur oberen Kante steigen lassen."""
    result = step(exhaust(tolerance=0.5), PidState(), measurement=25.4, target=25.0, dt_s=60.0)
    assert result.effective_target == 25.5


def test_a_heater_aims_at_the_lower_edge_of_the_tolerance() -> None:
    result = step(heater(tolerance=0.5), PidState(), measurement=22.0, target=22.0, dt_s=60.0)
    assert result.effective_target == 21.5


def test_an_exhaust_backs_off_while_it_is_cooler_than_the_edge() -> None:
    """Der Kern von WP-466: auf der guten Seite der Kante muss der Ausgang **sinken**.

    Ohne das bleibt ein Regler an der Grenze stehen, sobald der Zielpunkt physikalisch
    nicht erreichbar ist — an der Anlage: 15 Stunden Abluft auf 100 % für 0,17 K.
    """
    zu_hoch = PidState(integral=200.0, last_output=100.0)
    ohne = step(exhaust(ki=0.4), zu_hoch, measurement=25.3, target=25.0, dt_s=60.0)
    mit = step(exhaust(ki=0.4, tolerance=0.5), zu_hoch, measurement=25.3, target=25.0, dt_s=60.0)

    assert ohne.error > 0.0, "ohne Toleranz gilt 25,3 als zu warm"
    assert ohne.state.integral > zu_hoch.integral, "ohne Toleranz lädt der Integrator weiter"

    assert mit.error < 0.0, "mit Toleranz ist 25,3 kühler als nötig"
    assert mit.state.integral < zu_hoch.integral, "der Integrator muss abbauen"
    assert mit.output is not None and ohne.output is not None
    assert mit.output < ohne.output, "und der Ausgang muss darunter liegen"


def test_an_exhaust_still_ramps_up_beyond_the_edge() -> None:
    """Das Band darf die Regelung nicht abschalten, nur verschieben."""
    result = step(exhaust(tolerance=0.5), PidState(), measurement=26.8, target=25.0, dt_s=60.0)
    assert result.output is not None
    assert result.output > 0.0
    assert result.error == pytest.approx(1.3)


def test_the_deadband_sits_around_the_edge_not_around_the_target() -> None:
    """Beide Bänder sind verschiedene Dinge: die Totzone hält, das Toleranzband senkt.

    Läge die Totzone weiter um den Zielpunkt, hielte sie den Ausgang genau dort fest, wo
    das Toleranzband ihn gerade senken will.
    """
    config = exhaust(deadband=0.2, tolerance=0.5)
    am_ziel = step(config, PidState(), measurement=25.0, target=25.0, dt_s=60.0)
    an_der_kante = step(config, PidState(), measurement=25.5, target=25.0, dt_s=60.0)

    assert am_ziel.hold is None, "25,0 ist 0,5 K von der Kante entfernt — nicht in der Totzone"
    assert an_der_kante.hold is Hold.IN_DEADBAND


def _zelt(output: float) -> float:
    """Beharrungstemperatur des Zelts bei diesem Abluftausgang.

    Aus den beiden an der Anlage gemessenen Punkten (site-001, 2026-09-21): 100 %
    hielten 25,15 °C, 40 % hielten 25,32 °C. Hyperbolisch, weil die abgeführte Wärme
    mit dem Volumenstrom wächst — daraus folgt eine Grenztemperatur von 25,04 °C bei
    unendlichem Luftstrom. Sie liegt **über** dem Zielwert 25,0 °C: das Ziel ist mit
    dieser Abluft physikalisch nicht erreichbar, und genau darum geht es hier.
    """
    return 25.0367 + 11.333 / max(output, 1.0)


def _settle(config: PidConfig, *, steps: int = 3000) -> tuple[float, float]:
    """Regelkreis über `steps` Minuten fahren, Ausgang und Temperatur am Ende.

    Mit Trägheit (Zeitkonstante ~10 min), sonst folgte die Temperatur dem Ausgang
    sprunghaft und jeder Regler schwänge — das wäre ein Fehler des Modells, nicht des
    Reglers.
    """
    state = PidState()
    output = 0.0
    temperature = 25.5
    for _ in range(steps):
        temperature += (_zelt(output) - temperature) * 0.1
        result = step(
            config, state, measurement=temperature, target=25.0, dt_s=60.0, applied=output
        )
        state = result.state
        if result.output is not None:
            output = result.output
    return output, temperature


def test_an_unreachable_target_no_longer_pins_the_output() -> None:
    """Der Vorfall aus WP-466, nachgerechnet.

    Ohne Toleranz bleibt die Abluft am Anschlag, weil die Abweichung nie negativ wird.
    Mit Toleranz findet derselbe Regler von selbst den kleinsten Ausgang, der das Band
    hält — ohne Suchverfahren, allein dadurch, dass die Abweichung auf der guten Seite
    der Kante das Vorzeichen wechselt.
    """
    ohne, t_ohne = _settle(exhaust(kp=20.0, ki=0.4))
    mit, t_mit = _settle(exhaust(kp=20.0, ki=0.4, tolerance=0.5))

    assert ohne == 100.0, "ohne Toleranz klebt der Regler am Anschlag"
    assert t_ohne < 25.2

    assert mit < 50.0, "mit Toleranz reicht ein Bruchteil der Leistung"
    assert 25.0 <= t_mit <= 25.6, "und die Temperatur bleibt im Toleranzband"


def test_the_configuration_names_the_tolerance() -> None:
    assert "Toleranz ±0.5" in exhaust(tolerance=0.5).describe()
    assert "Toleranz" not in exhaust().describe()


# ── Anti-Windup ───────────────────────────────────────────────────────────────


def test_the_integral_does_not_wind_up_while_the_output_is_at_the_limit() -> None:
    """Der klassische Fehler: während der Sättigung lädt sich der Integrator auf,
    und beim Zurückkommen hängt der Ausgang minutenlang am Anschlag."""
    config = exhaust(kp=10.0, ki=1.0, maximum=100.0)
    state = PidState()
    for _ in range(30):
        state = step(config, state, measurement=40.0, target=25.0, dt_s=60.0).state

    assert state.integral < 1_000.0, "der Integrator wurde nicht angehalten"

    # Zurück auf Ziel: der Ausgang muss sofort fallen, nicht erst nach Minuten.
    result = step(config, state, measurement=25.0, target=25.0, dt_s=60.0)
    assert result.output is not None
    assert result.output < 100.0


def test_saturation_is_reported() -> None:
    result = step(exhaust(kp=100.0, ki=1.0), PidState(), measurement=40.0, target=25.0, dt_s=60.0)
    assert result.saturated
    assert "Grenze" in result.describe()


def test_the_integral_still_moves_out_of_saturation() -> None:
    """Anti-Windup heisst anhalten, nicht einfrieren: in die Gegenrichtung muss der
    Integrator sich weiter ändern können."""
    config = exhaust(kp=10.0, ki=1.0)
    state = PidState(integral=500.0)
    result = step(config, state, measurement=20.0, target=25.0, dt_s=60.0)
    assert result.state.integral < 500.0


# ── Zielwertsprung (Phasenwechsel) ────────────────────────────────────────────


def test_a_target_jump_does_not_kick_the_output() -> None:
    """Spec §12: beim Phasenwechsel springt der Zielwert.

    Mit D-Anteil auf der Regelabweichung schlägt der Ausgang bei diesem Sprung einmal
    voll aus. Auf dem Messwert gerechnet nicht — das ist der Grund für die
    Entscheidung, und dieser Test hält sie fest.
    """
    config = exhaust(kp=1.0, kd=1_000.0)
    settled = step(config, PidState(), measurement=25.0, target=25.0, dt_s=60.0)

    # Zielwert springt um 3 °C, Messwert bleibt gleich.
    after = step(config, settled.state, measurement=25.0, target=22.0, dt_s=60.0)

    assert after.derivative_term == 0.0, "der Sprung darf den D-Anteil nicht bewegen"


def test_a_measurement_change_does_move_the_derivative() -> None:
    """Gegenprobe: der D-Anteil darf nicht einfach tot sein."""
    config = exhaust(kp=0.0, ki=0.0, kd=600.0)
    settled = step(config, PidState(), measurement=25.0, target=25.0, dt_s=60.0)
    rising = step(config, settled.state, measurement=26.0, target=25.0, dt_s=60.0)
    assert rising.derivative_term > 0.0, "steigende Temperatur muss die Abluft anheben"


# ── Zeitlücken und Neustart ──────────────────────────────────────────────────


def test_a_long_gap_is_not_integrated_in_full() -> None:
    """Nach einem Ausfall ist `dt` gross. Diese Zeit in den Integrator zu geben wäre
    eine Behauptung über einen Zeitraum, in dem niemand gemessen hat."""
    config = exhaust(kp=0.0, ki=1.0, sample_interval_s=60.0)
    result = step(config, PidState(), measurement=26.0, target=25.0, dt_s=86_400.0)
    assert result.state.integral == pytest.approx(60.0 * MAX_DT_FACTOR * 1.0)


def test_time_running_backwards_skips_the_cycle() -> None:
    state = PidState(integral=42.0)
    result = step(exhaust(), state, measurement=26.0, target=25.0, dt_s=-30.0)
    assert result.output is None
    assert result.state.integral == 42.0


def test_the_state_survives_a_round_trip_through_json() -> None:
    """Ohne das fängt der Regler nach jedem Neustart bei null an, und der Ausgang
    springt — genau das soll ein Integralanteil verhindern."""
    state = PidState(integral=12.5, last_measurement=25.4, last_output=47.0, elapsed_s=30.0)
    assert PidState.from_json(state.as_json()) == state


@pytest.mark.parametrize("broken", [None, "kaputt", 42, {"integral": "viel"}, []])
def test_an_unreadable_state_starts_over_instead_of_failing(broken: object) -> None:
    """Der Zustand ist eine Optimierung, keine Wahrheit — er darf die Regelung nicht
    anhalten."""
    assert PidState.from_json(broken) == PidState()


def test_a_restart_continues_without_a_jump() -> None:
    config = exhaust(kp=10.0, ki=0.5)
    state = PidState()
    for _ in range(10):
        state = step(config, state, measurement=26.0, target=25.0, dt_s=60.0).state
    before = step(config, state, measurement=26.0, target=25.0, dt_s=60.0)

    # „Neustart": Zustand nur über JSON, wie er aus der Datenbank käme.
    restored = PidState.from_json(state.as_json())
    after = step(config, restored, measurement=26.0, target=25.0, dt_s=60.0)

    assert before.output == after.output


# ── Grenzen ───────────────────────────────────────────────────────────────────


def test_the_output_stays_inside_the_configured_range() -> None:
    config = exhaust(kp=100.0, minimum=20.0, maximum=80.0)
    high = step(config, PidState(), measurement=40.0, target=25.0, dt_s=60.0)
    low = step(config, PidState(), measurement=10.0, target=25.0, dt_s=60.0)
    assert high.output == 80.0
    assert low.output == 20.0


def test_the_explanation_names_the_three_parts() -> None:
    """Spec §2: ein PID-Ausgang ohne Aufschlüsselung ist eine Zahl, die niemand
    nachvollziehen kann."""
    result = step(
        exhaust(kp=10.0, ki=0.1, kd=5.0), PidState(), measurement=26.0, target=25.0, dt_s=60.0
    )
    text = result.describe()
    assert "Abweichung" in text
    assert "P " in text and "I " in text and "D " in text


# ── Anti-Windup von aussen (Spec §3, §34) ─────────────────────────────────────


def test_the_integral_stops_when_the_device_does_not_follow() -> None:
    """Der Ausgang des Reglers ist ein Vorschlag: die Safety Policy kann ihn blocken,
    und bei Autonomie-Level 0 kommt gar nichts an. Ohne Rückmeldung lädt sich der
    Integrator währenddessen auf, und sobald der Weg frei ist, springt der Ausgang.
    """
    config = exhaust(kp=10.0, ki=1.0)
    state = PidState()
    for _ in range(20):
        # Das Gerät steht unverändert auf 35 % — der Befehl kommt nicht an.
        state = step(config, state, measurement=27.0, target=25.0, dt_s=60.0, applied=35.0).state

    assert state.integral < 200.0, "der Integrator ist trotz blockiertem Befehl gewachsen"


def test_not_following_is_reported_as_its_own_reason() -> None:
    """Die Ursache liegt ausserhalb des Reglers — die Erklärung muss das sagen,
    sonst sucht man den Fehler in den Parametern."""
    config = exhaust(kp=10.0, ki=0.1)
    first = step(config, PidState(), measurement=25.5, target=25.0, dt_s=60.0)
    blocked = step(config, first.state, measurement=25.5, target=25.0, dt_s=60.0, applied=0.0)
    assert blocked.not_following
    assert not blocked.saturated, "hier ist nicht der Regler am Anschlag, sondern der Weg zu"
    assert "folgt dem Befehl nicht" in blocked.describe()


def test_a_device_that_follows_keeps_integrating() -> None:
    """Gegenprobe: die Rückmeldung darf den I-Anteil nicht dauerhaft abwürgen."""
    config = exhaust(kp=10.0, ki=1.0)
    first = step(config, PidState(), measurement=25.5, target=25.0, dt_s=60.0)
    assert first.output is not None
    second = step(
        config, first.state, measurement=25.5, target=25.0, dt_s=60.0, applied=first.output
    )
    assert not second.not_following
    assert second.state.integral > first.state.integral


def test_small_rounding_differences_do_not_count_as_blocked() -> None:
    """Treiber runden — 54.99 statt 55.0 darf den Integrator nicht anhalten."""
    config = exhaust(kp=10.0, ki=1.0)
    first = step(config, PidState(), measurement=25.5, target=25.0, dt_s=60.0)
    assert first.output is not None
    second = step(
        config,
        first.state,
        measurement=25.5,
        target=25.0,
        dt_s=60.0,
        applied=first.output - 0.01,
    )
    assert not second.not_following


def test_a_stepped_device_is_not_mistaken_for_a_blocked_one() -> None:
    """Ein Gerät mit grober Schrittweite (AC-Infinity-Abluft, zehn Stufen à 10
    Prozentpunkte, WP-348) rundet jeden Befehl auf die nächste Stufe — das ist kein
    ausbleibender Befehl. Ohne die höhere `follow_tolerance` hielte der Integrator bei
    jedem Zyklus fälschlich an, und eine bleibende Regelabweichung liesse sich nie
    ausregeln (live beobachtet: 60 % befohlen, „Gerät folgt dem Befehl nicht" trotz
    laufendem Lüfter)."""
    config = exhaust(kp=10.0, ki=1.0)
    step_width = 10.0
    state = PidState()
    for _ in range(5):
        result = step(
            config,
            state,
            measurement=26.5,
            target=25.0,
            dt_s=60.0,
            applied=state.last_output,
            follow_tolerance=step_width / 2.0,
        )
        assert not result.not_following, result.describe()
        # Das Gerät rundet den Befehl auf die nächste 10-%-Stufe, bevor der nächste
        # Zyklus ihn als „angewendet" zurückgemeldet bekommt.
        applied = round(result.output / step_width) * step_width if result.output else 0.0
        state = replace(result.state, last_output=applied)

    assert state.integral > 0.0, "der Integrator hätte trotz Stufenrundung wachsen müssen"


def test_without_feedback_the_controller_behaves_as_before() -> None:
    """Aufrufer ohne Rückmeldung dürfen nicht schlechter dastehen."""
    config = exhaust(kp=10.0, ki=1.0)
    first = step(config, PidState(), measurement=26.0, target=25.0, dt_s=60.0)
    second = step(config, first.state, measurement=26.0, target=25.0, dt_s=60.0)
    assert second.state.integral > first.state.integral


# ── WP-538: Ausgang, der nichts mehr bringt, wird gehalten ─────────────────────


def futile_exhaust(**overrides: object) -> PidConfig:
    """Abluft mit eingeschalteter Erkennung: 30 min ohne 0,2 K Besserung bei ≥ 80 %."""
    values: dict[str, object] = {
        "kp": 20.0,
        "ki": 0.4,
        "tolerance": 0.3,
        "maximum": 90.0,
        "futile_after_s": 1800.0,
        "futile_output": 50.0,
    }
    values.update(overrides)
    return exhaust(**values)


def _run(
    config: PidConfig,
    temperatures: list[float],
    *,
    state: PidState | None = None,
    target: float = 25.0,
) -> list:  # type: ignore[type-arg]
    """Je Minute ein Zyklus mit dem jeweiligen Messwert."""
    current = state or PidState()
    results = []
    applied: float | None = None
    for temperature in temperatures:
        result = step(
            config, current, measurement=temperature, target=target, dt_s=60.0, applied=applied
        )
        current = result.state
        if result.output is not None:
            applied = result.output
        results.append(result)
    return results


def test_the_detection_is_off_by_default() -> None:
    results = _run(exhaust(kp=20.0, ki=0.4, maximum=90.0), [27.0] * 240)
    assert not any(result.futile for result in results)
    assert results[-1].output == 90.0, "ohne Erkennung bleibt der Regler am Anschlag"


def test_an_exhaust_that_gains_nothing_is_held_back() -> None:
    """Der Vorfall vom 01.10.: 80 % und mehr, die Temperatur bleibt 1,7 K über der Kante."""
    results = _run(futile_exhaust(), [27.0] * 150)  # vor Ablauf der 3 h Höchsthaltezeit
    assert results[-1].futile is True
    assert results[-1].output == 50.0
    assert "bringt nichts" in results[-1].describe()
    assert results[-1].saturated, "der Wächter soll das Ziel weiter als unerreichbar melden"


def test_it_takes_the_configured_time_before_it_gives_up() -> None:
    results = _run(futile_exhaust(), [27.0] * 240)
    first = next(i for i, result in enumerate(results) if result.futile)
    # ~ 1 min bis zum Anschlag + 30 min Prüffenster
    assert 28 <= first <= 40


def test_a_visible_improvement_keeps_the_exhaust_working() -> None:
    """Sinkt die Temperatur spürbar, ist der hohe Ausgang wirksam."""
    verlauf = [27.0 - 0.02 * minute for minute in range(240)]  # 1,2 K in vier Stunden
    results = _run(futile_exhaust(), verlauf)
    assert not any(result.futile for result in results)


def test_the_hold_ends_when_the_edge_is_reached() -> None:
    config = futile_exhaust()
    results = _run(config, [27.0] * 120)
    assert results[-1].futile
    weiter = _run(config, [25.2] * 3, state=results[-1].state)
    assert not weiter[-1].futile
    assert weiter[-1].state.futile_s is None


def test_the_hold_ends_when_things_get_worse() -> None:
    config = futile_exhaust()
    results = _run(config, [27.0] * 120)
    assert results[-1].futile
    weiter = _run(config, [28.6], state=results[-1].state)  # 1,6 K schlechter ≥ 1,5
    assert not weiter[0].futile


def test_the_hold_ends_after_the_maximum_time_and_is_checked_again() -> None:
    config = futile_exhaust(futile_max_hold_s=3600.0)
    results = _run(config, [27.0] * 600)
    wechsel = [a.futile != b.futile for a, b in pairwise(results)]
    assert wechsel.count(True) >= 3, "halten → neu prüfen → wieder halten"


def test_the_integral_does_not_wind_up_during_the_hold() -> None:
    results = _run(futile_exhaust(), [27.0] * 120)
    integral = results[-1].state.integral
    weiter = _run(futile_exhaust(), [27.0] * 20, state=results[-1].state)
    assert weiter[-1].state.integral == pytest.approx(integral)


def _heisses_zelt(output: float) -> float:
    """Lampenwärme grösser als die Abluft: 80 % → 26,5 °C, 20 % → 26,9 °C (Messung 01./02.10.)."""
    return 26.3 + 0.8 * (1.0 - output / 100.0)


def _fahre_zelt(config: PidConfig, *, minuten: int) -> tuple[float, float]:
    state = PidState()
    output, temperature = 0.0, 26.0
    for _ in range(minuten):
        temperature += (_heisses_zelt(output) - temperature) * 0.1
        result = step(
            config, state, measurement=temperature, target=25.0, dt_s=60.0, applied=output
        )
        state = result.state
        if result.output is not None:
            output = result.output
    return output, temperature


def test_a_tent_hotter_than_the_exhaust_can_fix_does_not_keep_the_exhaust_at_the_limit() -> None:
    ohne, t_ohne = _fahre_zelt(exhaust(kp=20.0, ki=0.4, maximum=90.0, tolerance=0.3), minuten=180)
    mit, t_mit = _fahre_zelt(futile_exhaust(), minuten=180)
    assert ohne >= 80.0
    assert mit <= 50.0
    assert t_mit - t_ohne < 0.5, "der Verzicht kostet weniger als ein halbes Grad"


def test_the_new_state_survives_a_round_trip_and_old_states_still_load() -> None:
    state = PidState(
        integral=3.0, pegged_s=600.0, pegged_error=1.8, futile_s=120.0, futile_error=1.9
    )
    assert PidState.from_json(state.as_json()) == state
    alt = {"integral": 1.0, "last_measurement": 25.0, "last_output": 40.0, "elapsed_s": 0.0}
    assert PidState.from_json(alt).futile_s is None


def test_the_hold_output_must_fit_the_output_range() -> None:
    with pytest.raises(ValueError, match="futile_output"):
        futile_exhaust(futile_output=85.0)  # nicht unter futile_trigger_output (80)
