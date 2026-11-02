"""Regelsprache (Spec §17, §18, §19)."""

from __future__ import annotations

from datetime import time

import pytest

from automation.pid import Direction, PidConfig
from automation.rules import (
    MIN_HYSTERESIS_GAP,
    Action,
    Combine,
    Conditions,
    Constraints,
    Hysteresis,
    Priority,
    Rule,
    SecondaryCondition,
    Source,
    Threshold,
    Trigger,
    rule_from_row,
    rule_to_columns,
)
from devices.models import DeviceRole

# ── Schwellen ───────────────────────────────────────────────────────────────────


def test_threshold_needs_a_direction() -> None:
    with pytest.raises(ValueError, match="above oder below"):
        Threshold()


def test_above_matches_higher_values() -> None:
    threshold = Threshold(above=62.0)
    assert threshold.matches(62.1)
    assert not threshold.matches(62.0)
    assert not threshold.matches(50.0)


def test_below_matches_lower_values() -> None:
    threshold = Threshold(below=52.0)
    assert threshold.matches(51.9)
    assert not threshold.matches(52.0)


def test_both_bounds_mean_outside_the_range() -> None:
    """`above` und `below` sind unabhängig und werden mit ODER verknüpft — die
    Ausserhalb-Bedingung, die Alerting nach Spec §38 braucht."""
    threshold = Threshold(above=28.0, below=22.0)
    assert threshold.matches(30.0)
    assert threshold.matches(20.0)
    assert not threshold.matches(25.0)
    assert not threshold.matches(28.0)
    assert not threshold.matches(22.0)


def test_both_bounds_are_described_as_or() -> None:
    assert Threshold(above=28.0, below=22.0).describe() == "über 28 oder unter 22"


# ── Hysterese (Spec §19) ────────────────────────────────────────────────────────


def test_the_example_from_the_specification() -> None:
    """Spec §19: Humidifier ON < 52 %, OFF > 57 %."""
    hysteresis = Hysteresis(on_below=52.0, off_above=57.0)

    # Aus und trocken -> einschalten.
    assert hysteresis.should_be_on(51.0, currently_on=False) is True
    # Aus und im Band -> aus bleiben. Ohne Hysterese ginge es hier an.
    assert hysteresis.should_be_on(55.0, currently_on=False) is False
    # An und im Band -> an bleiben. Genau das verhindert das Flattern.
    assert hysteresis.should_be_on(55.0, currently_on=True) is True
    # An und feucht genug -> aus.
    assert hysteresis.should_be_on(58.0, currently_on=True) is False


def test_the_inverse_form_for_extraction() -> None:
    """Abluft: an über 65 %, aus unter 60 %."""
    hysteresis = Hysteresis(on_above=65.0, off_below=60.0)
    assert hysteresis.should_be_on(66.0, currently_on=False) is True
    assert hysteresis.should_be_on(62.0, currently_on=False) is False
    assert hysteresis.should_be_on(62.0, currently_on=True) is True
    assert hysteresis.should_be_on(59.0, currently_on=True) is False


def test_the_counterexample_from_the_specification_is_refused() -> None:
    """Spec §19 nennt `ON < 55 / OFF > 55` ausdrücklich als falsch."""
    with pytest.raises(ValueError, match="Abstand"):
        Hysteresis(on_below=55.0, off_above=55.0)


def test_a_tiny_gap_does_not_count_as_hysteresis() -> None:
    """Sonst liesse sich die Pflicht mit 55.0/55.001 formal erfüllen."""
    with pytest.raises(ValueError, match="Abstand"):
        Hysteresis(on_below=55.0, off_above=55.0 + MIN_HYSTERESIS_GAP / 2)


def test_a_single_threshold_is_not_a_hysteresis() -> None:
    with pytest.raises(ValueError, match="Paar"):
        Hysteresis(on_below=52.0)
    with pytest.raises(ValueError, match="Paar"):
        Hysteresis(off_above=57.0)


def test_mixing_both_forms_is_refused() -> None:
    with pytest.raises(ValueError, match="nur eine"):
        Hysteresis(on_below=52.0, off_above=57.0, on_above=65.0, off_below=60.0)


def test_inverted_gap_is_refused() -> None:
    """`on_below=57, off_above=52` liefe auf ein negatives Band hinaus."""
    with pytest.raises(ValueError, match="Abstand"):
        Hysteresis(on_below=57.0, off_above=52.0)


def test_the_release_point_is_the_threshold_that_lets_a_running_device_stop() -> None:
    """WP-468: liegt dieser Punkt ausserhalb dessen, was die Umgebung zulässt, läuft das
    Gerät für immer — der Befeuchter aus WP-466 kam nie über 68,43 %."""
    assert Hysteresis(on_below=62.12, off_above=68.43).release_point() == 68.43
    assert Hysteresis(on_above=65.0, off_below=60.0).release_point() == 60.0


# ── Trigger ─────────────────────────────────────────────────────────────────────


def test_trigger_needs_exactly_one_form() -> None:
    with pytest.raises(ValueError, match="threshold, hysteresis, continuous oder window"):
        Trigger(key="humidity")
    with pytest.raises(ValueError, match="threshold, hysteresis, continuous oder window"):
        Trigger(
            key="humidity",
            threshold=Threshold(above=62.0),
            hysteresis=Hysteresis(on_below=52.0, off_above=57.0),
        )


def test_trigger_describes_itself() -> None:
    trigger = Trigger(key="humidity", zone="canopy", threshold=Threshold(above=62.0))
    assert trigger.describe() == "humidity in canopy über 62"


# ── Uhrzeitfenster (WP-292) ─────────────────────────────────────────────────────


def test_a_window_trigger_needs_the_clock_source() -> None:
    """Ein Zeitfenster ohne Uhr wäre eine erfundene Größe."""
    with pytest.raises(ValueError, match="window ergibt nur mit source 'clock'"):
        Trigger(key="humidity", window=(time(22, 0), time(6, 0)))


def test_a_clock_trigger_needs_continuous_or_window() -> None:
    with pytest.raises(ValueError, match="continuous oder window"):
        Trigger.model_validate({"source": Source.CLOCK})


def test_a_window_trigger_has_no_key() -> None:
    with pytest.raises(ValueError, match="keinen key"):
        Trigger(source=Source.CLOCK, key="humidity", window=(time(22, 0), time(6, 0)))


def test_a_window_trigger_describes_itself() -> None:
    trigger = Trigger(source=Source.CLOCK, window=(time(22, 0), time(6, 0)))
    assert trigger.describe() == "die Uhr zwischen 22:00 und 06:00 steht"


# ── Aktion ──────────────────────────────────────────────────────────────────────


def test_action_needs_exactly_one_effect() -> None:
    with pytest.raises(ValueError, match="genau eines"):
        Action(device="exhaust-main")
    with pytest.raises(ValueError, match="genau eines"):
        Action(device="exhaust-main", output=70.0, delta=10.0)


def test_relative_action_is_allowed() -> None:
    """Spec §17: `exhaust += 10 %`."""
    action = Action(device="exhaust-main", delta=10.0)
    assert action.delta == 10.0
    assert "um +10 Prozentpunkte" in action.describe()


def test_duration_appears_in_the_description() -> None:
    """Spec §3, Level 3: "Duration 30 minutes"."""
    action = Action(device="exhaust-main", output=55.0, duration_s=1800)
    assert "für 30 min" in action.describe()


def test_output_beyond_percent_is_refused() -> None:
    with pytest.raises(ValueError, match="less than or equal to 100"):
        Action(device="x", output=140.0)


# ── Rollen-Ziel (WP-267, „Gruppe von Geräten") ────────────────────────────────────


def test_action_needs_exactly_one_of_device_or_role() -> None:
    with pytest.raises(ValueError, match="genau eines von device oder role"):
        Action(device="exhaust-main", role=DeviceRole.EXHAUST, power=True)
    with pytest.raises(ValueError, match="genau eines von device oder role"):
        Action(power=True)


def test_a_role_target_is_accepted_with_power() -> None:
    action = Action(role=DeviceRole.EXHAUST, power=True)
    assert action.role is DeviceRole.EXHAUST
    assert action.device is None
    assert "Rolle 'exhaust'" in action.describe()


def test_a_role_target_is_accepted_with_output() -> None:
    action = Action(role=DeviceRole.CIRCULATION, output=60.0)
    assert "Rolle 'circulation' auf 60 %" in action.describe()


def test_a_role_target_rejects_pid() -> None:
    with pytest.raises(ValueError, match="role ist nur mit power oder output"):
        Action(role=DeviceRole.EXHAUST, pid=PidConfig(direction=Direction.INVERSE, kp=30.0))


def test_a_role_target_rejects_light() -> None:
    from automation.rules import LightAction

    with pytest.raises(ValueError, match="role ist nur mit power oder output"):
        Action(role=DeviceRole.LIGHT, light=LightAction())


# ── Constraints ─────────────────────────────────────────────────────────────────


def test_constraints_clamp() -> None:
    constraints = Constraints(min_output=30.0, max_output=75.0)
    assert constraints.clamp(10.0) == 30.0
    assert constraints.clamp(90.0) == 75.0
    assert constraints.clamp(50.0) == 50.0


def test_empty_constraints_do_nothing() -> None:
    assert Constraints().clamp(42.0) == 42.0


def test_inverted_constraints_are_refused() -> None:
    with pytest.raises(ValueError, match="min_output"):
        Constraints(min_output=80.0, max_output=20.0)


# ── Regel ───────────────────────────────────────────────────────────────────────


def test_the_rule_from_the_specification() -> None:
    """Das Beispiel aus Spec §18."""
    rule = Rule(
        name="humidity-control",
        trigger=Trigger(key="humidity", threshold=Threshold(above=62.0)),
        conditions=Conditions(phase="flowering"),
        action=Action(device="exhaust-main", output=70.0),
        cooldown_s=300,
        priority=Priority.HIGH,
    )
    assert rule.priority is Priority.HIGH
    assert "humidity über 62" in rule.describe()
    assert "Phase flowering" in rule.describe()


def test_a_switching_rule_without_hysteresis_is_refused() -> None:
    """Der Kern von Spec §19: eine schaltende Regel braucht getrennte Schwellen."""
    with pytest.raises(ValueError, match="Hysterese"):
        Rule(
            name="humidifier",
            trigger=Trigger(key="humidity", threshold=Threshold(below=55.0)),
            action=Action(device="humidifier-main", power=True),
        )


def test_a_switching_rule_with_hysteresis_is_accepted() -> None:
    rule = Rule(
        name="humidifier",
        trigger=Trigger(key="humidity", hysteresis=Hysteresis(on_below=52.0, off_above=57.0)),
        action=Action(device="humidifier-main", power=True),
    )
    assert rule.trigger.hysteresis is not None


def test_a_secondary_condition_needs_a_primary_hysteresis() -> None:
    """threshold/continuous/window kennen kein "aus" — ein ODER daran anzuknuepfen
    ergaebe keinen Sinn (WP-296)."""
    with pytest.raises(ValueError, match="secondary"):
        Trigger(
            key="humidity",
            threshold=Threshold(above=70.0),
            secondary=SecondaryCondition(
                key="temperature", hysteresis=Hysteresis(on_above=27.0, off_below=20.0)
            ),
        )


def test_a_secondary_condition_is_accepted_with_hysteresis() -> None:
    rule = Rule(
        name="abluft-kombiniert",
        trigger=Trigger(
            key="humidity",
            hysteresis=Hysteresis(on_above=70.0, off_below=65.0),
            secondary=SecondaryCondition(
                key="temperature", hysteresis=Hysteresis(on_above=27.0, off_below=20.0)
            ),
        ),
        action=Action(device="exhaust-main", power=True),
    )
    assert rule.trigger.secondary is not None
    assert "UND temperature" in rule.describe()


def test_a_secondary_condition_defaults_to_and_on_or_off() -> None:
    """Ohne Angabe bleibt das bestehende WP-296-Verhalten der Standard."""
    condition = SecondaryCondition(
        key="temperature", hysteresis=Hysteresis(on_above=27.0, off_below=20.0)
    )
    assert condition.combine is Combine.AND_ON_OR_OFF


def test_a_secondary_condition_can_use_or_on_and_off() -> None:
    """WP-297: Ablüfter soll auch bei reiner Hitze ohne hohe Feuchte kühlen —
    eine der beiden Bedingungen reicht zum Einschalten."""
    rule = Rule(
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
    )
    assert rule.trigger.secondary is not None
    assert rule.trigger.secondary.combine is Combine.OR_ON_AND_OFF
    assert "ODER temperature" in rule.describe()


def test_a_window_trigger_needs_a_switching_action() -> None:
    """Ausserhalb des Fensters gäbe es sonst keinen definierten Zustand."""
    with pytest.raises(ValueError, match="schaltenden Aktion"):
        Rule(
            name="steckdose-zeitfenster",
            trigger=Trigger(source=Source.CLOCK, window=(time(22, 0), time(6, 0))),
            action=Action(device="socket-main", output=100.0),
        )


def test_a_window_trigger_needs_no_hysteresis() -> None:
    """Zwei feste Grenzen, zwei Übergänge am Tag — nichts, das flattern könnte."""
    rule = Rule(
        name="steckdose-zeitfenster",
        trigger=Trigger(source=Source.CLOCK, window=(time(22, 0), time(6, 0))),
        action=Action(device="socket-main", power=True),
    )
    assert rule.trigger.window == (time(22, 0), time(6, 0))


def test_a_continuous_rule_needs_no_hysteresis() -> None:
    """Ein stetiger Stellwert erzeugt kein Schaltspiel — dort ist eine Schwelle richtig."""
    rule = Rule(
        name="exhaust",
        trigger=Trigger(key="humidity", threshold=Threshold(above=62.0)),
        action=Action(device="exhaust-main", output=70.0),
    )
    assert rule.trigger.threshold is not None


def test_conditions_describe_themselves() -> None:
    conditions = Conditions(
        phase="flowering",
        lights="off",
        time_between=(time(18, 0), time(6, 0)),
    )
    described = conditions.describe()
    assert "Phase flowering" in described
    assert "Licht off" in described
    assert "18:00–06:00" in described


def test_empty_conditions_mean_always() -> None:
    assert Conditions().describe() == "immer"


def test_unknown_field_in_a_rule_is_refused() -> None:
    with pytest.raises(ValueError, match="prioritiy"):
        Rule.model_validate(
            {
                "name": "x",
                "trigger": {"key": "humidity", "threshold": {"above": 62}},
                "action": {"device": "d", "output": 70},
                "prioritiy": "high",
            }
        )


def test_negative_cooldown_is_refused() -> None:
    with pytest.raises(ValueError, match="greater than or equal to 0"):
        Rule(
            name="x",
            trigger=Trigger(key="humidity", threshold=Threshold(above=62.0)),
            action=Action(device="d", output=70.0),
            cooldown_s=-1,
        )


# ── Umwandlung in Spalten ───────────────────────────────────────────────────────


def test_hysteresis_goes_into_its_own_column() -> None:
    """In der Tabelle liegt sie getrennt; im Schema gehört sie zum Trigger, weil sie
    eine Schwellenform ist."""
    rule = Rule(
        name="humidifier",
        trigger=Trigger(key="humidity", hysteresis=Hysteresis(on_below=52.0, off_above=57.0)),
        action=Action(device="humidifier-main", power=True),
    )
    columns = rule_to_columns(rule)
    assert columns["hysteresis"] == {"on_below": 52.0, "off_above": 57.0, "min_gap": 1.0}
    assert "hysteresis" not in columns["trigger"]
    assert columns["trigger"]["key"] == "humidity"


def test_columns_omit_unset_fields() -> None:
    rule = Rule(
        name="exhaust",
        trigger=Trigger(key="humidity", threshold=Threshold(above=62.0)),
        action=Action(device="exhaust-main", output=70.0),
    )
    columns = rule_to_columns(rule)
    assert columns["action"] == {"device": "exhaust-main", "output": 70.0}
    assert columns["hysteresis"] == {}


def test_a_window_rule_survives_the_round_trip_through_the_columns() -> None:
    """Die Uhrzeiten liegen als JSON in der Tabelle — muss verlustfrei zurückkommen."""
    rule = Rule(
        name="steckdose-zeitfenster",
        trigger=Trigger(source=Source.CLOCK, window=(time(22, 0), time(6, 0))),
        action=Action(device="socket-main", power=True),
    )
    columns = rule_to_columns(rule)
    assert columns["hysteresis"] == {}
    assert columns["trigger"]["window"] == ["22:00:00", "06:00:00"]

    class Row:
        pass

    row = Row()
    for key, value in columns.items():
        setattr(row, key, value)
    row.description = rule.description  # type: ignore[attr-defined]
    row.priority = Priority.NORMAL  # type: ignore[attr-defined]

    restored = rule_from_row(row)
    assert restored.trigger.window == (time(22, 0), time(6, 0))
    assert restored.action.power is True


def test_a_secondary_condition_survives_the_round_trip_through_the_columns() -> None:
    """`secondary` liegt verschachtelt im `trigger`-JSON, nicht in der eigenen
    `hysteresis`-Spalte — nur die oberste Hysterese wird historisch ausgelagert
    (`rule_to_columns`)."""
    rule = Rule(
        name="abluft-kombiniert",
        trigger=Trigger(
            key="humidity",
            hysteresis=Hysteresis(on_above=70.0, off_below=65.0),
            secondary=SecondaryCondition(
                key="temperature",
                hysteresis=Hysteresis(on_above=27.0, off_below=20.0),
                combine=Combine.OR_ON_AND_OFF,
            ),
        ),
        action=Action(device="exhaust-main", power=True),
    )
    columns = rule_to_columns(rule)
    assert columns["hysteresis"] == {"on_above": 70.0, "off_below": 65.0, "min_gap": 1.0}
    assert columns["trigger"]["secondary"]["hysteresis"] == {
        "on_above": 27.0,
        "off_below": 20.0,
        "min_gap": 1.0,
    }
    assert columns["trigger"]["secondary"]["combine"] == "or_on_and_off"

    class Row:
        pass

    row = Row()
    for key, value in columns.items():
        setattr(row, key, value)
    row.description = rule.description  # type: ignore[attr-defined]
    row.priority = Priority.NORMAL  # type: ignore[attr-defined]

    restored = rule_from_row(row)
    assert restored.trigger.secondary is not None
    assert restored.trigger.secondary.key == "temperature"
    assert restored.trigger.secondary.hysteresis.on_above == 27.0
    assert restored.trigger.secondary.combine is Combine.OR_ON_AND_OFF


def test_priority_ranking() -> None:
    assert Priority.CRITICAL.rank > Priority.HIGH.rank
    assert Priority.HIGH.rank > Priority.NORMAL.rank
    assert Priority.NORMAL.rank > Priority.LOW.rank


# ── Stetige Regelung (Spec §20) ────────────────────────────────────────────────


def test_a_pid_action_needs_a_continuous_trigger() -> None:
    """Hinter einer Schwelle würde der Regler genau dann abschalten, wenn er die
    Abweichung gerade abbaut."""
    with pytest.raises(ValueError, match="continuous"):
        Rule(
            name="pid",
            trigger=Trigger(key="temperature", threshold=Threshold(above=26.0)),
            action=Action(
                device="exhaust-main", pid=PidConfig(direction=Direction.INVERSE, kp=30.0)
            ),
            cooldown_s=0,
        )


def test_a_continuous_trigger_with_a_relative_change_is_refused() -> None:
    """`delta` schlägt bei jedem Zyklus erneut auf und treibt den Ausgang hoch.

    Ein **fester** Ausgang darf das (siehe der nächste Test): dort meldet die Engine
    `NO_CHANGE`, sobald er stimmt.
    """
    with pytest.raises(ValueError, match="delta"):
        Rule(
            name="immer-mehr",
            trigger=Trigger(key="temperature", continuous=True),
            action=Action(device="exhaust-main", delta=10.0),
        )


def test_a_continuous_trigger_may_set_a_base_load() -> None:
    """Die Umluft regelt nichts — sie hält die Grenzschicht am Blatt in Bewegung.

    Dafür muss sie laufen, nicht auf einen Messwert warten. Eine Schwelle dafür zu
    erfinden („über -273 °C") wäre eine Lüge im Protokoll (WP-084).
    """
    rule = Rule(
        name="umluft-grundlast",
        trigger=Trigger(key="temperature", continuous=True),
        action=Action(device="circulation-main", output=40.0),
        priority=Priority.LOW,
    )
    assert rule.action.output == 40.0


def test_a_pid_rule_must_not_have_a_cooldown() -> None:
    """Zwei Zeitschranken übereinander: welche wirkt, wäre nicht mehr ablesbar."""
    with pytest.raises(ValueError, match="cooldown_s = 0"):
        Rule(
            name="pid",
            trigger=Trigger(key="temperature", continuous=True),
            action=Action(
                device="exhaust-main", pid=PidConfig(direction=Direction.INVERSE, kp=30.0)
            ),
            cooldown_s=300,
        )


def test_a_pid_action_and_a_duration_do_not_go_together() -> None:
    """Der Rückfall auf den Zustand davor würde im nächsten Zyklus wieder aufgehoben."""
    with pytest.raises(ValueError, match="duration_s"):
        Action(
            device="exhaust-main",
            pid=PidConfig(direction=Direction.INVERSE, kp=30.0),
            duration_s=1800,
        )


def test_exactly_one_effect_including_pid() -> None:
    with pytest.raises(ValueError, match="output, delta, power, pid oder light"):
        Action(
            device="exhaust-main",
            output=70.0,
            pid=PidConfig(direction=Direction.INVERSE, kp=30.0),
        )


def test_a_pid_rule_describes_itself_readably() -> None:
    rule = Rule(
        name="temperatur-pid",
        trigger=Trigger(key="temperature", zone="canopy", continuous=True),
        action=Action(
            device="exhaust-main", pid=PidConfig(direction=Direction.INVERSE, kp=30.0, ki=0.2)
        ),
        cooldown_s=0,
    )
    text = rule.describe()
    assert "temperature in canopy vorliegt" in text
    assert "Kp=30" in text and "Ki=0.2" in text


def test_a_pid_rule_survives_the_round_trip_through_the_columns() -> None:
    """Die Regelsprache liegt als JSON in der Tabelle — eine neue Aktionsform muss
    verlustfrei durch `rule_to_columns` und `rule_from_row` gehen."""
    rule = Rule(
        name="temperatur-pid",
        trigger=Trigger(key="temperature", zone="canopy", continuous=True),
        action=Action(
            device="exhaust-main",
            pid=PidConfig(direction=Direction.INVERSE, kp=30.0, ki=0.2, kd=5.0, deadband=0.3),
        ),
        cooldown_s=0,
    )
    columns = rule_to_columns(rule)

    class Row:
        pass

    row = Row()
    for key, value in columns.items():
        setattr(row, key, value)
    row.description = rule.description  # type: ignore[attr-defined]
    row.priority = Priority.NORMAL  # type: ignore[attr-defined]

    restored = rule_from_row(row)
    assert restored.action.pid == rule.action.pid
    assert restored.trigger.continuous is True


# ── Threshold.release (WP-433) ──────────────────────────────────────────────────


def test_release_below_the_upper_threshold_is_valid() -> None:
    threshold = Threshold(above=66.0, release=63.0)
    assert threshold.holds(64.0) is True
    assert threshold.holds(63.0) is False
    assert "gehalten bis unter 63" in threshold.describe()


def test_release_above_the_lower_threshold_is_valid() -> None:
    threshold = Threshold(below=50.0, release=53.0)
    assert threshold.holds(52.0) is True
    assert threshold.holds(53.0) is False


def test_without_release_nothing_is_held() -> None:
    assert Threshold(above=66.0).holds(70.0) is False


@pytest.mark.parametrize(
    "kwargs",
    [
        {"above": 66.0, "release": 66.0},
        {"above": 66.0, "release": 70.0},
        {"below": 50.0, "release": 50.0},
        {"below": 50.0, "release": 40.0},
        {"above": 66.0, "below": 40.0, "release": 60.0},
    ],
)
def test_an_unusable_release_is_rejected(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        Threshold(**kwargs)
