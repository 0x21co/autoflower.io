"""Automations-Scheduler (Spec §17, §18, §34).

Hier schliesst sich der Kreis: Messwerte → Regeln → Safety Policy → Treiber → Audit.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from automation.engine import ControllerStatus
from automation.gateway import ActuationGateway
from automation.models import ActionOutcome, ActorType, AuditEntry, Automation
from automation.rules import Action, Priority, Rule, Threshold, Trigger, rule_to_columns
from automation.scheduler import AutomationScheduler, SaturationTracker
from core.clock import FrozenClock
from core.database import Database
from core.events import EventBus
from devices.manager import DeviceManager
from devices.models import ControlMode, Device
from devices.models import DeviceState as DeviceStateRow
from devices.registry import DriverRegistry
from grow.models import Grow, GrowPhase, GrowStatus, Zone
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
def registry() -> DriverRegistry:
    instance = DriverRegistry()
    instance.discover()
    return instance


@pytest.fixture
async def manager(
    clean_database: Database, clock: FrozenClock, events: EventBus, registry: DriverRegistry
) -> AsyncIterator[DeviceManager]:
    instance = DeviceManager(
        session_factory=clean_database.session_factory,
        clock=clock,
        events=events,
        build_driver=lambda driver_type, device_id, config: registry.create(
            driver_type, device_id=device_id, config=config, clock=clock
        ),
    )
    try:
        yield instance
    finally:
        await instance.stop()


@pytest.fixture
def scheduler(
    clean_database: Database,
    clock: FrozenClock,
    events: EventBus,
    manager: DeviceManager,
) -> AutomationScheduler:
    gateway = ActuationGateway(
        session_factory=clean_database.session_factory,
        clock=clock,
        events=events,
        devices=manager,
    )
    return AutomationScheduler(
        session_factory=clean_database.session_factory,
        clock=clock,
        events=events,
        devices=manager,
        gateway=gateway,
    )


async def _setup(
    session: AsyncSession,
    clock: FrozenClock,
    humidity: float = 68.0,
    autonomy_level: int = 1,
    safety_limits: dict[str, object] | None = None,
    status: GrowStatus = GrowStatus.ACTIVE,
    rule: Rule | None = None,
) -> Grow:
    await ensure_sensor_types(session)
    grow = Grow(
        number=520,
        name="Scheduler",
        status=status,
        started_at=date(2026, 8, 1),
        autonomy_level=autonomy_level,
        safety_limits=safety_limits or {},
    )
    session.add(grow)
    await session.flush()
    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    session.add(zone)
    await session.flush()
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=0,
            started_at=clock.now(),
            targets={"humidity": {"min": 45, "target": 55, "max": 62}},
        )
    )

    sensor = Sensor(
        grow_id=grow.id,
        zone_id=zone.id,
        sensor_type_id="humidity",
        name="Canopy Feuchte",
        last_value=humidity,
        last_seen_at=clock.now(),
    )
    session.add(sensor)
    await session.flush()
    session.add(
        Measurement(
            time=clock.now(),
            sensor_id=sensor.id,
            grow_id=grow.id,
            zone_id=zone.id,
            sensor_type_id="humidity",
            value=humidity,
            unit="percent",
        )
    )

    device = Device(
        id="exhaust-main",
        grow_id=grow.id,
        zone_id=zone.id,
        name="Main Exhaust",
        type="exhaust",
        driver_type="simulation",
        driver_config={"rated_power_w": 85.0, "initial_output": 40.0},
        control_mode=ControlMode.PERCENT,
    )
    session.add(device)
    await session.flush()
    session.add(
        DeviceStateRow(
            device_id=device.id,
            power=True,
            output=40.0,
            changed_at=clock.now() - timedelta(hours=1),
        )
    )

    effective = rule or Rule(
        name="humidity-control",
        trigger=Trigger(key="humidity", threshold=Threshold(above=62.0)),
        action=Action(device="exhaust-main", output=75.0),
        cooldown_s=300,
        priority=Priority.HIGH,
    )
    row = Automation(grow_id=grow.id, name=effective.name)
    for key, value in rule_to_columns(effective).items():
        setattr(row, key, value)
    session.add(row)
    await session.commit()
    return grow


# ── Geschlossener Kreis ─────────────────────────────────────────────────────────


async def test_a_cycle_applies_the_rule(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    grow = await _setup(committed_session, clock)
    await manager.start()

    reports = await scheduler.run_once()

    assert len(reports) == 1
    report = reports[0]
    assert report.grow_id == grow.id
    assert report.proposed == 1
    assert report.applied == 1
    assert manager.snapshot("exhaust-main").state.output == 75.0
    assert "exhaust-main → 75 %" in report.lines[0]


async def test_the_cycle_writes_an_audit_entry(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await manager.start()
    await scheduler.run_once()

    entry = await session.scalar(
        select(AuditEntry).where(AuditEntry.actor_type == ActorType.AUTOMATION)
    )
    assert entry is not None
    assert entry.automation_name == "humidity-control"
    assert entry.outcome is ActionOutcome.APPLIED
    assert "humidity über 62" in entry.reason
    assert entry.observations["from_output"] == 40.0


async def test_the_cooldown_is_set_after_execution(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await manager.start()
    await scheduler.run_once()

    row = await session.scalar(select(Automation))
    assert row is not None
    await session.refresh(row)
    assert row.last_triggered_at == clock.now()
    assert row.trigger_count == 1


async def test_the_cooldown_prevents_a_second_action(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await manager.start()
    await scheduler.run_once()

    # Gerät von Hand zurückstellen, damit die Regel wieder etwas ändern *würde*.
    await manager.record_state(
        "exhaust-main",
        manager.snapshot("exhaust-main").state.with_output(40.0),
        source="user",
    )
    reports = await scheduler.run_once()
    assert reports[0].applied == 0
    assert reports[0].skipped >= 1


async def test_a_blocked_action_does_not_start_the_cooldown(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Eine einmalige Blockade darf eine Regel nicht für die Cooldown-Dauer stilllegen."""
    await _setup(committed_session, clock, autonomy_level=0)
    await manager.start()

    report = (await scheduler.run_once())[0]
    assert report.blocked == 1
    assert report.applied == 0

    row = await session.scalar(select(Automation))
    assert row is not None
    await session.refresh(row)
    assert row.last_triggered_at is None


async def test_a_clamped_action_counts_as_applied_and_clamped(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock, safety_limits={"max_device_output": 60.0})
    await manager.start()

    report = (await scheduler.run_once())[0]
    assert report.applied == 1
    assert report.clamped == 1
    assert manager.snapshot("exhaust-main").state.output == 60.0


async def test_below_the_threshold_nothing_happens(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock, humidity=55.0)
    await manager.start()

    report = (await scheduler.run_once())[0]
    assert report.proposed == 0
    assert report.skipped == 1
    assert manager.snapshot("exhaust-main").state.output == 40.0


async def test_only_active_grows_are_processed(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Ein abgeschlossener Grow soll nicht mehr geregelt werden."""
    await _setup(committed_session, clock, status=GrowStatus.COMPLETED)
    await manager.start()
    assert await scheduler.run_once() == []


async def test_a_broken_grow_does_not_stop_the_others(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Ein Grow mit unlesbarer Sicherheitskonfiguration darf die anderen nicht mitnehmen."""
    await _setup(committed_session, clock)
    broken = Grow(
        number=521,
        name="Kaputt",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        safety_limits={"quatsch": 1},
    )
    committed_session.add(broken)
    await committed_session.commit()
    await manager.start()

    reports = await scheduler.run_once()
    # Der gesunde Grow wurde abgearbeitet; der kaputte hat keine Geräte und damit
    # keine Vorschläge — er scheitert erst, wenn eine Aktion durch das Gateway ginge.
    assert any(report.applied == 1 for report in reports)


async def test_the_report_is_kept_per_grow(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    grow = await _setup(committed_session, clock)
    await manager.start()
    await scheduler.run_once()
    assert grow.id in scheduler.last_reports
    assert scheduler.last_reports[grow.id].applied == 1


def test_the_duration_reaches_the_safety_policy() -> None:
    """**Ohne Dauer ist die Wassermenge offen.**

    `max_watering_ml` rechnet aus Durchfluss, Stellwert und Dauer (§35). Bis zum
    Code-Review liess `_to_request` die Dauer weg: die Grenze meldete sich in jedem
    Zyklus als *ungeprüft* — eine Grenze, die gesetzt ist und nicht greift.
    """
    from automation.engine import ProposedAction
    from automation.scheduler import _to_request

    vorschlag = ProposedAction(
        device_id="pumpe",
        output=100.0,
        power=True,
        reason="Test",
        automation_id=None,
        automation_name="Giessen",
        priority=Priority.NORMAL,
        from_output=0.0,
        trigger_value=None,
        duration_s=120,
    )
    assert _to_request(vorschlag).duration_s == 120


def test_the_trigger_key_becomes_the_quantity_for_output_hold_checks() -> None:
    """WP-472: `ActuationRequest.quantity` kommt aus `inputs['trigger']`, damit eine
    `OutputHold` einer anderen Messgrösse diese Regel nicht mitsperrt."""
    from automation.engine import ProposedAction
    from automation.scheduler import _to_request

    vorschlag = ProposedAction(
        device_id="acabluft",
        output=60.0,
        power=True,
        reason="Test",
        automation_id=None,
        automation_name="ai:acabluft:temperatur",
        priority=Priority.NORMAL,
        from_output=40.0,
        trigger_value=26.0,
        inputs={"trigger": "temperature"},
    )
    assert _to_request(vorschlag).quantity == "temperature"


# ── Dauerhaft fehlschlagende Regel (WP-456b, Anlass WP-381) ─────────────────────


async def test_a_rule_failing_for_several_cycles_in_a_row_is_reported(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WP-381 lief 20 Stunden mit 4818 Fehlschlägen, bevor jemand es bemerkte — die
    Fehlerisolation je Regel verhinderte den Totalausfall des Grows, meldete aber
    nichts. Nach drei aufeinanderfolgenden `EVALUATION_ERROR`-Zyklen muss jetzt genau
    ein `RuleEvaluationFailing`-Event kommen, danach keins mehr für dieselbe Regel."""
    import automation.scheduler as scheduler_module
    from automation.engine import GrowState, ProposedAction, RuleEngine, SkippedRule
    from automation.events import RuleEvaluationFailing

    broken = Rule(
        name="kaputt-dauerhaft",
        trigger=Trigger(key="humidity", threshold=Threshold(above=62.0)),
        action=Action(device="exhaust-main", output=75.0),
        cooldown_s=0,
    )
    await _setup(committed_session, clock, rule=broken)
    await manager.start()

    class SurprisingEngine(RuleEngine):
        def _evaluate_one(
            self, row: Automation | None, rule: Rule, state: GrowState
        ) -> list[ProposedAction | SkippedRule]:
            if rule.name == "kaputt-dauerhaft":
                raise RuntimeError("unerwartete Regelform")
            return super()._evaluate_one(row, rule, state)

    monkeypatch.setattr(scheduler_module, "RuleEngine", SurprisingEngine)

    failing: list[RuleEvaluationFailing] = []
    events.subscribe(RuleEvaluationFailing, lambda event: failing.append(event))

    await scheduler.run_once()
    await scheduler.run_once()
    assert failing == [], "vor der Schwelle darf noch nichts gemeldet werden"

    await scheduler.run_once()
    assert len(failing) == 1
    assert failing[0].automation_name == "kaputt-dauerhaft"
    assert "RuntimeError" in failing[0].detail

    await scheduler.run_once()
    assert len(failing) == 1, "keine zweite Meldung für denselben anhaltenden Zustand"


async def test_a_recovered_rule_is_reported_once(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import automation.scheduler as scheduler_module
    from automation.engine import GrowState, ProposedAction, RuleEngine, SkippedRule
    from automation.events import RuleEvaluationFailing, RuleEvaluationRecovered

    broken = Rule(
        name="kaputt-dauerhaft",
        trigger=Trigger(key="humidity", threshold=Threshold(above=62.0)),
        action=Action(device="exhaust-main", output=75.0),
        cooldown_s=0,
    )
    await _setup(committed_session, clock, rule=broken)
    await manager.start()

    class SurprisingEngine(RuleEngine):
        def _evaluate_one(
            self, row: Automation | None, rule: Rule, state: GrowState
        ) -> list[ProposedAction | SkippedRule]:
            if rule.name == "kaputt-dauerhaft":
                raise RuntimeError("unerwartete Regelform")
            return super()._evaluate_one(row, rule, state)

    monkeypatch.setattr(scheduler_module, "RuleEngine", SurprisingEngine)

    recovered: list[RuleEvaluationRecovered] = []
    events.subscribe(RuleEvaluationFailing, lambda event: None)
    events.subscribe(RuleEvaluationRecovered, lambda event: recovered.append(event))

    for _ in range(3):
        await scheduler.run_once()

    monkeypatch.setattr(scheduler_module, "RuleEngine", RuleEngine)
    await scheduler.run_once()

    assert len(recovered) == 1
    assert recovered[0].automation_name == "kaputt-dauerhaft"

    await scheduler.run_once()
    assert len(recovered) == 1, "keine zweite Meldung, solange die Regel gesund bleibt"


# ── Dauerhaft von der Safety Policy abgelehnte Regel (WP-461) ───────────────────


async def test_a_rule_blocked_for_several_cycles_in_a_row_is_reported(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    """Anders als WP-456b (Programmfehler in der Regel) ist die Regel hier fehlerfrei —
    Autonomie-Level 0 lässt keine `automation`-Aktion zu (Spec §3), und die Safety
    Policy lehnt den Vorschlag darum jeden Zyklus gleich ab. Nach drei Zyklen in Folge
    muss genau ein `RuleActionBlocked`-Event kommen."""
    from automation.events import RuleActionBlocked

    await _setup(committed_session, clock, autonomy_level=0)
    await manager.start()

    blocked: list[RuleActionBlocked] = []
    events.subscribe(RuleActionBlocked, lambda event: blocked.append(event))

    await scheduler.run_once()
    await scheduler.run_once()
    assert blocked == [], "vor der Schwelle darf noch nichts gemeldet werden"

    await scheduler.run_once()
    assert len(blocked) == 1
    assert blocked[0].automation_name == "humidity-control"
    assert "autonomy_level" in blocked[0].detail

    await scheduler.run_once()
    assert len(blocked) == 1, "keine zweite Meldung für denselben anhaltenden Zustand"


async def test_a_rule_that_starts_getting_through_is_reported_as_recovered(
    scheduler: AutomationScheduler,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    events: EventBus,
    clock: FrozenClock,
) -> None:
    from automation.events import RuleActionBlocked, RuleActionBlockedRecovered

    grow = await _setup(committed_session, clock, autonomy_level=0)
    await manager.start()

    recovered: list[RuleActionBlockedRecovered] = []
    events.subscribe(RuleActionBlocked, lambda event: None)
    events.subscribe(RuleActionBlockedRecovered, lambda event: recovered.append(event))

    for _ in range(3):
        await scheduler.run_once()

    grow_row = await session.get(Grow, grow.id)
    assert grow_row is not None
    grow_row.autonomy_level = 1
    await session.commit()

    await scheduler.run_once()
    assert len(recovered) == 1
    assert recovered[0].automation_name == "humidity-control"

    await scheduler.run_once()
    assert len(recovered) == 1, "keine zweite Meldung, solange die Regel durchkommt"


# ── Hintergrundschleife ─────────────────────────────────────────────────────────


async def test_start_and_stop_are_idempotent(scheduler: AutomationScheduler) -> None:
    await scheduler.start()
    await scheduler.start()
    await scheduler.stop()
    await scheduler.stop()


# ── Regler am Anschlag, Ziel unerreichbar (WP-467) ──────────────────────────────


def _saturated(saturated: bool = True) -> ControllerStatus:
    return ControllerStatus(
        automation_id="auto-1",
        automation_name="ai:abluft:temperatur",
        device_id="abluft",
        saturated=saturated,
        metric="temperature",
        measurement=25.4,
        target=25.0,
        output=100.0,
    )


def test_a_controller_at_the_limit_is_reported_only_after_the_threshold() -> None:
    """Sättigung für sich ist harmlos — nach einem Lichtwechsel ist sie die richtige
    Antwort. Erst wenn sie anhält, ist der Zielwert mit diesem Gerät unerreichbar."""
    tracker = SaturationTracker(threshold_s=1800.0)
    start = datetime(2026, 9, 21, 12, 0, tzinfo=UTC)

    faellig, _ = tracker.update(start, [_saturated()])
    assert faellig == []

    faellig, _ = tracker.update(start + timedelta(seconds=1700), [_saturated()])
    assert faellig == [], "vor der Schwelle wird nichts gemeldet"

    faellig, _ = tracker.update(start + timedelta(seconds=1900), [_saturated()])
    assert len(faellig) == 1
    assert faellig[0][1] == pytest.approx(1900.0), "die Dauer gehört in die Meldung"

    faellig, _ = tracker.update(start + timedelta(seconds=5000), [_saturated()])
    assert faellig == [], "keine zweite Meldung für denselben anhaltenden Zustand"


def test_a_controller_coming_off_the_limit_is_reported_as_recovered() -> None:
    tracker = SaturationTracker(threshold_s=1800.0)
    start = datetime(2026, 9, 21, 12, 0, tzinfo=UTC)

    tracker.update(start, [_saturated()])
    tracker.update(start + timedelta(seconds=1900), [_saturated()])

    _, erholt = tracker.update(start + timedelta(seconds=2000), [_saturated(False)])
    assert len(erholt) == 1
    assert erholt[0].device_id == "abluft"

    _, erholt = tracker.update(start + timedelta(seconds=2100), [_saturated(False)])
    assert erholt == [], "erholt ist erholt — keine Wiederholung"


def test_a_controller_below_the_threshold_reports_no_recovery() -> None:
    """Ohne Meldung keine Entwarnung — sonst käme eine Entwarnung für etwas, das nie
    gemeldet wurde."""
    tracker = SaturationTracker(threshold_s=1800.0)
    start = datetime(2026, 9, 21, 12, 0, tzinfo=UTC)

    tracker.update(start, [_saturated()])
    _, erholt = tracker.update(start + timedelta(seconds=60), [_saturated(False)])
    assert erholt == []


def test_cycles_without_the_controller_do_not_reset_the_clock() -> None:
    """Der Scheduler läuft alle 10 s, der Regler rechnet alle 60 s. Zyklen, in denen er
    gar nicht dran war, fehlen in der Liste und dürfen den Stand nicht zurücksetzen —
    sonst käme die Meldung nie (siehe `ControllerStatus`)."""
    tracker = SaturationTracker(threshold_s=1800.0)
    start = datetime(2026, 9, 21, 12, 0, tzinfo=UTC)

    tracker.update(start, [_saturated()])
    for sekunde in range(10, 1900, 10):
        faellig, _ = tracker.update(start + timedelta(seconds=sekunde), [])
        assert faellig == []

    faellig, _ = tracker.update(start + timedelta(seconds=1900), [_saturated()])
    assert len(faellig) == 1, "die Uhr lief trotz der Lücken weiter"
