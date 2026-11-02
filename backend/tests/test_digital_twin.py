"""Lernen aus Aktionen und Digital Twin (Spec §50–§52, WP-025)."""

from __future__ import annotations

import copy
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.digital_twin import (
    MIN_MODEL_SAMPLES,
    DigitalTwinEffect,
    EffectSample,
    ModelSnapshot,
    adapt_action,
    candidate_groups,
    fit_effect_model,
    learn,
    learn_with_outcome,
)
from automation.effects import Effectiveness, rate
from automation.engine import ProposedAction
from automation.models import ActionOutcome, ActorType, AuditEntry, SubjectType
from automation.rules import Priority
from grow.models import Grow
from simulation.model import DeviceSpec, GrowBox

NOW = datetime(2026, 8, 28, 12, 0, tzinfo=UTC)


def _samples(slopes: list[float]) -> list[EffectSample]:
    return [
        EffectSample(
            at=NOW + timedelta(minutes=index),
            output_change=10.0,
            delta=10.0 * slope,
        )
        for index, slope in enumerate(slopes)
    ]


def test_fit_is_robust_and_reports_uncertainty() -> None:
    """Eine einzelne offene Tür darf nicht das Verhalten der ganzen Box definieren."""
    fitted = fit_effect_model(_samples([-0.10, -0.11, -0.09, -0.10, -1.5]))

    assert fitted is not None
    assert fitted.effect_per_output == pytest.approx(-0.10)
    assert fitted.samples == 5
    assert fitted.dispersion >= 0.0
    assert fitted.uncertainty >= 0.0
    assert fitted.window_from == NOW
    assert fitted.window_to == NOW + timedelta(minutes=4)


def test_too_few_actions_do_not_become_a_model() -> None:
    assert MIN_MODEL_SAMPLES == 4
    assert fit_effect_model(_samples([-0.10, -0.11, -0.09])) is None


def test_simulator_teaches_the_humidity_response_of_exhaust() -> None:
    """Nachweis gegen das physikalische Modell, nicht gegen erfundene Zielwerte."""
    devices = {"exhaust-main": DeviceSpec(kind="exhaust", airflow_m3_h=120.0)}
    settled = GrowBox(devices=devices, noise=0.0)
    for _ in range(6 * 60):
        settled.step({"exhaust-main": 40.0}, dt_s=60.0)

    samples: list[EffectSample] = []
    for index, change in enumerate((5.0, 10.0, 15.0, 20.0)):
        box = GrowBox(devices=devices, state=copy.deepcopy(settled.state), noise=0.0)
        before = box.state.relative_humidity
        for _ in range(15):
            box.step({"exhaust-main": 40.0 + change}, dt_s=60.0)
        samples.append(
            EffectSample(
                at=NOW + timedelta(hours=index),
                output_change=change,
                delta=box.state.relative_humidity - before,
            )
        )

    fitted = fit_effect_model(samples)
    assert fitted is not None
    assert fitted.effect_per_output < 0.0
    assert -5.0 < fitted.effect_per_output * 10.0 < -0.01


def _action(output: float = 55.0) -> ProposedAction:
    return ProposedAction(
        device_id="exhaust-main",
        output=output,
        power=True,
        reason="humidity 65 gegen Ziel 60 · PID",
        automation_id="pid-humidity",
        automation_name="Feuchte halten",
        priority=Priority.NORMAL,
        from_output=40.0,
        trigger_value=65.0,
        inputs={
            "trigger": "humidity",
            "trigger_value": 65.0,
            "target": 60.0,
            "pid_error": 5.0,
            "adaptive_min_output": 20.0,
            "adaptive_max_output": 80.0,
        },
    )


def _model(effect: float = -0.10, uncertainty: float = 0.01) -> ModelSnapshot:
    return ModelSnapshot(
        id="model-1",
        grow_id="grow-1",
        device_id="exhaust-main",
        quantity="humidity",
        effect_per_output=effect,
        dispersion=0.02,
        uncertainty=uncertainty,
        samples=12,
        window_from=NOW - timedelta(days=2),
        window_to=NOW,
        computed_at=NOW,
        method="median_effect_v1",
    )


def test_adaptive_control_blends_pid_with_learned_response() -> None:
    adapted = adapt_action(_action(), _model())

    assert adapted.output > 55.0
    assert adapted.output < 80.0
    assert adapted.inputs["digital_twin_model_id"] == "model-1"
    assert adapted.inputs["digital_twin_samples"] == 12
    assert adapted.inputs["digital_twin_expected_delta"] < 0
    assert "Digital Twin" in adapted.reason


def test_contradictory_model_does_not_change_the_controller() -> None:
    action = _action()
    assert adapt_action(action, _model(effect=+0.10)) is action


def test_model_based_effectiveness_replaces_the_fallback_expectation() -> None:
    """-2 bei +10 ist exakt das gelernte Mittel und deshalb medium, nicht wegen der
    alten Faustregel high."""
    assert (
        rate(
            delta=-2.0,
            output_change=10.0,
            expected_direction=-1,
            expected_delta=-2.0,
        )
        is Effectiveness.MEDIUM
    )


async def _grow(session: AsyncSession, number: int = 825) -> Grow:
    grow = Grow(number=number, name="Lernender Grow", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    return grow


def _audit(grow_id: str, index: int, slope: float) -> AuditEntry:
    change = 10.0 + index
    return AuditEntry(
        occurred_at=NOW - timedelta(hours=MIN_MODEL_SAMPLES - index),
        actor_type=ActorType.AUTOMATION,
        subject_type=SubjectType.DEVICE,
        subject_id="exhaust-main",
        action="set_output",
        grow_id=grow_id,
        value_before={"output": 40.0},
        value_after={"output": 40.0 + change},
        outcome=ActionOutcome.APPLIED,
        reason="Feuchte über Ziel",
        observations={"trigger": "humidity"},
        effect_window_s=900,
        effect={
            "quantity": "humidity",
            "before": 64.0,
            "after": 64.0 + slope * change,
            "delta": slope * change,
            "output_change": change,
        },
        effectiveness=Effectiveness.MEDIUM.value,
    )


async def test_learn_persists_one_structured_memory_per_subject(session: AsyncSession) -> None:
    grow = await _grow(session)
    session.add_all(
        [_audit(grow.id, index, slope) for index, slope in enumerate([-0.10, -0.11, -0.09, -0.10])]
    )
    await session.flush()

    learned = await learn(session, grow_id=grow.id, now=NOW)

    assert len(learned) == 1
    model = learned[0]
    assert model.grow_id == grow.id
    assert model.device_id == "exhaust-main"
    assert model.quantity == "humidity"
    assert model.effect_per_output == pytest.approx(-0.10)
    assert model.samples == 4
    assert model.method == "median_effect_v1"
    assert model.expected_delta(10.0) == pytest.approx(-1.0)
    assert model.confidence > 0.0

    stored = await session.scalar(select(DigitalTwinEffect))
    assert stored is model


async def test_digital_twin_api_learns_and_exposes_evidence(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    grow = await _grow(committed_session, number=826)
    committed_session.add_all(
        [_audit(grow.id, index, slope) for index, slope in enumerate([-0.10, -0.11, -0.09, -0.10])]
    )
    await committed_session.commit()

    response = await client.post(f"/api/v1/digital-twin/{grow.id}/learn")
    assert response.status_code == 200
    result = response.json()
    assert result["twin"]["models"][0]["samples"] == 4
    assert result["new"] == ["exhaust-main – Luftfeuchte"]
    assert result["changed"] == []
    assert result["unchanged"] == []
    assert result["removed"] == []

    response = await client.get(f"/api/v1/digital-twin/{grow.id}")
    assert response.status_code == 200
    body = response.json()
    assert body["grow_id"] == grow.id
    assert body["models"][0]["effect_per_10_output"] == pytest.approx(-1.0)
    assert body["models"][0]["uncertainty_per_10_output"] >= 0.0
    assert body["models"][0]["method"] == "median_effect_v1"
    assert body["models"][0]["quantity_label"] == "Luftfeuchte"
    assert body["candidates"] == []

    # Zweiter Lauf ohne neue Aktionen: dasselbe Modell bleibt unverändert stehen.
    response = await client.post(f"/api/v1/digital-twin/{grow.id}/learn")
    assert response.status_code == 200
    result = response.json()
    assert result["new"] == []
    assert result["unchanged"] == ["exhaust-main – Luftfeuchte"]


async def test_unknown_grow_is_not_a_blank_twin(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/digital-twin/missing")).status_code == 404


async def test_candidate_group_shows_progress_below_minimum(session: AsyncSession) -> None:
    """Drei Aktionen reichen nicht für ein Modell, sollen aber nicht spurlos verschwinden."""
    grow = await _grow(session, number=827)
    session.add_all(
        [_audit(grow.id, index, slope) for index, slope in enumerate([-0.10, -0.11, -0.09])]
    )
    await session.flush()

    learned = await learn(session, grow_id=grow.id, now=NOW)
    assert learned == []

    candidates = await candidate_groups(session, grow.id)
    assert len(candidates) == 1
    assert candidates[0].device_id == "exhaust-main"
    assert candidates[0].quantity == "humidity"
    assert candidates[0].samples == 3
    assert candidates[0].needed == MIN_MODEL_SAMPLES


async def test_learn_with_outcome_reports_new_changed_unchanged_removed(
    session: AsyncSession,
) -> None:
    grow = await _grow(session, number=828)
    session.add_all(
        [_audit(grow.id, index, slope) for index, slope in enumerate([-0.10, -0.11, -0.09, -0.10])]
    )
    await session.flush()

    first = await learn_with_outcome(session, grow_id=grow.id, now=NOW)
    assert first.new == [("exhaust-main", "humidity")]
    assert first.changed == []
    assert first.unchanged == []
    assert first.removed == []

    # Unveränderte Wiederholung: derselbe Bestand, keine neuen Aktionen.
    second = await learn_with_outcome(session, grow_id=grow.id, now=NOW)
    assert second.new == []
    assert second.changed == []
    assert second.unchanged == [("exhaust-main", "humidity")]
    assert second.removed == []

    # Eine deutlich andere fünfte Aktion verändert das Modell tatsächlich.
    session.add(_audit(grow.id, 4, -0.5))
    await session.flush()
    third = await learn_with_outcome(session, grow_id=grow.id, now=NOW)
    assert third.new == []
    assert third.changed == [("exhaust-main", "humidity")]
    assert third.unchanged == []
    assert third.removed == []


async def test_learn_with_outcome_reports_removed_when_audit_entries_vanish(
    session: AsyncSession,
) -> None:
    """Ein gelöschter/korrigierter Audit-Eintrag darf das Modell nicht stehen lassen."""
    grow = await _grow(session, number=829)
    entries = [
        _audit(grow.id, index, slope) for index, slope in enumerate([-0.10, -0.11, -0.09, -0.10])
    ]
    session.add_all(entries)
    await session.flush()

    first = await learn_with_outcome(session, grow_id=grow.id, now=NOW)
    assert first.new == [("exhaust-main", "humidity")]

    for entry in entries:
        await session.delete(entry)
    await session.flush()

    second = await learn_with_outcome(session, grow_id=grow.id, now=NOW)
    assert second.removed == [("exhaust-main", "humidity")]
    assert second.models == []
