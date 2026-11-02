"""Alerting (Spec §38)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from alerts.channels import LocalChannel, Notification, WebhookChannel
from alerts.engine import AlertEngine, Code, Condition
from alerts.events import AlertRaised, AlertResolved
from automation.events import (
    ControllerTargetReached,
    ControllerTargetUnreachable,
    RuleActionBlocked,
    RuleActionBlockedRecovered,
    RuleEvaluationFailing,
    RuleEvaluationRecovered,
)
from automation.models import Alert, Severity
from core.clock import FrozenClock
from core.database import Database
from core.events import EventBus
from devices.events import DeviceHealthChanged
from devices.schemas import HealthStatus
from grow.models import Grow, GrowPhase, GrowStatus
from sensors.models import DerivedMetric, Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
def engine(clean_database: Database, clock: FrozenClock, events: EventBus) -> AlertEngine:
    instance = AlertEngine(
        session_factory=clean_database.session_factory, clock=clock, events=events
    )
    instance.subscribe()
    return instance


async def _grow(
    session: AsyncSession,
    clock: FrozenClock,
    safety_limits: dict[str, object] | None = None,
    targets: dict[str, object] | None = None,
    temperature: float = 25.0,
    humidity: float | None = None,
    age_s: float = 0.0,
) -> Grow:
    await ensure_sensor_types(session)
    grow = Grow(
        number=580,
        name="Alerts",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        safety_limits=safety_limits or {},
    )
    session.add(grow)
    await session.flush()
    if targets is not None:
        session.add(
            GrowPhase(
                grow_id=grow.id,
                name="flowering",
                ordinal=0,
                started_at=clock.now(),
                targets=targets,
            )
        )
    session.add(
        Sensor(
            grow_id=grow.id,
            sensor_type_id="temperature",
            name="Canopy",
            last_value=temperature,
            last_seen_at=clock.now() - timedelta(seconds=age_s),
        )
    )
    if humidity is not None:
        session.add(
            Sensor(
                grow_id=grow.id,
                sensor_type_id="humidity",
                name="Canopy RH",
                last_value=humidity,
                last_seen_at=clock.now() - timedelta(seconds=age_s),
            )
        )
    await session.commit()
    return grow


# ── Mindestdauer (Spec §38) ─────────────────────────────────────────────────────


async def test_a_single_outlier_does_not_alert(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """Ein Alarm, der zu oft kommt, wird ignoriert — dann nützt der richtige nichts mehr."""
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 30.0, "alerts": {"critical_min_duration_s": 120}},
        temperature=31.4,
    )
    report = await engine.evaluate(grow.id)
    assert report.raised == []
    assert Code.TEMPERATURE_HIGH.value in report.pending


async def test_a_lasting_breach_alerts_with_its_duration(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Das Beispiel aus Spec §38: Canopy 31,4 °C, Limit 30 °C, Duration 8 minutes."""
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 30.0, "alerts": {"critical_min_duration_s": 120}},
        temperature=31.4,
    )
    await engine.evaluate(grow.id)
    clock.advance(480)
    report = await engine.evaluate(grow.id)

    assert len(report.raised) == 1
    alert = await session.get(Alert, report.raised[0])
    assert alert is not None
    assert alert.severity is Severity.CRITICAL
    assert alert.code == Code.TEMPERATURE_HIGH.value
    assert alert.value == pytest.approx(31.4)
    assert alert.limit_value == pytest.approx(30.0)
    assert alert.duration_s == 480
    assert "31.4" in alert.message


async def test_a_lasting_breach_is_one_alert_not_many(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    """Sonst hätte man nach einer Stunde 180 Zeilen für ein Problem."""
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 30.0, "alerts": {"critical_min_duration_s": 0}},
        temperature=31.4,
    )
    for _ in range(5):
        await engine.evaluate(grow.id)
        clock.advance(20)

    alerts = (await session.scalars(select(Alert))).all()
    assert len(alerts) == 1
    assert alerts[0].duration_s == 80, "die Dauer wird aktualisiert"


async def test_a_resolved_condition_resolves_the_alert(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 30.0, "alerts": {"critical_min_duration_s": 0}},
        temperature=31.4,
    )
    report = await engine.evaluate(grow.id)
    assert report.raised

    sensor = await session.scalar(select(Sensor).where(Sensor.grow_id == grow.id))
    assert sensor is not None
    sensor.last_value = 25.0
    await session.commit()

    resolved = await engine.evaluate(grow.id)
    assert len(resolved.resolved) == 1

    alert = await session.get(Alert, report.raised[0])
    assert alert is not None
    await session.refresh(alert)
    assert alert.resolved_at is not None


async def test_a_resolved_alert_is_kept(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    """Die Historie gehört zum Grow Report (§41) — nicht löschen."""
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 30.0, "alerts": {"critical_min_duration_s": 0}},
        temperature=31.4,
    )
    await engine.evaluate(grow.id)
    sensor = await session.scalar(select(Sensor).where(Sensor.grow_id == grow.id))
    assert sensor is not None
    sensor.last_value = 25.0
    await session.commit()
    await engine.evaluate(grow.id)

    assert len((await session.scalars(select(Alert))).all()) == 1


# ── Zwei Stufen ─────────────────────────────────────────────────────────────────


async def test_leaving_the_target_range_is_a_warning(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"alerts": {"min_duration_s": 0}},
        targets={"temperature": {"min": 22, "target": 25, "max": 28}},
        temperature=29.0,
    )
    report = await engine.evaluate(grow.id)

    alert = await session.get(Alert, report.raised[0])
    assert alert is not None
    assert alert.severity is Severity.WARNING
    assert alert.code == Code.TARGET_OUT_OF_RANGE.value


async def test_inside_the_target_range_nothing_happens(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"alerts": {"min_duration_s": 0}},
        targets={"temperature": {"min": 22, "target": 25, "max": 28}},
        temperature=25.0,
    )
    assert (await engine.evaluate(grow.id)).raised == []


async def test_a_safety_breach_suppresses_the_warning(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    """Zwei Meldungen für einen Zustand sind eine zu viel."""
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={
            "max_temperature": 30.0,
            "alerts": {"min_duration_s": 0, "critical_min_duration_s": 0},
        },
        targets={"temperature": {"min": 22, "target": 25, "max": 28}},
        temperature=31.4,
    )
    report = await engine.evaluate(grow.id)

    alerts = (await session.scalars(select(Alert))).all()
    assert len(alerts) == 1
    assert alerts[0].severity is Severity.CRITICAL
    assert len(report.raised) == 1


async def test_without_limits_and_targets_nothing_alerts(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(committed_session, clock, temperature=45.0)
    assert (await engine.evaluate(grow.id)).raised == []


# ── Stumme Sensoren ─────────────────────────────────────────────────────────────


async def test_a_stale_sensor_alerts_without_extra_duration(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    """Der Stale-Timeout **ist** die Dauer."""
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"sensor_stale_timeout_s": 60},
        age_s=300,
    )
    report = await engine.evaluate(grow.id)

    assert len(report.raised) == 1
    alert = await session.get(Alert, report.raised[0])
    assert alert is not None
    assert alert.code == Code.SENSOR_STALE.value
    assert alert.severity is Severity.WARNING


async def test_a_fresh_sensor_does_not_alert(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(
        committed_session, clock, safety_limits={"sensor_stale_timeout_s": 60}, age_s=10
    )
    assert (await engine.evaluate(grow.id)).raised == []


# ── Ereignisse ──────────────────────────────────────────────────────────────────


async def test_a_failed_device_alerts_immediately(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    """Ein ausgefallenes Gerät braucht keine Mindestdauer: das Ereignis ist der Zustand."""
    grow = await _grow(committed_session, clock)
    await events.publish(
        DeviceHealthChanged(
            occurred_at=clock.now(),
            grow_id=grow.id,
            device_id="exhaust-main",
            status=HealthStatus.UNREACHABLE,
            previous=HealthStatus.OK,
            detail="MQTT nicht verbunden",
        )
    )

    alert = await session.scalar(select(Alert).where(Alert.code == Code.DEVICE_FAILED.value))
    assert alert is not None
    assert alert.severity is Severity.CRITICAL
    assert alert.subject_id == "exhaust-main"
    assert "MQTT" in alert.message


async def test_a_recovered_device_resolves_the_alert(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    grow = await _grow(committed_session, clock)
    for status_value, previous in (
        (HealthStatus.UNREACHABLE, HealthStatus.OK),
        (HealthStatus.OK, HealthStatus.UNREACHABLE),
    ):
        await events.publish(
            DeviceHealthChanged(
                occurred_at=clock.now(),
                grow_id=grow.id,
                device_id="exhaust-main",
                status=status_value,
                previous=previous,
            )
        )

    alert = await session.scalar(select(Alert).where(Alert.code == Code.DEVICE_FAILED.value))
    assert alert is not None
    await session.refresh(alert)
    assert alert.resolved_at is not None


async def test_two_failed_devices_are_two_alerts(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    grow = await _grow(committed_session, clock)
    for device_id in ("exhaust-main", "light-main"):
        await events.publish(
            DeviceHealthChanged(
                occurred_at=clock.now(),
                grow_id=grow.id,
                device_id=device_id,
                status=HealthStatus.FAILED,
                previous=HealthStatus.OK,
            )
        )
    alerts = (await session.scalars(select(Alert))).all()
    assert {alert.subject_id for alert in alerts} == {"exhaust-main", "light-main"}


async def test_a_failing_rule_alerts_immediately(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    """WP-456b: dieselbe ereignisgetriebene Meldung wie ein ausgefallenes Gerät — der
    Scheduler zählt die aufeinanderfolgenden Zyklen, die Alert Engine hört nur zu."""
    grow = await _grow(committed_session, clock)
    await events.publish(
        RuleEvaluationFailing(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="kaputt-dauerhaft",
            detail="RuntimeError: unerwartete Regelform",
        )
    )

    alert = await session.scalar(
        select(Alert).where(Alert.code == Code.RULE_EVALUATION_FAILING.value)
    )
    assert alert is not None
    assert alert.severity is Severity.CRITICAL
    assert alert.subject_id == "auto-1"
    assert "kaputt-dauerhaft" in alert.message


async def test_a_recovered_rule_resolves_the_alert(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    grow = await _grow(committed_session, clock)
    await events.publish(
        RuleEvaluationFailing(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="kaputt-dauerhaft",
            detail="RuntimeError: unerwartete Regelform",
        )
    )
    await events.publish(
        RuleEvaluationRecovered(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="kaputt-dauerhaft",
        )
    )

    alert = await session.scalar(
        select(Alert).where(Alert.code == Code.RULE_EVALUATION_FAILING.value)
    )
    assert alert is not None
    await session.refresh(alert)
    assert alert.resolved_at is not None


async def test_a_persistently_blocked_rule_alerts(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    """WP-461: eine Regel, die fehlerfrei auswertet, deren Vorschlag aber dauerhaft an
    der Safety Policy scheitert, meldet sich jetzt genau wie eine fehlschlagende
    Auswertung (WP-456b) — nur mit `WARNING`, nicht `CRITICAL`: die Regel ist nicht
    kaputt, sie will nur etwas, das (noch) nicht erlaubt ist."""
    grow = await _grow(committed_session, clock)
    await events.publish(
        RuleActionBlocked(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="feuchte-hoch",
            detail="blockiert (autonomy_level): Autonomie-Level 0 erlaubt keine Aktion",
        )
    )

    alert = await session.scalar(select(Alert).where(Alert.code == Code.ACTION_BLOCKED.value))
    assert alert is not None
    assert alert.severity is Severity.WARNING
    assert alert.subject_id == "auto-1"
    assert "feuchte-hoch" in alert.message


async def test_a_recovered_block_resolves_the_alert(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    grow = await _grow(committed_session, clock)
    await events.publish(
        RuleActionBlocked(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="feuchte-hoch",
            detail="blockiert (autonomy_level): Autonomie-Level 0 erlaubt keine Aktion",
        )
    )
    await events.publish(
        RuleActionBlockedRecovered(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="feuchte-hoch",
        )
    )

    alert = await session.scalar(select(Alert).where(Alert.code == Code.ACTION_BLOCKED.value))
    assert alert is not None
    await session.refresh(alert)
    assert alert.resolved_at is not None


async def test_notify_blocked_actions_false_suppresses_the_alert(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    """`AlertSettings.notify_blocked_actions` existierte schon vor WP-461, hatte aber
    keine Wirkung — jetzt schaltet sie tatsächlich etwas ab."""
    grow = await _grow(
        committed_session, clock, safety_limits={"alerts": {"notify_blocked_actions": False}}
    )
    await events.publish(
        RuleActionBlocked(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="feuchte-hoch",
            detail="blockiert (autonomy_level): Autonomie-Level 0 erlaubt keine Aktion",
        )
    )

    alert = await session.scalar(select(Alert).where(Alert.code == Code.ACTION_BLOCKED.value))
    assert alert is None


async def test_an_unreachable_target_alerts(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    """WP-467: hier hält niemand die Regel auf — sie schaltet, es bewirkt nur nichts
    mehr. Der Vorfall aus WP-466 lief so 15 Stunden unbemerkt."""
    grow = await _grow(committed_session, clock)
    await events.publish(
        ControllerTargetUnreachable(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="ai:abluft:temperatur",
            device_id="abluft",
            detail="abluft seit 30 min auf 100 %, temperature erreicht das Ziel 25 nicht",
        )
    )

    alert = await session.scalar(select(Alert).where(Alert.code == Code.TARGET_UNREACHABLE.value))
    assert alert is not None
    assert alert.severity is Severity.WARNING
    assert alert.subject_id == "auto-1"
    assert "100 %" in alert.message


async def test_a_controller_back_in_range_resolves_the_alert(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    grow = await _grow(committed_session, clock)
    await events.publish(
        ControllerTargetUnreachable(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="ai:abluft:temperatur",
            device_id="abluft",
            detail="abluft seit 30 min auf 100 %",
        )
    )
    await events.publish(
        ControllerTargetReached(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="ai:abluft:temperatur",
            device_id="abluft",
        )
    )

    alert = await session.scalar(select(Alert).where(Alert.code == Code.TARGET_UNREACHABLE.value))
    assert alert is not None
    await session.refresh(alert)
    assert alert.resolved_at is not None


async def test_notify_target_unreachable_false_suppresses_the_alert(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    """Für eine Anlage, die bewusst am Anschlag gefahren wird (zu kleine Abluft, bekannt
    und akzeptiert), soll die Meldung abschaltbar sein."""
    grow = await _grow(
        committed_session, clock, safety_limits={"alerts": {"notify_target_unreachable": False}}
    )
    await events.publish(
        ControllerTargetUnreachable(
            occurred_at=clock.now(),
            grow_id=grow.id,
            automation_id="auto-1",
            automation_name="ai:abluft:temperatur",
            device_id="abluft",
            detail="abluft seit 30 min auf 100 %",
        )
    )

    alert = await session.scalar(select(Alert).where(Alert.code == Code.TARGET_UNREACHABLE.value))
    assert alert is None


# ── Zustellung ──────────────────────────────────────────────────────────────────


async def test_the_local_channel_is_always_recorded(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    """Sonst sähe ein Alert ohne Netz aus wie ein nicht zugestellter."""
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 30.0, "alerts": {"critical_min_duration_s": 0}},
        temperature=31.4,
    )
    report = await engine.evaluate(grow.id)
    alert = await session.get(Alert, report.raised[0])
    assert alert is not None
    assert "local" in alert.notified_channels


async def test_a_failing_webhook_is_recorded_not_hidden(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    """Ein fehlgeschlagener Versand sieht sonst aus wie "kein Alarm"."""
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={
            "max_temperature": 30.0,
            "alerts": {
                "critical_min_duration_s": 0,
                "webhook_url": "http://127.0.0.1:9/gibt-es-nicht",
            },
        },
        temperature=31.4,
    )
    report = await engine.evaluate(grow.id)

    alert = await session.get(Alert, report.raised[0])
    assert alert is not None
    assert alert.notified_channels["local"]
    assert alert.notified_channels["webhook"].startswith("failed:")


async def test_the_notification_renders_the_specification_format() -> None:
    """Spec §38: CRITICAL / Canopy temperature 31.4 °C / Limit 30 °C / Duration 8 minutes."""
    notification = Notification(
        code="temperature_high",
        severity="critical",
        message="Canopy temperature",
        grow_id="g",
        subject_id="temperature",
        value=31.4,
        limit_value=30.0,
        duration_s=480,
        raised_at=datetime(2026, 8, 1, 19, 43, tzinfo=UTC),
    )
    text = notification.as_text()
    assert text.startswith("CRITICAL")
    assert "31.4" in text
    assert "Limit:" in text
    assert "8 minutes" in text


async def test_the_local_channel_never_fails() -> None:
    await LocalChannel().send(
        Notification(
            code="x",
            severity="info",
            message="m",
            grow_id=None,
            subject_id=None,
            value=None,
            limit_value=None,
            duration_s=None,
            raised_at=datetime(2026, 8, 1, tzinfo=UTC),
        )
    )


async def test_a_webhook_to_nowhere_raises() -> None:
    """Der Kanal wirft; die Engine fängt und protokolliert."""
    channel = WebhookChannel("http://127.0.0.1:9/nichts", timeout_s=0.5)
    with pytest.raises(Exception, match="."):
        await channel.send(
            Notification(
                code="x",
                severity="info",
                message="m",
                grow_id=None,
                subject_id=None,
                value=None,
                limit_value=None,
                duration_s=None,
                raised_at=datetime(2026, 8, 1, tzinfo=UTC),
            )
        )


# ── Mehrere Grows ───────────────────────────────────────────────────────────────


async def test_evaluate_all_covers_active_grows(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 30.0, "alerts": {"critical_min_duration_s": 0}},
        temperature=31.4,
    )
    reports = await engine.evaluate_all()
    assert grow.id in reports
    assert reports[grow.id].raised


async def test_an_unknown_grow_yields_an_empty_report(engine: AlertEngine) -> None:
    report = await engine.evaluate("gibt-es-nicht")
    assert report.raised == []
    assert report.resolved == []


async def test_an_alert_from_before_a_restart_is_resolved(
    clean_database: Database,
    clock: FrozenClock,
    events: EventBus,
    committed_session: AsyncSession,
    session: AsyncSession,
) -> None:
    """Der Fehler, den erst der Live-Test gezeigt hat.

    Die Auflösung darf nicht am Zähler im Speicher hängen: nach einem Neustart des Hubs
    kennt er die alten Alerts nicht mehr, und sie blieben für immer offen.
    """
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 30.0, "alerts": {"critical_min_duration_s": 0}},
        temperature=31.4,
    )
    first = AlertEngine(session_factory=clean_database.session_factory, clock=clock, events=events)
    raised = (await first.evaluate(grow.id)).raised
    assert raised

    # Zustand vorbei …
    sensor = await session.scalar(select(Sensor).where(Sensor.grow_id == grow.id))
    assert sensor is not None
    sensor.last_value = 25.0
    await session.commit()

    # … und ein **frischer** Engine-Instanz, wie nach einem Neustart.
    restarted = AlertEngine(
        session_factory=clean_database.session_factory, clock=clock, events=events
    )
    report = await restarted.evaluate(grow.id)
    assert report.resolved == raised


async def test_an_event_driven_alert_is_not_resolved_by_the_cycle(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    """Die zyklische Prüfung sieht den Gerätezustand nicht — sie darf einen
    berechtigten Geräte-Alarm nicht löschen."""
    grow = await _grow(committed_session, clock)
    await events.publish(
        DeviceHealthChanged(
            occurred_at=clock.now(),
            grow_id=grow.id,
            device_id="exhaust-main",
            status=HealthStatus.UNREACHABLE,
            previous=HealthStatus.OK,
        )
    )
    await engine.evaluate(grow.id)

    alert = await session.scalar(select(Alert).where(Alert.code == Code.DEVICE_FAILED.value))
    assert alert is not None
    await session.refresh(alert)
    assert alert.resolved_at is None


# ── Ereignisse auf dem Bus (WP-016a, Spec §44) ──────────────────────────────────
#
# Bis WP-016a schrieb die Engine nur in die Datenbank: ein Alert war erst beim nächsten
# Abfragen sichtbar. Für eine kritische Meldung ist das die falsche Reihenfolge.


async def test_a_raised_alert_is_published(
    engine: AlertEngine,
    events: EventBus,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    seen: list[AlertRaised] = []
    events.subscribe(AlertRaised, lambda event: seen.append(event))

    grow = await _grow(
        committed_session, clock, safety_limits={"max_temperature": 30.0}, temperature=38.0
    )
    # Zwei Durchläufe mit Zeitfortschritt: ein kritischer Alert braucht eine
    # Mindestdauer (Spec §38), der erste Durchlauf meldet nur „pending".
    await engine.evaluate(grow.id)
    clock.advance(600)
    await engine.evaluate(grow.id)

    assert len(seen) == 1
    assert seen[0].severity == Severity.CRITICAL.value
    assert seen[0].alert_id
    assert seen[0].grow_id == grow.id


async def test_a_lasting_condition_is_published_once(
    engine: AlertEngine,
    events: EventBus,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Ein anhaltender Zustand ist **ein** Alert — sonst käme das Ereignis nach einer
    Stunde 360-mal, und jeder Abnehmer müsste selbst entprellen."""
    seen: list[AlertRaised] = []
    events.subscribe(AlertRaised, lambda event: seen.append(event))

    grow = await _grow(
        committed_session, clock, safety_limits={"max_temperature": 30.0}, temperature=38.0
    )
    for _ in range(3):
        clock.advance(60)
        await engine.evaluate(grow.id)

    assert len(seen) == 1


async def test_a_resolved_alert_is_published(
    engine: AlertEngine,
    events: EventBus,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    resolved: list[AlertResolved] = []
    events.subscribe(AlertResolved, lambda event: resolved.append(event))

    grow = await _grow(
        committed_session, clock, safety_limits={"max_temperature": 30.0}, temperature=38.0
    )
    await engine.evaluate(grow.id)
    clock.advance(600)
    await engine.evaluate(grow.id)
    assert not resolved

    sensor = await committed_session.scalar(select(Sensor).where(Sensor.grow_id == grow.id))
    assert sensor is not None
    sensor.last_value = 24.0
    sensor.last_seen_at = clock.now()
    await committed_session.commit()

    await engine.evaluate(grow.id)

    assert len(resolved) == 1
    assert resolved[0].code == Code.TEMPERATURE_HIGH.value


# ── Tag- und Nacht-Zielbereiche (WP-088) ────────────────────────────────────────

TAG_UND_NACHT: dict[str, object] = {
    "temperature": {"min": 22.0, "target": 24.0, "max": 27.0},
    "temperature_night": {"min": 19.0, "target": 21.0, "max": 23.0},
}
LICHT_12_12 = {"on": "08:00", "off": "20:00", "ramp_min": 15}


async def _grow_with_light_plan(
    session: AsyncSession, clock: FrozenClock, temperature: float
) -> Grow:
    """Ein Grow mit Lichtplan 08:00–20:00 und getrennten Tag-/Nachtbereichen."""
    await ensure_sensor_types(session)
    grow = Grow(
        number=581,
        name="Tag und Nacht",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        safety_limits={"alerts": {"min_duration_s": 0}},
    )
    session.add(grow)
    await session.flush()
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=0,
            started_at=clock.now() - timedelta(days=2),
            targets=TAG_UND_NACHT,
            light_schedule=LICHT_12_12,
        )
    )
    session.add(
        Sensor(
            grow_id=grow.id,
            sensor_type_id="temperature",
            name="Canopy",
            last_value=temperature,
            last_seen_at=clock.now(),
        )
    )
    await session.commit()
    return grow


async def test_the_night_target_value_does_not_raise_an_alarm(
    clean_database: Database, committed_session: AsyncSession, events: EventBus
) -> None:
    """**Der auffälligste Teil des Fehlers: der angestrebte Wert löste einen Alarm aus.**

    21 °C ist der Nacht-Zielwert. Vorher wurde nachts der Tagbereich geprüft (ab 22 °C),
    und die Anlage meldete „zu kalt" für genau die Temperatur, auf die sie hinregeln
    sollte.
    """
    clock = FrozenClock(datetime(2026, 8, 3, 23, 0, tzinfo=UTC))
    grow = await _grow_with_light_plan(committed_session, clock, temperature=21.0)
    engine = AlertEngine(session_factory=clean_database.session_factory, clock=clock, events=events)
    assert (await engine.evaluate(grow.id)).raised == []


async def test_warm_nights_are_no_longer_swallowed(
    clean_database: Database, committed_session: AsyncSession, events: EventBus
) -> None:
    """**Die gefährlichere Hälfte des Fehlers.**

    26 °C liegt über dem Nachtmaximum von 23 °C — und im Tagbereich (22–27), gegen den
    vorher rund um die Uhr geprüft wurde. Eine zu warme Nacht blieb damit unbemerkt.
    """
    clock = FrozenClock(datetime(2026, 8, 3, 23, 0, tzinfo=UTC))
    grow = await _grow_with_light_plan(committed_session, clock, temperature=26.0)
    engine = AlertEngine(session_factory=clean_database.session_factory, clock=clock, events=events)
    assert (await engine.evaluate(grow.id)).raised, "26 °C sind nachts zu warm"


async def test_the_same_value_is_judged_differently_by_day(
    clean_database: Database, committed_session: AsyncSession, events: EventBus
) -> None:
    """Dieselben 26 °C sind tagsüber in Ordnung — das ist der ganze Sinn zweier Bereiche."""
    clock = FrozenClock(datetime(2026, 8, 3, 12, 0, tzinfo=UTC))
    grow = await _grow_with_light_plan(committed_session, clock, temperature=26.0)
    engine = AlertEngine(session_factory=clean_database.session_factory, clock=clock, events=events)
    assert (await engine.evaluate(grow.id)).raised == []


async def test_the_night_entry_never_becomes_an_alert_of_its_own(
    clean_database: Database, committed_session: AsyncSession, events: EventBus
) -> None:
    """`temperature_night` ist eine Schreibweise im Template, keine Messgrösse.

    Bliebe der Eintrag stehen, entstünde ein Alarm über eine Grösse, zu der es nie einen
    Messwert gibt — oder, schlimmer, gar keiner, weil er still übersprungen wird.
    """
    clock = FrozenClock(datetime(2026, 8, 3, 23, 0, tzinfo=UTC))
    grow = await _grow_with_light_plan(committed_session, clock, temperature=15.0)
    engine = AlertEngine(session_factory=clean_database.session_factory, clock=clock, events=events)
    report = await engine.evaluate(grow.id)
    assert report.raised, "15 °C sind auch nachts zu kalt"

    alerts = (
        await committed_session.scalars(
            select(Alert).where(Alert.grow_id == grow.id, Alert.resolved_at.is_(None))
        )
    ).all()
    assert {alert.subject_id for alert in alerts} == {"temperature"}


async def test_notification_contains_readable_grow_phase_and_unit(
    engine: AlertEngine,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    grow = await _grow(session, clock, targets={"temperature": {"max": 28}})
    captured: list[Notification] = []

    class Capture:
        name = "capture"

        async def send(self, notification: Notification) -> None:
            captured.append(notification)

    await engine._notify(  # noqa: SLF001 — verify metadata handed to channels
        [(Capture(), None)],
        Condition(
            code="target_out_of_range",
            severity=Severity.WARNING,
            message="temperature zu hoch",
            grow_id=grow.id,
            subject_type="sensor_type",
            subject_id="temperature",
            value=30,
            limit_value=28,
        ),
        480,
        session=session,
    )
    assert captured[0].grow_name == "#580 Alerts"
    assert captured[0].phase_name == "flowering"
    assert captured[0].subject_name == "Lufttemperatur"
    assert captured[0].unit == "celsius"


# ── Zielbereich einer berechneten Kennzahl (WP-201) ─────────────────────────────


async def _mit_vpd(
    session: AsyncSession, grow: Grow, clock: FrozenClock, wert: float, alter_s: float = 0.0
) -> None:
    """Legt einen berechneten VPD-Wert an — so, wie ihn `DerivedMetricsEngine` schreibt.

    **In `derived_metric`, nicht als Sensor.** Genau das ist der Punkt: VPD hat keinen
    Sensor und kein `last_value`, und bis WP-201 hat der Alarmpfad darum nur Sensoren
    gelesen.
    """
    session.add(
        DerivedMetric(
            time=clock.now() - timedelta(seconds=alter_s),
            grow_id=grow.id,
            zone_id="",
            metric="vpd",
            value=wert,
            unit="kpa",
        )
    )
    await session.commit()


async def test_a_calculated_vpd_outside_its_target_alerts(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """Der Befund, aus dem WP-201 entstand.

    Die Phasenvorlagen setzen seit jeher einen `vpd`-Zielbereich. Der Alarmpfad las bis
    WP-201 ausschliesslich `Sensor.last_value` — VPD hat keinen Sensor, also lief die
    Prüfung in `quantity not in readings → continue`. **Der Zielbereich stand in der
    Oberfläche und löste nie einen Alarm aus.**
    """
    grow = await _grow(
        committed_session,
        clock,
        targets={"vpd": {"min": 0.8, "target": 1.0, "max": 1.2}},
    )
    await _mit_vpd(committed_session, grow, clock, 1.8)

    report = await engine.evaluate(grow.id)

    assert Code.TARGET_OUT_OF_RANGE.value in report.pending


async def test_a_calculated_vpd_inside_its_target_is_quiet(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(
        committed_session,
        clock,
        targets={"vpd": {"min": 0.8, "target": 1.0, "max": 1.2}},
    )
    await _mit_vpd(committed_session, grow, clock, 1.0)

    report = await engine.evaluate(grow.id)

    assert report.raised == []
    assert Code.TARGET_OUT_OF_RANGE.value not in report.pending


async def test_a_stale_calculated_value_is_not_reported_as_a_silent_sensor(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """**Berechnetes geht nicht in die Veraltet-Meldung** — und das ist Absicht.

    VPD entsteht aus Temperatur und Feuchte. Bleiben die aus, meldete dieselbe Ursache
    sonst dreimal: einmal je Sensor und einmal für die Rechnung darüber. Die Regel steht
    im Modul selbst — „zwei Meldungen für einen Zustand sind eine zu viel".
    """
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"sensor_stale_timeout_s": 60},
        targets={"vpd": {"min": 0.8, "target": 1.0, "max": 1.2}},
    )
    await _mit_vpd(committed_session, grow, clock, 1.0, alter_s=3600)

    report = await engine.evaluate(grow.id)

    stale = [code for code in report.pending if code == Code.SENSOR_STALE.value]
    assert stale == [], "Eine berechnete Kennzahl ist kein Sensor, der schweigt."


async def test_a_measured_value_wins_over_a_calculated_one_of_the_same_name(
    engine: AlertEngine, committed_session: AsyncSession, clock: FrozenClock
) -> None:
    """Heute unmöglich — die Bezeichner sind disjunkt. Die Reihenfolge steht trotzdem fest.

    Sobald jemand einen Sensortyp „vpd" anlegt, soll nicht Dockers Wörterbuchreihenfolge
    entscheiden, welcher Wert gilt.
    """
    grow = await _grow(
        committed_session,
        clock,
        targets={"temperature": {"min": 22, "target": 25, "max": 28}},
        temperature=25.0,
    )
    committed_session.add(
        DerivedMetric(
            time=clock.now(),
            grow_id=grow.id,
            zone_id="",
            metric="temperature",
            value=99.0,
            unit="celsius",
        )
    )
    await committed_session.commit()

    report = await engine.evaluate(grow.id)

    assert Code.TARGET_OUT_OF_RANGE.value not in report.pending


# ── Wächter (WP-448) ────────────────────────────────────────────────────────────
#
# Drei Fehlerklassen, die in der Konfiguration liegen und nicht im Code: ein Gerät, das
# ständig schaltet, Zielbereiche, die einander widersprechen, und Geräte ohne bekannte Leistung.


async def _switching_device(
    session: AsyncSession, grow: Grow, clock: FrozenClock, *, switches: int, mode: str = "on_off"
) -> None:
    from automation.models import ActionOutcome, ActorType, AuditEntry, SubjectType
    from devices.models import ControlMode, Device

    session.add(
        Device(
            id="befeuchter",
            grow_id=grow.id,
            name="Luftbefeuchter",
            type="humidifier",
            driver_type="simulation",
            control_mode=ControlMode(mode),
            rated_power_w=20.0,
        )
    )
    await session.flush()
    for index in range(switches):
        session.add(
            AuditEntry(
                occurred_at=clock.now() - timedelta(minutes=5 * index + 1),
                actor_type=ActorType.AUTOMATION,
                subject_type=SubjectType.DEVICE,
                subject_id="befeuchter",
                action="set_output",
                grow_id=grow.id,
                outcome=ActionOutcome.APPLIED,
                reason="Regel",
                value_after={"output": 100.0 if index % 2 else 0.0},
            )
        )
    await session.commit()


async def test_a_device_that_switches_too_often_is_reported(
    engine: AlertEngine,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Befund site-001: Luftbefeuchter schaltete alle ~5 min, ohne dass es jemand meldete."""
    grow = await _grow(committed_session, clock, safety_limits={"max_temperature": 40.0})
    await _switching_device(committed_session, grow, clock, switches=8)

    report = await engine.evaluate(grow.id)

    alert = await session.scalar(select(Alert).where(Alert.code == Code.DEVICE_CYCLING.value))
    assert alert is not None
    assert alert.subject_id == "befeuchter"
    assert alert.severity is Severity.WARNING
    assert alert.value == pytest.approx(8.0)
    assert "Luftbefeuchter" in alert.message
    assert alert.id in report.raised


async def test_a_calm_device_is_not_reported(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(committed_session, clock, safety_limits={"max_temperature": 40.0})
    await _switching_device(committed_session, grow, clock, switches=3)

    await engine.evaluate(grow.id)

    assert (
        await session.scalar(select(Alert).where(Alert.code == Code.DEVICE_CYCLING.value)) is None
    )


async def test_a_dimmer_that_changes_often_is_not_cycling(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    """Ein stufenloser Regler ändert seinen Ausgang laufend — das ist Regeln, kein Takten."""
    grow = await _grow(committed_session, clock, safety_limits={"max_temperature": 40.0})
    await _switching_device(committed_session, grow, clock, switches=12, mode="percent")

    await engine.evaluate(grow.id)

    assert (
        await session.scalar(select(Alert).where(Alert.code == Code.DEVICE_CYCLING.value)) is None
    )


async def test_cycling_resolves_when_the_device_calms_down(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(committed_session, clock, safety_limits={"max_temperature": 40.0})
    await _switching_device(committed_session, grow, clock, switches=8)
    await engine.evaluate(grow.id)

    clock.advance(4000)  # die Schaltungen liegen jetzt länger als eine Stunde zurück
    report = await engine.evaluate(grow.id)

    assert report.resolved


async def test_the_switch_limit_can_be_turned_off(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 40.0, "alerts": {"max_switches_per_hour": None}},
    )
    await _switching_device(committed_session, grow, clock, switches=20)

    await engine.evaluate(grow.id)

    assert (
        await session.scalar(select(Alert).where(Alert.code == Code.DEVICE_CYCLING.value)) is None
    )


INCONSISTENT_TARGETS: dict[str, object] = {
    # Bei 22–28 °C und 50–70 % Feuchte liegt das VPD zwischen 0,6 und 1,9 kPa — 2,5–3,0 nie.
    "temperature": {"min": 22.0, "target": 25.0, "max": 28.0},
    "humidity": {"min": 50.0, "target": 60.0, "max": 70.0},
    "vpd": {"min": 2.5, "target": 2.7, "max": 3.0},
}


async def test_targets_that_cannot_be_met_together_are_reported(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    grow = await _grow(
        committed_session,
        clock,
        safety_limits={"max_temperature": 40.0},
        targets=INCONSISTENT_TARGETS,
    )

    await engine.evaluate(grow.id)

    alert = await session.scalar(select(Alert).where(Alert.code == Code.TARGETS_INCONSISTENT.value))
    assert alert is not None
    assert "passen nicht zusammen" in alert.message


async def test_humidity_band_outside_the_phase_range_is_reported(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    """Die Boxen überlappen sich, aber bei der **Ziel**-Temperatur verlangt das VPD-Ziel 68–78 %
    Feuchte, die Phase erlaubt nur 50–62 % (die Lage von site-001 vor WP-445, gespiegelt)."""
    targets: dict[str, object] = {
        "temperature": {"min": 20.0, "target": 25.0, "max": 28.0},
        "humidity": {"min": 50.0, "target": 55.0, "max": 62.0},
        "vpd": {"min": 0.7, "target": 0.85, "max": 1.0},
    }
    grow = await _grow(
        committed_session, clock, safety_limits={"max_temperature": 40.0}, targets=targets
    )

    await engine.evaluate(grow.id)

    alert = await session.scalar(select(Alert).where(Alert.code == Code.TARGETS_INCONSISTENT.value))
    assert alert is not None
    assert alert.subject_id == "humidity"


async def test_consistent_targets_do_not_alert(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    targets: dict[str, object] = {
        "temperature": {"min": 22.0, "target": 25.0, "max": 28.0},
        "humidity": {"min": 58.0, "target": 65.0, "max": 75.0},
        "vpd": {"min": 0.7, "target": 0.85, "max": 1.0},
    }
    grow = await _grow(
        committed_session, clock, safety_limits={"max_temperature": 40.0}, targets=targets
    )

    await engine.evaluate(grow.id)

    assert (
        await session.scalar(select(Alert).where(Alert.code == Code.TARGETS_INCONSISTENT.value))
        is None
    )


async def test_a_device_without_any_power_is_reported_as_information(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    from devices.models import Device

    grow = await _grow(committed_session, clock, safety_limits={"max_temperature": 40.0})
    committed_session.add(
        Device(
            id="dimmer",
            grow_id=grow.id,
            name="Abluft",
            type="exhaust",
            driver_type="simulation",
            created_at=clock.now() - timedelta(days=2),
        )
    )
    await committed_session.commit()

    await engine.evaluate(grow.id)

    alert = await session.scalar(select(Alert).where(Alert.code == Code.POWER_DATA_MISSING.value))
    assert alert is not None
    assert alert.severity is Severity.INFO
    assert alert.subject_id == "dimmer"


async def test_a_device_with_rated_power_is_not_reported(
    engine: AlertEngine, committed_session: AsyncSession, session: AsyncSession, clock: FrozenClock
) -> None:
    from devices.models import Device

    grow = await _grow(committed_session, clock, safety_limits={"max_temperature": 40.0})
    committed_session.add(
        Device(
            id="dimmer",
            grow_id=grow.id,
            name="Abluft",
            type="exhaust",
            driver_type="simulation",
            rated_power_w=85.0,
            created_at=clock.now() - timedelta(days=2),
        )
    )
    await committed_session.commit()

    await engine.evaluate(grow.id)

    assert (
        await session.scalar(select(Alert).where(Alert.code == Code.POWER_DATA_MISSING.value))
        is None
    )


# ── Backup-Alarm (WP-465) ──────────────────────────────────────────────────────


async def test_a_failed_backup_raises_one_alert_and_a_good_one_resolves_it(
    engine: AlertEngine, clean_database: Database, events: EventBus, clock: FrozenClock
) -> None:
    from core.backup_events import BackupFailed, BackupRecovered

    for _ in range(2):  # zwei Fehlschläge hintereinander sind **ein** Alert
        await events.publish(BackupFailed(occurred_at=clock.now(), detail="USB-Stick fehlt"))
    async with clean_database.session_factory() as session:
        rows = (await session.scalars(select(Alert).where(Alert.code == "backup_failed"))).all()
    assert len(rows) == 1 and rows[0].resolved_at is None and rows[0].grow_id is None
    assert "USB-Stick fehlt" in rows[0].message

    await events.publish(BackupRecovered(occurred_at=clock.now()))
    async with clean_database.session_factory() as session:
        rows = (await session.scalars(select(Alert).where(Alert.code == "backup_failed"))).all()
    assert rows[0].resolved_at is not None


async def test_low_usb_storage_raises_one_alert_and_recovery_resolves_it(
    engine: AlertEngine, clean_database: Database, events: EventBus, clock: FrozenClock
) -> None:
    """WP-515: derselbe Mechanismus wie beim Backup-Alarm, für den geteilten USB-Stick."""
    from core.usb_events import UsbStorageLow, UsbStorageRecovered

    for _ in range(2):  # zwei Meldungen hintereinander sind **ein** Alert
        await events.publish(
            UsbStorageLow(occurred_at=clock.now(), detail="USB-Stick: nur noch 0.4 GB frei")
        )
    async with clean_database.session_factory() as session:
        rows = (await session.scalars(select(Alert).where(Alert.code == "usb_storage_low"))).all()
    assert len(rows) == 1 and rows[0].resolved_at is None and rows[0].grow_id is None
    assert "0.4 GB" in rows[0].message

    await events.publish(UsbStorageRecovered(occurred_at=clock.now()))
    async with clean_database.session_factory() as session:
        rows = (await session.scalars(select(Alert).where(Alert.code == "usb_storage_low"))).all()
    assert rows[0].resolved_at is not None


async def test_the_scheduler_stays_quiet_when_alerts_are_switched_off(
    clean_database: Database, clock: FrozenClock, events: EventBus, tmp_path: Path
) -> None:
    from core.backup_events import BackupFailed
    from core.backup_scheduler import BackupScheduler

    seen: list[object] = []

    async def collect(event: BackupFailed) -> None:
        seen.append(event)

    events.subscribe(BackupFailed, collect)
    scheduler = BackupScheduler(
        session_factory=clean_database.session_factory,
        clock=clock,
        directory=tmp_path,
        media_root=None,
        interval_h=24.0,
        keep=1,
        min_free_gb=10**9,  # zu wenig Platz -> der Lauf scheitert
        events=events,
        notify=True,
    )
    await scheduler.run_once(force=True)
    assert len(seen) == 1
    scheduler.configure(
        enabled=True,
        interval_h=24.0,
        keep=1,
        cron=None,
        target="internal",
        media_root=None,
        notify=False,
    )
    await scheduler.run_once(force=True)
    assert len(seen) == 1, "abgeschaltet: kein weiterer Alarm"
