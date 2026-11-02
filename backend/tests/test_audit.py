"""Audit Log und Alerts (Spec §2, §38, §51, §56)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from automation.models import (
    ActionOutcome,
    ActorType,
    Alert,
    AuditEntry,
    Automation,
    Priority,
    Severity,
    SubjectType,
)


def _entry(**overrides: object) -> AuditEntry:
    defaults: dict[str, object] = {
        "occurred_at": datetime(2026, 9, 14, 19, 43, 27, tzinfo=UTC),
        "actor_type": ActorType.AUTOMATION,
        "actor_id": "climate-autopilot",
        "subject_type": SubjectType.DEVICE,
        "subject_id": "exhaust-main",
        "action": "set_output",
        "reason": "Humidity rising faster than expected.",
    }
    return AuditEntry(**(defaults | overrides))


async def test_audit_entry_captures_the_example_from_the_spec(session: AsyncSession) -> None:
    """Der Eintrag muss die Darstellung aus Spec §2 vollständig tragen."""
    entry = _entry(
        automation_name="Climate Autopilot",
        confidence=0.91,
        value_before={"output": 42},
        value_after={"output": 51},
        observations={"rh": 62.4, "target_rh": 58.0, "rate_per_10min": 1.8},
        prediction={"rh_in_30min": 66.1},
    )
    session.add(entry)
    await session.flush()

    stored = await session.get(AuditEntry, entry.id)
    assert stored is not None
    assert stored.value_before["output"] == 42
    assert stored.value_after["output"] == 51
    assert stored.observations["rate_per_10min"] == 1.8
    assert stored.prediction["rh_in_30min"] == 66.1
    assert stored.confidence == pytest.approx(0.91)
    assert stored.outcome is ActionOutcome.APPLIED


async def test_reason_is_mandatory(session: AsyncSession) -> None:
    """Eine Änderung ohne Grund ist nicht erklärbar — Spec §56 verbietet sie."""
    session.add(
        AuditEntry(
            occurred_at=datetime.now(UTC),
            actor_type=ActorType.USER,
            subject_type=SubjectType.DEVICE,
            subject_id="light-main",
            action="set_output",
        )
    )
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_blocked_action_is_recorded_with_its_reason(session: AsyncSession) -> None:
    """Blockierte Aktionen werden protokolliert, nie still verworfen (Spec §34)."""
    entry = _entry(
        actor_type=ActorType.AI,
        actor_id="climate-optimizer",
        action="set_output",
        subject_id="light-main",
        reason="Optimizer wollte den Lichtertrag erhoehen.",
        value_before={"output": 82},
        value_after={"output": 82},
        outcome=ActionOutcome.BLOCKED,
        blocked_reason="Angefordert 100 %, erlaubtes Maximum 85 %.",
    )
    session.add(entry)
    await session.flush()

    stored = await session.get(AuditEntry, entry.id)
    assert stored is not None
    assert stored.outcome is ActionOutcome.BLOCKED
    assert stored.blocked_reason is not None
    assert stored.value_before == stored.value_after


async def test_confidence_must_be_a_fraction(session: AsyncSession) -> None:
    session.add(_entry(confidence=1.4))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_effect_is_filled_in_afterwards(session: AsyncSession) -> None:
    """Wirkungsmessung nach Spec §51 — Grundlage für den Digital Twin (§50)."""
    entry = _entry(value_before={"output": 40}, value_after={"output": 55})
    session.add(entry)
    await session.flush()
    assert entry.effect == {}

    entry.effect_window_s = 900
    entry.effect = {"rh_before": 63.1, "rh_after": 59.8, "delta": -3.3}
    entry.effectiveness = "high"
    await session.flush()

    stored = await session.get(AuditEntry, entry.id)
    assert stored is not None
    assert stored.effect["delta"] == pytest.approx(-3.3)
    assert stored.effectiveness == "high"


async def test_every_actor_type_can_be_recorded(session: AsyncSession) -> None:
    """WHO aus Spec §56: User, Automation, AI, System."""
    for index, actor in enumerate(ActorType):
        session.add(_entry(actor_type=actor, subject_id=f"device-{index}"))
    await session.flush()

    rows = (await session.scalars(select(AuditEntry.actor_type))).all()
    assert set(rows) == set(ActorType)


# ── Automation ──────────────────────────────────────────────────────────────────


async def test_automation_rule_matches_the_spec_example(session: AsyncSession) -> None:
    """Die Regel aus Spec §18, unverändert abgelegt."""
    rule = Automation(
        name="humidity-control",
        trigger={"sensor": "humidity", "above": 62},
        conditions={"phase": "flowering"},
        action={"device": "exhaust-main", "output": 70},
        cooldown_s=300,
        priority=Priority.HIGH,
    )
    session.add(rule)
    await session.flush()

    stored = await session.get(Automation, rule.id)
    assert stored is not None
    assert stored.trigger["above"] == 62
    assert stored.action["device"] == "exhaust-main"
    assert stored.cooldown_s == 300
    assert stored.priority is Priority.HIGH
    assert stored.enabled is True


async def test_hysteresis_uses_two_thresholds(session: AsyncSession) -> None:
    """Spec §19: getrennte Ein- und Ausschaltschwellen, nicht eine."""
    rule = Automation(
        name="humidifier",
        hysteresis={"on_below": 52, "off_above": 57},
    )
    session.add(rule)
    await session.flush()
    assert rule.hysteresis["on_below"] != rule.hysteresis["off_above"]


async def test_cooldown_cannot_be_negative(session: AsyncSession) -> None:
    session.add(Automation(name="broken", cooldown_s=-1))
    with pytest.raises(IntegrityError):
        await session.flush()


# ── Alerts ──────────────────────────────────────────────────────────────────────


async def test_alert_matches_the_spec_example(session: AsyncSession) -> None:
    """Das CRITICAL-Beispiel aus Spec §38."""
    alert = Alert(
        severity=Severity.CRITICAL,
        code="canopy_temperature_high",
        message="Canopy temperature 31.4 °C ueber dem Limit von 30 °C",
        subject_type="zone",
        subject_id="canopy",
        value=31.4,
        limit_value=30.0,
        duration_s=480,
        raised_at=datetime.now(UTC),
    )
    session.add(alert)
    await session.flush()

    stored = await session.get(Alert, alert.id)
    assert stored is not None
    assert stored.severity is Severity.CRITICAL
    assert stored.duration_s == 480
    assert stored.is_open is True


async def test_resolved_alert_is_not_open(session: AsyncSession) -> None:
    alert = Alert(
        severity=Severity.WARNING,
        code="humidity_high",
        message="RH hoch",
        raised_at=datetime.now(UTC),
        resolved_at=datetime.now(UTC),
    )
    session.add(alert)
    await session.flush()
    assert alert.is_open is False
