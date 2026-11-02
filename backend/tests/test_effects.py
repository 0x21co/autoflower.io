"""Wirkungsmessung (Spec §51, §2)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from ai.digital_twin import DigitalTwinEffect, effect_expectation
from automation.effects import (
    EFFECT_PER_OUTPUT_POINT,
    EffectEvaluator,
    Effectiveness,
    rate,
)
from automation.models import ActionOutcome, ActorType, AuditEntry, SubjectType
from core.clock import FrozenClock
from core.database import Database
from grow.models import Grow
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types

# ── Bewertung ───────────────────────────────────────────────────────────────────


def test_a_full_effect_is_high() -> None:
    """15 Prozentpunkte mehr Ausgang, Feuchte sinkt um 1,2 — das ist die Erwartung."""
    expected = 15.0 * EFFECT_PER_OUTPUT_POINT
    assert rate(delta=-expected, output_change=15.0, expected_direction=-1) is Effectiveness.MEDIUM
    assert (
        rate(delta=-expected * 2, output_change=15.0, expected_direction=-1) is Effectiveness.HIGH
    )


def test_a_small_effect_is_low() -> None:
    expected = 15.0 * EFFECT_PER_OUTPUT_POINT
    assert (
        rate(delta=-expected * 0.4, output_change=15.0, expected_direction=-1) is Effectiveness.LOW
    )


def test_no_measurable_change_is_none() -> None:
    assert rate(delta=0.0, output_change=15.0, expected_direction=-1) is Effectiveness.NONE


def test_the_wrong_direction_is_counterproductive() -> None:
    """Der interessanteste Fall: entweder ist die Regel falsch gedacht, oder etwas
    anderes hat stärker gegengewirkt."""
    assert (
        rate(delta=+2.0, output_change=15.0, expected_direction=-1)
        is Effectiveness.COUNTERPRODUCTIVE
    )


def test_without_an_output_change_there_is_nothing_to_rate() -> None:
    assert rate(delta=-3.0, output_change=0.0, expected_direction=-1) is Effectiveness.NONE


def test_a_lowered_output_expects_the_opposite_direction() -> None:
    """Wird der Ausgang gesenkt, soll die Größe steigen."""
    expected = 20.0 * EFFECT_PER_OUTPUT_POINT
    assert (
        rate(delta=+expected * 2, output_change=-20.0, expected_direction=1) is Effectiveness.HIGH
    )


# ── Nachtragen ──────────────────────────────────────────────────────────────────


async def _grow(session: AsyncSession) -> tuple[Grow, Sensor]:
    await ensure_sensor_types(session)
    grow = Grow(number=560, name="Wirkung", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    sensor = Sensor(grow_id=grow.id, sensor_type_id="humidity", name="Canopy")
    session.add(sensor)
    await session.flush()
    return grow, sensor


async def _entry(
    session: AsyncSession,
    clock: FrozenClock,
    grow: Grow,
    trigger: str | None = "humidity",
    trigger_value: float | None = 63.1,
    from_output: float = 40.0,
    to_output: float = 55.0,
    outcome: ActionOutcome = ActionOutcome.APPLIED,
    window_s: int = 900,
) -> AuditEntry:
    observations: dict[str, object] = {}
    if trigger is not None:
        observations["trigger"] = trigger
    if trigger_value is not None:
        observations["trigger_value"] = trigger_value

    entry = AuditEntry(
        occurred_at=clock.now(),
        actor_type=ActorType.AUTOMATION,
        subject_type=SubjectType.DEVICE,
        subject_id="exhaust-main",
        action="set_output",
        grow_id=grow.id,
        value_before={"output": from_output},
        value_after={"output": to_output},
        outcome=outcome,
        reason="Feuchte über Ziel",
        observations=observations,
        effect_window_s=window_s,
    )
    session.add(entry)
    await session.flush()
    return entry


async def _measurement(
    session: AsyncSession,
    grow: Grow,
    sensor: Sensor,
    clock: FrozenClock,
    value: float,
    offset_s: float = 0.0,
) -> None:
    session.add(
        Measurement(
            time=clock.now() + timedelta(seconds=offset_s),
            sensor_id=sensor.id,
            grow_id=grow.id,
            sensor_type_id="humidity",
            value=value,
            unit="percent",
        )
    )
    await session.flush()


@pytest.fixture
def evaluator(clean_database: Database, clock: FrozenClock) -> EffectEvaluator:
    return EffectEvaluator(session_factory=clean_database.session_factory, clock=clock)


async def test_the_example_from_the_specification(
    evaluator: EffectEvaluator,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Spec §51: Exhaust 40 → 55 %, RH 63.1 → 59.8, Ergebnis -3.3."""
    grow, sensor = await _grow(committed_session)
    entry = await _entry(committed_session, clock, grow)
    await _measurement(committed_session, grow, sensor, clock, 63.1)
    await _measurement(committed_session, grow, sensor, clock, 59.8, offset_s=900)
    await committed_session.commit()

    clock.advance(901)
    evaluated = await evaluator.evaluate_pending()

    assert evaluated == [entry.id]
    stored = await session.get(AuditEntry, entry.id)
    assert stored is not None
    await session.refresh(stored)
    assert stored.effect["before"] == pytest.approx(63.1)
    assert stored.effect["after"] == pytest.approx(59.8)
    assert stored.effect["delta"] == pytest.approx(-3.3, abs=0.01)
    assert stored.effect["quantity"] == "humidity"
    assert stored.effectiveness == Effectiveness.HIGH.value


async def test_an_open_window_is_not_evaluated_yet(
    evaluator: EffectEvaluator, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    grow, sensor = await _grow(committed_session)
    await _entry(committed_session, clock, grow)
    await _measurement(committed_session, grow, sensor, clock, 63.1)
    await committed_session.commit()

    clock.advance(300)
    assert await evaluator.evaluate_pending() == []


async def test_without_measurements_nothing_is_written(
    evaluator: EffectEvaluator,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Eine erfundene Zahl wäre schlimmer als eine Lücke: sie würde später als Beleg
    benutzt."""
    grow, _ = await _grow(committed_session)
    entry = await _entry(committed_session, clock, grow)
    await committed_session.commit()

    clock.advance(1000)
    assert await evaluator.evaluate_pending() == []

    stored = await session.get(AuditEntry, entry.id)
    assert stored is not None
    assert stored.effect == {}
    assert stored.effectiveness is None


async def test_it_can_be_retried_later(
    evaluator: EffectEvaluator, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """`effectiveness` bleibt leer, damit ein späterer Lauf es erneut versucht."""
    grow, sensor = await _grow(committed_session)
    await _entry(committed_session, clock, grow)
    await committed_session.commit()

    clock.advance(1000)
    assert await evaluator.evaluate_pending() == []

    await _measurement(committed_session, grow, sensor, clock, 59.8, offset_s=-100)
    committed_session.add(
        Measurement(
            time=clock.now() - timedelta(seconds=1000),
            sensor_id=sensor.id,
            grow_id=grow.id,
            sensor_type_id="humidity",
            value=63.1,
            unit="percent",
        )
    )
    await committed_session.commit()

    assert len(await evaluator.evaluate_pending()) == 1


async def test_a_blocked_action_is_not_evaluated(
    evaluator: EffectEvaluator, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """Eine blockierte Aktion hat keine Wirkung — sie zu bewerten würde die Statistik
    verfälschen."""
    grow, sensor = await _grow(committed_session)
    await _entry(committed_session, clock, grow, outcome=ActionOutcome.BLOCKED)
    await _measurement(committed_session, grow, sensor, clock, 63.1)
    await _measurement(committed_session, grow, sensor, clock, 59.8, offset_s=900)
    await committed_session.commit()

    clock.advance(1000)
    assert await evaluator.evaluate_pending() == []


async def test_a_clamped_action_is_evaluated(
    evaluator: EffectEvaluator, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """Begrenzt heisst ausgeführt — nur mit einem anderen Wert."""
    grow, sensor = await _grow(committed_session)
    await _entry(committed_session, clock, grow, outcome=ActionOutcome.CLAMPED)
    await _measurement(committed_session, grow, sensor, clock, 63.1)
    await _measurement(committed_session, grow, sensor, clock, 59.8, offset_s=900)
    await committed_session.commit()

    clock.advance(1000)
    assert len(await evaluator.evaluate_pending()) == 1


async def test_without_a_trigger_nothing_is_measured(
    evaluator: EffectEvaluator, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """Bei einer manuellen Aktion fehlt die Bezugsgröße. Sie zu raten wäre falsch."""
    grow, sensor = await _grow(committed_session)
    await _entry(committed_session, clock, grow, trigger=None, trigger_value=None)
    await _measurement(committed_session, grow, sensor, clock, 63.1)
    await _measurement(committed_session, grow, sensor, clock, 59.8, offset_s=900)
    await committed_session.commit()

    clock.advance(1000)
    assert await evaluator.evaluate_pending() == []


async def test_an_entry_is_evaluated_only_once(
    evaluator: EffectEvaluator, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    grow, sensor = await _grow(committed_session)
    await _entry(committed_session, clock, grow)
    await _measurement(committed_session, grow, sensor, clock, 63.1)
    await _measurement(committed_session, grow, sensor, clock, 59.8, offset_s=900)
    await committed_session.commit()

    clock.advance(1000)
    assert len(await evaluator.evaluate_pending()) == 1
    assert await evaluator.evaluate_pending() == []


async def test_a_counterproductive_action_is_marked(
    evaluator: EffectEvaluator,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    grow, sensor = await _grow(committed_session)
    entry = await _entry(committed_session, clock, grow)
    await _measurement(committed_session, grow, sensor, clock, 63.1)
    # Feuchte steigt, obwohl die Abluft hochgefahren wurde.
    await _measurement(committed_session, grow, sensor, clock, 66.5, offset_s=900)
    await committed_session.commit()

    clock.advance(1000)
    await evaluator.evaluate_pending()

    stored = await session.get(AuditEntry, entry.id)
    assert stored is not None
    await session.refresh(stored)
    assert stored.effectiveness == Effectiveness.COUNTERPRODUCTIVE.value
    assert stored.effect["delta"] == pytest.approx(3.4, abs=0.01)


async def test_a_learned_expectation_rates_the_next_action(
    clean_database: Database,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Der bestehende Digital Twin bewertet die neue Aktion; erst danach lernt er sie."""
    grow, sensor = await _grow(committed_session)
    model = DigitalTwinEffect(
        grow_id=grow.id,
        device_id="exhaust-main",
        quantity="humidity",
        effect_per_output=-0.2,
        dispersion=0.02,
        uncertainty=0.01,
        samples=4,
        window_from=clock.now() - timedelta(days=2),
        window_to=clock.now() - timedelta(hours=1),
        computed_at=clock.now(),
    )
    committed_session.add(model)
    entry = await _entry(
        committed_session,
        clock,
        grow,
        trigger_value=64.0,
        from_output=40.0,
        to_output=50.0,
    )
    await _measurement(committed_session, grow, sensor, clock, 64.0)
    await _measurement(committed_session, grow, sensor, clock, 62.0, offset_s=900)
    await committed_session.commit()

    evaluator = EffectEvaluator(
        session_factory=clean_database.session_factory,
        clock=clock,
        expectation_provider=effect_expectation,
    )
    clock.advance(901)
    assert await evaluator.evaluate_pending() == [entry.id]

    stored = await session.get(AuditEntry, entry.id)
    assert stored is not None
    await session.refresh(stored)
    assert stored.effectiveness == Effectiveness.MEDIUM.value
    assert stored.effect["rating_source"] == "digital_twin"
    assert stored.effect["expected_delta"] == pytest.approx(-2.0)
    assert stored.effect["model_id"] == model.id
    assert stored.effect["model_samples"] == 4


async def test_implausible_values_are_ignored(
    evaluator: EffectEvaluator, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """Ein defekter Sensor darf keine Wirkung belegen."""
    grow, sensor = await _grow(committed_session)
    await _entry(committed_session, clock, grow, trigger_value=None)
    committed_session.add_all(
        [
            Measurement(
                time=clock.now(),
                sensor_id=sensor.id,
                grow_id=grow.id,
                sensor_type_id="humidity",
                value=900.0,
                unit="percent",
                quality=0.0,
            ),
            Measurement(
                time=clock.now() + timedelta(seconds=900),
                sensor_id=sensor.id,
                grow_id=grow.id,
                sensor_type_id="humidity",
                value=901.0,
                unit="percent",
                quality=0.0,
            ),
        ]
    )
    await committed_session.commit()

    clock.advance(1000)
    assert await evaluator.evaluate_pending() == []


async def test_the_effect_describes_itself() -> None:
    from automation.effects import Effect

    effect = Effect(
        quantity="humidity",
        before=63.1,
        after=59.8,
        output_change=15.0,
        effectiveness=Effectiveness.HIGH,
    )
    assert effect.describe() == "humidity 63.1 → 59.8 (-3.3) · high"
    assert effect.to_json()["delta"] == pytest.approx(-3.3)
