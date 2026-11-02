"""Lichtplan einer Phase (Spec §12, §20).

Reine Rechnung, darum vollständig als Zahlen prüfbar.
"""

from __future__ import annotations

from datetime import UTC, datetime, time

import pytest

from automation.lighting import LightSchedule, schedule_from


def _plan(**overrides: object) -> LightSchedule:
    values: dict[str, object] = {"on": "06:00", "off": "00:00", "ramp_min": 15}
    values.update(overrides)
    return LightSchedule.model_validate(values)


# ── Fenster ───────────────────────────────────────────────────────────────────


def test_the_window_may_cross_midnight() -> None:
    """`on: 06:00, off: 00:00` sind 18 Stunden — der häufigste Vegetativ-Plan."""
    assert _plan().lit_seconds == pytest.approx(18 * 3600)


def test_a_window_inside_one_day() -> None:
    assert _plan(on="07:00", off="19:00").lit_seconds == pytest.approx(12 * 3600)


def test_an_equal_on_and_off_is_refused() -> None:
    """24 Stunden Licht oder gar keins — beides plausibel, also nicht raten."""
    with pytest.raises(ValueError, match="24 Stunden"):
        _plan(on="06:00", off="06:00")


def test_ramps_that_do_not_fit_are_refused() -> None:
    with pytest.raises(ValueError, match="passen nicht"):
        _plan(on="07:00", off="08:00", ramp_min=40)


def test_ramps_that_exactly_fill_the_window_are_allowed() -> None:
    """Grenzfall: zwei 30-Minuten-Rampen in einer Stunde. Ein Dreieck, aber gültig."""
    plan = _plan(on="07:00", off="08:00", ramp_min=30)
    assert plan.output_at(time(7, 30)) == pytest.approx(100.0)


# ── YAML-1.1-Falle ────────────────────────────────────────────────────────────


def test_boolean_keys_from_yaml_are_accepted() -> None:
    """YAML 1.1 liest unquotiertes `on:`/`off:` als `True`/`False`. Ein Plan, der den
    Weg durch einen Export nicht überlebt, ist keiner (Spec §13)."""
    plan = LightSchedule.model_validate({True: "06:00", False: "00:00", "ramp_min": 15})
    assert plan.on == time(6, 0)
    assert plan.off == time(0, 0)


# ── Ramping ───────────────────────────────────────────────────────────────────


def test_the_light_is_off_before_the_window() -> None:
    assert _plan().output_at(time(5, 59)) == 0.0


def test_the_ramp_starts_at_zero_on_the_switching_point() -> None:
    """„An 06:00" heisst: um 06:00 fängt es an, nicht: um 06:00 ist es schon hell."""
    assert _plan().output_at(time(6, 0)) == 0.0


def test_the_ramp_is_linear() -> None:
    plan = _plan(ramp_min=20)
    assert plan.output_at(time(6, 5)) == pytest.approx(25.0)
    assert plan.output_at(time(6, 10)) == pytest.approx(50.0)
    assert plan.output_at(time(6, 15)) == pytest.approx(75.0)


def test_full_output_after_the_ramp() -> None:
    assert _plan().output_at(time(6, 15)) == pytest.approx(100.0)
    assert _plan().output_at(time(12, 0)) == pytest.approx(100.0)


def test_the_sunset_ramp_reaches_zero_at_the_switching_point() -> None:
    """Vor `off`, nicht danach — sonst stimmt das Fenster nicht mit dem Plan überein."""
    plan = _plan(ramp_min=15)
    assert plan.output_at(time(23, 45)) == pytest.approx(100.0)
    assert plan.output_at(time(23, 52, 30)) == pytest.approx(50.0)
    assert plan.output_at(time(0, 0)) == 0.0


def test_the_light_is_off_after_the_window() -> None:
    assert _plan().output_at(time(3, 0)) == 0.0


def test_without_a_ramp_it_switches_hard() -> None:
    plan = _plan(ramp_min=0)
    assert plan.output_at(time(6, 0)) == pytest.approx(100.0)
    assert plan.output_at(time(5, 59)) == 0.0


def test_a_dimmed_plan_scales_the_whole_curve() -> None:
    plan = _plan(output=60.0, ramp_min=20)
    assert plan.output_at(time(6, 10)) == pytest.approx(30.0)
    assert plan.output_at(time(12, 0)) == pytest.approx(60.0)


def test_a_datetime_works_as_well_as_a_time() -> None:
    plan = _plan()
    moment = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
    assert plan.output_at(moment) == plan.output_at(time(12, 0))


def test_a_zero_output_plan_is_refused() -> None:
    """Ein Plan, der nie Licht macht, gehört nicht in die Phase."""
    with pytest.raises(ValueError):
        _plan(output=0.0)


# ── Lesen aus der Phase ───────────────────────────────────────────────────────


def test_an_empty_schedule_is_not_a_plan() -> None:
    """Die meisten Phasen haben keinen Lichtplan — das ist kein Fehler."""
    assert schedule_from({}) is None
    assert schedule_from(None) is None
    assert schedule_from("kaputt") is None


def test_a_broken_schedule_raises_instead_of_being_ignored() -> None:
    """Still als „kein Plan" zu behandeln würde bedeuten, dass das Licht ausbleibt und
    niemand erfährt, warum."""
    with pytest.raises(ValueError):
        schedule_from({"on": "sechs Uhr", "off": "00:00"})


def test_the_seeded_form_is_readable() -> None:
    """Die Form aus `core/seed.py` und `grow/models.py` muss durchgehen — sie steht
    seit WP-003 in der Datenbank."""
    plan = schedule_from({"on": "06:00", "off": "00:00", "ramp_min": 15})
    assert plan is not None
    assert plan.describe() == "06:00–00:00 auf 100 %, 15 min Rampe"
