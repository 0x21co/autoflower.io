"""Actuation Gateway (ADR-0004, Spec §2, §34, §36, §56)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from automation.events import ActionExecuted
from automation.gateway import ActuationGateway, ActuationResult
from automation.models import ActionOutcome, ActorType, AuditEntry, OutputHold
from automation.safety import Actor, ActuationRequest, Verdict
from core.clock import FrozenClock
from core.database import Database
from core.errors import NotFoundError
from core.events import EventBus
from devices.manager import DeviceManager
from devices.models import ControlMode, Device
from devices.models import DeviceState as DeviceStateRow
from devices.registry import DriverRegistry
from grow.models import Grow, GrowStatus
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
def gateway(
    clean_database: Database,
    clock: FrozenClock,
    events: EventBus,
    manager: DeviceManager,
) -> ActuationGateway:
    return ActuationGateway(
        session_factory=clean_database.session_factory,
        clock=clock,
        events=events,
        devices=manager,
    )


async def _setup(
    session: AsyncSession,
    clock: FrozenClock,
    safety_limits: dict[str, object] | None = None,
    autonomy_level: int = 1,
    device_type: str = "exhaust",
    driver_config: dict[str, object] | None = None,
    initial_output: float = 40.0,
    with_measurement: bool = True,
    **device_fields: object,
) -> Grow:
    await ensure_sensor_types(session)
    grow = Grow(
        number=500,
        name="Gateway",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        autonomy_level=autonomy_level,
        safety_limits=safety_limits or {},
    )
    session.add(grow)
    await session.flush()

    config: dict[str, object] = {
        "rated_power_w": 85.0,
        "initial_output": initial_output,
    }
    if driver_config:
        config.update(driver_config)
    device = Device(
        id="exhaust-main",
        grow_id=grow.id,
        name="Main Exhaust",
        type=device_type,
        driver_type="simulation",
        driver_config=config,
        control_mode=ControlMode.PERCENT,
        **device_fields,
    )
    session.add(device)
    await session.flush()
    session.add(
        DeviceStateRow(
            device_id=device.id,
            power=initial_output > 0.0,
            output=initial_output,
            changed_at=clock.now() - timedelta(hours=1),
        )
    )

    if with_measurement:
        sensor = Sensor(
            grow_id=grow.id,
            sensor_type_id="temperature",
            name="Canopy",
            last_value=25.0,
            last_seen_at=clock.now(),
        )
        session.add(sensor)
        await session.flush()
        session.add(
            Measurement(
                time=clock.now(),
                sensor_id=sensor.id,
                grow_id=grow.id,
                sensor_type_id="temperature",
                value=25.0,
                unit="celsius",
            )
        )
    await session.commit()
    return grow


def _request(
    output: float = 70.0, actor: Actor = Actor.AUTOMATION, **kwargs: object
) -> ActuationRequest:
    return ActuationRequest(
        device_id="exhaust-main",
        output=output,
        actor=actor,
        reason=str(kwargs.pop("reason", "Feuchte über Ziel")),
        **kwargs,  # type: ignore[arg-type]
    )


# ── Ausführung ──────────────────────────────────────────────────────────────────


async def test_an_allowed_action_reaches_the_device(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await manager.start()

    result = await gateway.apply(_request(output=70.0))

    assert result.executed
    assert result.applied == 70.0
    assert result.decision.verdict is Verdict.ALLOW
    assert manager.snapshot("exhaust-main").state.output == 70.0


async def test_every_action_is_recorded(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Spec §56: nichts darf stillschweigend passieren."""
    grow = await _setup(committed_session, clock)
    await manager.start()

    result = await gateway.apply(
        _request(output=70.0, reason="Feuchte steigt schneller als erwartet")
    )

    entry = await session.get(AuditEntry, result.audit_id)
    assert entry is not None
    assert entry.actor_type is ActorType.AUTOMATION
    assert entry.subject_id == "exhaust-main"
    assert entry.action == "set_output"
    assert entry.grow_id == grow.id
    assert entry.outcome is ActionOutcome.APPLIED
    assert entry.reason == "Feuchte steigt schneller als erwartet"
    assert entry.value_before == {"output": 40.0}
    assert entry.value_after == {"output": 70.0}
    assert entry.effect_window_s is not None


async def test_state_and_audit_are_written_together(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """WP-507: `device_state` und Audit-Eintrag stehen nach dem Schalten beide in der Datenbank."""
    await _setup(committed_session, clock)
    await manager.start()

    result = await gateway.apply(_request(output=70.0))

    stored = await session.get(DeviceStateRow, "exhaust-main")
    assert stored is not None
    assert stored.output == 70.0
    assert await session.get(AuditEntry, result.audit_id) is not None


async def test_a_crash_before_commit_leaves_neither_audit_nor_state(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """WP-507: bricht der Ablauf vor dem gemeinsamen Commit ab, gibt es keine Halbwahrheit."""
    await _setup(committed_session, clock)
    await manager.start()
    before = manager.snapshot("exhaust-main").state.output
    stored_before = await session.get(DeviceStateRow, "exhaust-main")
    output_before = stored_before.output if stored_before else None
    audits_before = len((await session.execute(select(AuditEntry))).scalars().all())

    async def crash(*args: object, **kwargs: object) -> str:
        raise RuntimeError("Absturz zwischen Zustand und Audit")

    monkeypatch.setattr(gateway, "_record", crash)
    with pytest.raises(RuntimeError):
        await gateway.apply(_request(output=70.0))

    session.expire_all()
    stored = await session.get(DeviceStateRow, "exhaust-main")
    assert (stored.output if stored else None) == output_before
    assert len((await session.execute(select(AuditEntry))).scalars().all()) == audits_before
    assert manager.snapshot("exhaust-main").state.output == before


async def test_a_blocked_action_is_also_recorded(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Eine blockierte Aktion, die niemand sieht, ist schlimmer als eine ausgeführte:
    der Benutzer glaubt, seine Regel arbeite (Spec §34)."""
    await _setup(committed_session, clock, autonomy_level=0)
    await manager.start()

    result = await gateway.apply(_request(output=70.0))

    assert not result.executed
    assert result.decision.verdict is Verdict.BLOCK
    entry = await session.get(AuditEntry, result.audit_id)
    assert entry is not None
    assert entry.outcome is ActionOutcome.BLOCKED
    assert entry.blocked_reason is not None
    assert "autonomy_level" in entry.blocked_reason
    assert entry.value_after == {}


async def test_a_blocked_action_leaves_the_device_alone(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock, autonomy_level=0)
    await manager.start()
    await gateway.apply(_request(output=70.0))
    assert manager.snapshot("exhaust-main").state.output == 40.0


async def test_a_clamped_action_is_recorded_as_clamped(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Das Beispiel aus Spec §34, hier bis zum Protokoll."""
    await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await manager.start()

    result = await gateway.apply(_request(output=100.0))

    assert result.applied == 85.0
    assert result.decision.verdict is Verdict.CLAMP
    entry = await session.get(AuditEntry, result.audit_id)
    assert entry is not None
    assert entry.outcome is ActionOutcome.CLAMPED
    assert entry.blocked_reason is not None
    assert "85" in entry.blocked_reason


async def test_observations_and_prediction_are_kept(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Die Zahlen aus dem Beispiel in Spec §2."""
    await _setup(committed_session, clock)
    await manager.start()

    result = await gateway.apply(
        ActuationRequest(
            device_id="exhaust-main",
            output=51.0,
            actor=Actor.AUTOMATION,
            automation_name="Climate Autopilot",
            reason="Humidity rising faster than expected",
            observations={"rh": 62.4, "target_rh": 58.0, "rate_per_10min": 1.8},
            prediction={"rh_in_30min": 66.1},
            confidence=0.91,
        )
    )

    entry = await session.get(AuditEntry, result.audit_id)
    assert entry is not None
    assert entry.automation_name == "Climate Autopilot"
    assert entry.confidence == pytest.approx(0.91)
    assert entry.observations["rate_per_10min"] == 1.8
    assert entry.prediction["rh_in_30min"] == 66.1


async def test_an_unknown_device_raises(gateway: ActuationGateway) -> None:
    with pytest.raises(NotFoundError):
        await gateway.apply(_request())


async def test_a_driver_failure_is_recorded_not_raised(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Der Scheduler darf an einem defekten Gerät nicht abbrechen."""
    await _setup(committed_session, clock)
    await manager.start()
    manager.driver("exhaust-main").config["fail"] = True  # type: ignore[attr-defined]

    result = await gateway.apply(_request(output=70.0))

    assert result.error is not None
    assert not result.executed
    entry = await session.get(AuditEntry, result.audit_id)
    assert entry is not None
    assert entry.outcome is ActionOutcome.FAILED
    assert entry.blocked_reason is not None


async def test_a_failed_device_is_not_retried_immediately(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """WP-351: live beobachtet — eine Regel ohne eigenen Cooldown (§20, PID) wiederholte
    einen an der Cloud gescheiterten Schreibversuch bei jedem Scheduler-Takt, kollidierte
    dabei mit manuellen Änderungen desselben Geräts über die Oberfläche. Das Gateway
    muss ein Gerät nach einem Fehler für eine kurze Zeit in Ruhe lassen — geräteweit,
    unabhängig von der Regel, die den nächsten Versuch vorschlägt."""
    await _setup(committed_session, clock)
    await manager.start()
    manager.driver("exhaust-main").config["fail"] = True  # type: ignore[attr-defined]

    first = await gateway.apply(_request(output=70.0))
    assert first.error is not None

    # Das Gerät würde jetzt wieder funktionieren — der Rückzug muss trotzdem greifen,
    # ohne den Treiber überhaupt erneut zu fragen.
    manager.driver("exhaust-main").config["fail"] = False  # type: ignore[attr-defined]
    second = await gateway.apply(_request(output=70.0))
    assert second.error is not None
    assert not second.executed

    clock.advance(seconds=45.1)
    third = await gateway.apply(_request(output=70.0))
    assert third.executed


async def test_the_device_limits_still_apply(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Der Treiber begrenzt zusätzlich auf seine technischen Grenzen (§9)."""
    await _setup(committed_session, clock, driver_config={"max_output": 60.0})
    await manager.start()
    result = await gateway.apply(_request(output=90.0))
    assert result.applied == 60.0


# ── Grenzen im Zusammenspiel ────────────────────────────────────────────────────


async def test_stale_measurements_block_automation(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(
        committed_session,
        clock,
        safety_limits={"sensor_stale_timeout_s": 60},
        with_measurement=False,
    )
    await manager.start()

    result = await gateway.apply(_request(actor=Actor.AUTOMATION))
    assert result.decision.constraint == "sensor_stale_timeout_s"

    allowed = await gateway.apply(_request(actor=Actor.USER))
    assert allowed.executed


async def test_switch_interval_blocks_a_quick_toggle(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock, safety_limits={"min_switch_interval_s": 600})
    await manager.start()

    # Erst ausschalten (letzte Änderung liegt eine Stunde zurück) …
    first = await gateway.apply(_request(output=0.0))
    assert first.executed

    # … dann sofort wieder ein: das muss die Sperre verhindern.
    second = await gateway.apply(_request(output=70.0))
    assert second.decision.constraint == "min_switch_interval_s"
    assert not second.executed


async def test_repeated_switch_interval_blocks_become_one_counted_entry(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """WP-445: die Automatik versucht es alle 10 s erneut — das ist **ein** Protokolleintrag mit
    Zähler, nicht einer je Versuch (der Text darf keine ablaufende Sekundenzahl tragen)."""
    await _setup(committed_session, clock, safety_limits={"min_switch_interval_s": 600})
    await manager.start()
    await gateway.apply(_request(output=0.0))

    for _ in range(4):
        clock.advance(10)
        await gateway.apply(_request(output=70.0))

    blocked = [entry for entry in await _entries(session) if entry.outcome is ActionOutcome.BLOCKED]
    assert len(blocked) == 1
    assert blocked[0].repeat_count == 4


async def test_emergency_hold_raises_the_output(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Bei überschrittener Temperaturgrenze darf niemand die Abluft herunterstellen."""
    grow = await _setup(
        committed_session,
        clock,
        safety_limits={
            "max_temperature": 24.0,
            "emergency": {"hold_at_least": {"exhaust-main": 80.0}},
        },
    )
    del grow
    await manager.start()

    result = await gateway.apply(_request(output=20.0))
    assert result.applied == 80.0
    assert result.decision.constraint == "emergency"


# ── Fail-Safe (Spec §36) ────────────────────────────────────────────────────────


async def test_fail_safe_sets_the_configured_state(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    grow = await _setup(
        committed_session,
        clock,
        safety_limits={"emergency": {"hold_at_least": {"exhaust-main": 50.0}}},
    )
    await manager.start()

    results = await gateway.enter_fail_safe(grow.id, "Broker nicht erreichbar")

    assert len(results) == 1
    assert results[0].applied == 50.0
    assert manager.snapshot("exhaust-main").state.output == 50.0


async def test_fail_safe_works_at_autonomy_level_zero(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Das Fail-Safe darf sich nicht abschalten lassen."""
    grow = await _setup(
        committed_session,
        clock,
        autonomy_level=0,
        safety_limits={"emergency": {"hold_at_least": {"exhaust-main": 50.0}}},
    )
    await manager.start()
    results = await gateway.enter_fail_safe(grow.id, "Test")
    assert results[0].executed


async def test_fail_safe_without_configuration_does_nothing(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Der Hub soll nicht raten, welcher Zustand sicher ist."""
    grow = await _setup(committed_session, clock)
    await manager.start()
    assert await gateway.enter_fail_safe(grow.id, "Test") == []


async def test_fail_safe_for_an_unknown_grow_raises(gateway: ActuationGateway) -> None:
    with pytest.raises(NotFoundError):
        await gateway.enter_fail_safe("gibt-es-nicht", "Test")


async def test_fail_safe_is_recorded_as_a_system_action(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    grow = await _setup(
        committed_session,
        clock,
        safety_limits={"emergency": {"hold_at_least": {"exhaust-main": 50.0}}},
    )
    await manager.start()
    await gateway.enter_fail_safe(grow.id, "Datenbank nicht erreichbar")

    entries = (
        await session.scalars(select(AuditEntry).where(AuditEntry.actor_type == ActorType.SYSTEM))
    ).all()
    assert entries
    assert "Fail-Safe" in entries[0].reason
    assert "Datenbank" in entries[0].reason


# ── Mehrere Wünsche ─────────────────────────────────────────────────────────────


async def test_apply_all_survives_an_unknown_device(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await manager.start()

    results = await gateway.apply_all(
        [
            ActuationRequest(device_id="gibt-es-nicht", output=50.0, actor=Actor.USER, reason="x"),
            _request(output=70.0),
        ]
    )
    assert len(results) == 1
    assert results[0].executed


async def test_the_result_describes_itself(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await manager.start()

    allowed = await gateway.apply(_request(output=70.0))
    assert "exhaust-main → 70 %" in allowed.describe()

    clamped = await gateway.apply(_request(output=100.0))
    assert "begrenzt auf 85" in clamped.describe()


async def test_watering_is_summed_over_the_day(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Die Tagesmenge kommt aus der Geräte-Zeitreihe, nicht aus einem Zähler im
    Speicher — sonst wäre sie nach einem Neustart des Hubs vergessen."""
    await _setup(
        committed_session,
        clock,
        device_type="irrigation",
        driver_config={"water_ml_h": 3000.0},
        initial_output=0.0,
        safety_limits={"max_daily_watering_ml": 100.0},
    )
    await manager.start()

    # Pumpe an, eine Stunde laufen lassen: 3000 ml — weit über der Tagesgrenze.
    first = await gateway.apply(_request(output=100.0))
    assert first.executed
    clock.advance(3600)

    second = await gateway.apply(_request(output=100.0))
    assert second.decision.constraint == "max_daily_watering_ml"


async def test_correlation_id_is_kept(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Damit sich eine Aktion bis zum auslösenden Request zurückverfolgen lässt (§2)."""
    from core.logging import set_correlation_id

    await _setup(committed_session, clock)
    await manager.start()
    set_correlation_id("abc123")
    try:
        result = await gateway.apply(_request(output=70.0))
    finally:
        set_correlation_id(None)

    entry = await session.get(AuditEntry, result.audit_id)
    assert entry is not None
    assert entry.correlation_id == "abc123"


async def test_occurred_at_uses_the_platform_clock(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Im Simulationsmodus läuft die Uhr im Zeitraffer — das Protokoll muss ihr folgen."""
    await _setup(committed_session, clock)
    await manager.start()
    result = await gateway.apply(_request(output=70.0))

    entry = await session.get(AuditEntry, result.audit_id)
    assert entry is not None
    assert entry.occurred_at == clock.now()
    assert entry.occurred_at != datetime.now(UTC)


# ── Ereignisse auf dem Bus (WP-016a, Spec §44) ──────────────────────────────────


async def test_an_applied_action_is_published(
    gateway: ActuationGateway,
    events: EventBus,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await committed_session.commit()

    seen: list[ActionExecuted] = []
    events.subscribe(ActionExecuted, lambda event: seen.append(event))

    await gateway.apply(
        ActuationRequest(device_id="exhaust-main", output=70.0, actor=Actor.USER, reason="Test")
    )

    assert len(seen) == 1
    assert seen[0].outcome == "applied"
    assert seen[0].applied == pytest.approx(70.0)
    assert seen[0].audit_id
    assert seen[0].device_id == "exhaust-main"


async def test_a_blocked_action_is_published_too(
    gateway: ActuationGateway,
    events: EventBus,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Genau der Punkt: „warum passiert nichts" ist die häufigste Frage an eine
    Automation (Spec §2), und die Blockade ist die Antwort. Sie nicht zu melden wäre
    derselbe Fehler wie sie nicht zu protokollieren.
    """
    await _setup(committed_session, clock, autonomy_level=0)
    await committed_session.commit()

    seen: list[ActionExecuted] = []
    events.subscribe(ActionExecuted, lambda event: seen.append(event))

    result = await gateway.apply(
        ActuationRequest(
            device_id="exhaust-main", output=70.0, actor=Actor.AUTOMATION, reason="Test"
        )
    )

    assert not result.decision.allowed
    assert len(seen) == 1
    assert seen[0].outcome == "blocked"
    assert seen[0].applied is None


async def test_a_clamped_action_reports_the_clamped_value(
    gateway: ActuationGateway,
    events: EventBus,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Die Benachrichtigung muss den Wert nennen, der wirklich anliegt — nicht den
    gewünschten. Sonst zeigt die Oberfläche etwas anderes als das Gerät."""
    await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await committed_session.commit()

    seen: list[ActionExecuted] = []
    events.subscribe(ActionExecuted, lambda event: seen.append(event))

    await gateway.apply(
        ActuationRequest(device_id="exhaust-main", output=100.0, actor=Actor.USER, reason="Test")
    )

    assert len(seen) == 1
    assert seen[0].outcome == "clamped"
    assert seen[0].requested == pytest.approx(100.0)
    assert seen[0].applied == pytest.approx(85.0)


# ── Wiederholte identische Einträge (WP-042, Spec §56) ──────────────────────────
#
# Gefunden über den WebSocket in WP-016a: 108 identische `CLAMPED`-Einträge in
# 20 Minuten, weil eine Regel 100 % wollte und die Grenze 85 % erlaubte. 7.800 gleiche
# Zeilen am Tag begraben die Einträge, die etwas sagen.


async def _entries(session: AsyncSession) -> list[AuditEntry]:
    return list(
        (
            await session.scalars(
                select(AuditEntry).order_by(AuditEntry.occurred_at, AuditEntry.id)
            )
        ).all()
    )


async def test_an_identical_repeat_becomes_a_count(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Der Fall aus der Messung: die Regel will mehr, als die Grenze erlaubt."""
    await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await committed_session.commit()

    for _ in range(5):
        clock.advance(5)
        await gateway.apply(
            ActuationRequest(
                device_id="exhaust-main",
                output=100.0,
                actor=Actor.AUTOMATION,
                reason="Regel will 100 %",
                automation_name="regel",
            )
        )

    entries = await _entries(session)
    assert len(entries) == 1, "fünf gleiche Vorgänge sind ein Eintrag"
    assert entries[0].repeat_count == 5
    assert entries[0].outcome is ActionOutcome.CLAMPED


async def test_the_first_entry_keeps_its_time_and_reason(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """`occurred_at` ist der Moment, in dem sich wirklich etwas geändert hat — die
    Wiederholungen haben nichts bewegt. Die Wirkungsmessung (§51) rechnet ab dort."""
    await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await committed_session.commit()

    first_at = clock.now()
    await gateway.apply(
        ActuationRequest(
            device_id="exhaust-main",
            output=100.0,
            actor=Actor.AUTOMATION,
            reason="erste Begründung",
            automation_name="regel",
        )
    )
    clock.advance(600)
    await gateway.apply(
        ActuationRequest(
            device_id="exhaust-main",
            output=100.0,
            actor=Actor.AUTOMATION,
            reason="zehn Minuten später, anderer Wortlaut",
            automation_name="regel",
        )
    )

    entry = (await _entries(session))[0]
    assert entry.occurred_at == first_at
    assert entry.reason == "erste Begründung"
    assert entry.last_repeated_at == clock.now(), "bis wann es so weiterging"
    assert entry.repeat_count == 2


async def test_a_changed_reason_alone_does_not_split_the_entry(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Die Begründung enthält bei Regler und Lichtplan die Uhrzeit oder den Messwert.
    Sie mitzuprüfen würde die Entprellung genau dort ausschalten, wo sie gebraucht
    wird."""
    await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await committed_session.commit()

    for text in ("um 06:54 sind das 100 %", "um 06:55 sind das 100 %"):
        clock.advance(60)
        await gateway.apply(
            ActuationRequest(
                device_id="exhaust-main",
                output=100.0,
                actor=Actor.AUTOMATION,
                reason=text,
                automation_name="lichtplan",
            )
        )

    assert len(await _entries(session)) == 1


async def test_a_different_output_is_a_new_entry(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await committed_session.commit()

    for output in (60.0, 70.0):
        clock.advance(60)
        await gateway.apply(
            ActuationRequest(
                device_id="exhaust-main", output=output, actor=Actor.USER, reason="Test"
            )
        )

    entries = await _entries(session)
    assert len(entries) == 2
    assert [entry.repeat_count for entry in entries] == [1, 1]


async def test_a_different_actor_is_a_new_entry(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Wer gehandelt hat, ist das Erste, was Spec §56 verlangt — das darf nie
    verschmelzen."""
    await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await committed_session.commit()

    for actor in (Actor.AUTOMATION, Actor.USER):
        clock.advance(60)
        await gateway.apply(
            ActuationRequest(device_id="exhaust-main", output=100.0, actor=actor, reason="Test")
        )

    assert len(await _entries(session)) == 2


async def test_a_different_constraint_is_a_new_entry(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Greift eine andere Grenze, ist es ein anderer Vorgang — auch wenn derselbe Wert
    herauskommt."""
    grow = await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await committed_session.commit()

    clock.advance(60)
    await gateway.apply(
        ActuationRequest(device_id="exhaust-main", output=100.0, actor=Actor.USER, reason="Test")
    )

    stored = await committed_session.get(Grow, grow.id)
    assert stored is not None
    stored.safety_limits = {"device_ranges": {"exhaust-main": {"maximum": 85.0}}}
    await committed_session.commit()

    clock.advance(60)
    await gateway.apply(
        ActuationRequest(device_id="exhaust-main", output=100.0, actor=Actor.USER, reason="Test")
    )

    entries = await _entries(session)
    assert len(entries) == 2
    assert entries[0].blocked_reason != entries[1].blocked_reason


async def test_a_repeated_failure_stays_a_separate_entry(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Bei einem Fehler ist die Wiederholung die Information: ein Treiber, der zehnmal
    nicht antwortet, ist etwas anderes als einer, der einmal nicht antwortet."""
    await _setup(committed_session, clock, driver_config={"fail": True})
    await committed_session.commit()

    for _ in range(3):
        clock.advance(60)
        await gateway.apply(
            ActuationRequest(device_id="exhaust-main", output=70.0, actor=Actor.USER, reason="Test")
        )

    entries = await _entries(session)
    assert len(entries) == 3
    assert all(entry.outcome is ActionOutcome.FAILED for entry in entries)


async def test_another_device_does_not_merge(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Die Suche nach dem letzten Eintrag darf nicht über Geräte hinweg greifen."""
    grow = await _setup(committed_session, clock)
    second = Device(
        id="exhaust-second",
        grow_id=grow.id,
        name="Zweite Abluft",
        type="exhaust",
        driver_type="simulation",
        driver_config={"rated_power_w": 85.0, "initial_output": 40.0},
        control_mode=ControlMode.PERCENT,
    )
    committed_session.add(second)
    await committed_session.flush()
    committed_session.add(
        DeviceStateRow(device_id=second.id, power=True, output=40.0, changed_at=clock.now())
    )
    await committed_session.commit()

    for device_id in ("exhaust-main", "exhaust-second"):
        clock.advance(60)
        await gateway.apply(
            ActuationRequest(device_id=device_id, output=70.0, actor=Actor.USER, reason="Test")
        )

    assert len(await _entries(session)) == 2


async def test_the_effect_measurement_uses_the_first_moment(
    gateway: ActuationGateway,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Regression für §51: die Wirkung wird ab `occurred_at` gemessen. Bliebe dort die
    **letzte** Wiederholung stehen, würde die Wirkung eines Schaltvorgangs in einem
    Zeitfenster gesucht, in dem er längst lief."""
    await _setup(committed_session, clock, safety_limits={"max_device_output": 85.0})
    await committed_session.commit()

    start = clock.now()
    for _ in range(4):
        await gateway.apply(
            ActuationRequest(
                device_id="exhaust-main",
                output=100.0,
                actor=Actor.AUTOMATION,
                reason="Test",
                automation_name="regel",
            )
        )
        clock.advance(300)

    entry = (await _entries(session))[0]
    assert entry.occurred_at == start
    assert entry.effect_window_s is not None


async def test_apply_all_switches_the_devices_side_by_side(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """**Der haeufigste Ausloeser eines Fail-Safe ist der langsamste Fall** (Review P1-8).

    Vorher lief `apply_all` Geraet fuer Geraet und wartete jedes Mal auf den Treiber;
    `drivers/mqtt.py` gibt der Bestaetigung standardmaessig fuenf Sekunden. Acht Geraete an
    einem nicht erreichbaren Broker waren vierzig Sekunden bis zum letzten sicheren
    Zustand — bei einer Sicherheitsfunktion (§36) die falsche Kostenverteilung.

    Gemessen wird nicht die Dauer, sondern die Verschraenkung: bei sequenziellem Ablauf ist
    jedes Geraet fertig, bevor das naechste anfaengt, und der hoechste gleichzeitige Stand
    bleibt eins.
    """
    import asyncio

    await _setup(committed_session, clock)
    await manager.start()

    gleichzeitig = 0
    hoechststand = 0
    original = gateway.apply

    async def zaehlend(request: ActuationRequest) -> ActuationResult:
        nonlocal gleichzeitig, hoechststand
        gleichzeitig += 1
        hoechststand = max(hoechststand, gleichzeitig)
        try:
            await asyncio.sleep(0)
            return await original(request)
        finally:
            gleichzeitig -= 1

    gateway.apply = zaehlend  # type: ignore[method-assign]
    try:
        results = await gateway.apply_all([_request(output=55.0), _request(output=60.0)])
    finally:
        del gateway.apply

    assert hoechststand > 1, "die Geraete muessen nebeneinander laufen, nicht nacheinander"
    assert len(results) == 2, "die Reihenfolge der Ergebnisse bleibt die der Wuensche"
    assert [result.requested for result in results] == [55.0, 60.0]


# ── Der Wächter: was zu lange läuft, geht aus (WP-079a, Spec §35) ────────────────


async def test_a_pump_that_runs_too_long_is_switched_off(
    gateway: ActuationGateway,
    manager: DeviceManager,
    clean_database: Database,
    clock: FrozenClock,
) -> None:
    """Pumpe läuft, Grenze reisst, Pumpe geht aus — **ohne dass jemand etwas will**.

    Der Fall, den es vor WP-079a nicht gab: die Höchstlaufzeit wurde nur geprüft, wenn ein
    neuer Schaltwunsch kam. Wer einschaltet und danach nichts mehr fragt, hatte eine Pumpe,
    die unbegrenzt weiterlief.
    """
    async with clean_database.session_factory() as session:
        await _setup(
            session,
            clock,
            safety_limits={"max_pump_runtime_s": 120},
            device_type="irrigation",
            initial_output=100.0,
        )
    await manager.start()

    ergebnisse = await gateway.switch_off_overruns()

    assert len(ergebnisse) == 1
    ergebnis = ergebnisse[0]
    assert ergebnis.applied == 0.0
    # **Das Urteil traegt hier keine Grenze, und das ist richtig so:** der Waechter schickt
    # `output=0.0`, und Abschalten ist immer erlaubt. Welche Grenze gegriffen hat, steht in
    # der Begruendung — sonst haette die Laufzeitgrenze das Abschalten verhindert, das sie
    # selbst verlangt.
    assert ergebnis.decision.verdict is Verdict.ALLOW
    # Und das Gerät ist wirklich aus, nicht nur das Urteil.
    assert manager.snapshot("exhaust-main").state.output == 0.0


async def test_the_shutdown_is_recorded_with_its_reason(
    gateway: ActuationGateway,
    manager: DeviceManager,
    clean_database: Database,
    clock: FrozenClock,
) -> None:
    # Wer spaeter fragt, warum die Pumpe aus ist, muss die Antwort finden (§56).
    async with clean_database.session_factory() as session:
        await _setup(
            session,
            clock,
            safety_limits={"max_pump_runtime_s": 120},
            device_type="irrigation",
            initial_output=100.0,
        )
    await manager.start()

    await gateway.switch_off_overruns()

    async with clean_database.session_factory() as session:
        eintraege = (await session.scalars(select(AuditEntry))).all()
    passend = [e for e in eintraege if "Höchstlaufzeit" in (e.reason or "")]
    assert len(passend) == 1
    assert passend[0].actor_type is ActorType.SYSTEM
    assert "erlaubt sind 120 s" in (passend[0].reason or "")


async def test_a_device_within_its_limit_is_left_alone(
    gateway: ActuationGateway,
    manager: DeviceManager,
    clean_database: Database,
    clock: FrozenClock,
) -> None:
    async with clean_database.session_factory() as session:
        await _setup(
            session,
            clock,
            safety_limits={"max_pump_runtime_s": 7200},
            device_type="irrigation",
            initial_output=100.0,
        )
    await manager.start()

    assert await gateway.switch_off_overruns() == []
    assert manager.snapshot("exhaust-main").state.output == 100.0


async def test_a_fan_is_not_a_pump(
    gateway: ActuationGateway,
    manager: DeviceManager,
    clean_database: Database,
    clock: FrozenClock,
) -> None:
    # `max_pump_runtime_s` gilt nur fuer Bewaesserung. Ein Abluftventilator laeuft stundenlang
    # und soll das auch duerfen.
    async with clean_database.session_factory() as session:
        await _setup(
            session,
            clock,
            safety_limits={"max_pump_runtime_s": 120},
            device_type="exhaust",
            initial_output=100.0,
        )
    await manager.start()

    assert await gateway.switch_off_overruns() == []


async def test_a_device_without_a_grow_is_not_exempt(
    gateway: ActuationGateway,
    manager: DeviceManager,
    clean_database: Database,
    clock: FrozenClock,
) -> None:
    """Sicherheit haengt nicht daran, ob ein Grow dranhaengt.

    Die Grenzen je Grow greifen dann nicht — `Device.max_runtime_s` schon, und das ist
    genau der Fall, fuer den es dieses Feld gibt.
    """
    async with clean_database.session_factory() as session:
        await _setup(
            session,
            clock,
            device_type="irrigation",
            initial_output=100.0,
            max_runtime_s=60,
        )
        device = await session.get(Device, "exhaust-main")
        assert device is not None
        device.grow_id = None
        await session.commit()
    await manager.start()

    ergebnisse = await gateway.switch_off_overruns()

    assert len(ergebnisse) == 1
    assert manager.snapshot("exhaust-main").state.output == 0.0
    async with clean_database.session_factory() as session:
        eintraege = (await session.scalars(select(AuditEntry))).all()
    assert any("max_runtime_s" in (e.reason or "") for e in eintraege)


# ── Befristete Aktionen und Reservierung (WP-374a/c) ────────────────────────────


async def _hold(session: AsyncSession) -> OutputHold | None:
    hold: OutputHold | None = await session.scalar(
        select(OutputHold).where(OutputHold.device_id == "exhaust-main")
    )
    return hold


async def test_a_timed_user_action_is_restored_after_it_expires(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock, initial_output=40.0)
    await manager.start()

    result = await gateway.apply(_request(output=80.0, actor=Actor.USER, duration_s=600))
    assert result.applied == 80.0
    hold = await _hold(committed_session)
    assert hold is not None and hold.restore_output == 40.0

    clock.advance(300)
    assert await gateway.release_expired_holds() == []
    assert manager.snapshot("exhaust-main").state.output == 80.0

    clock.advance(400)
    released = await gateway.release_expired_holds()
    assert [r.applied for r in released] == [40.0]
    assert manager.snapshot("exhaust-main").state.output == 40.0
    committed_session.expire_all()
    assert await _hold(committed_session) is None


async def test_rules_cannot_override_a_running_hold_but_can_after_it(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await manager.start()
    await gateway.apply(_request(output=80.0, actor=Actor.USER, duration_s=600))

    blocked = await gateway.apply(_request(output=20.0, reads_measurements=False))
    assert blocked.applied is None
    assert blocked.decision.constraint == "output_hold"
    assert manager.snapshot("exhaust-main").state.output == 80.0

    clock.advance(700)
    await gateway.release_expired_holds()
    allowed = await gateway.apply(_request(output=20.0, reads_measurements=False))
    assert allowed.applied == 20.0


async def test_a_hold_from_one_quantity_does_not_block_another(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """WP-472, Live-Vorfall: eine Feuchte-Empfehlung reservierte die Abluft für eine
    Stunde; der Temperatur-PID desselben Geräts wurde dabei eine Stunde lang mitgesperrt,
    obwohl er mit der Feuchte-Entscheidung nichts zu tun hatte."""
    await _setup(committed_session, clock, autonomy_level=5)  # Level 5: Actor.AI erlaubt
    await manager.start()
    await gateway.apply(_request(output=80.0, actor=Actor.AI, duration_s=3600, quantity="humidity"))

    other_quantity = await gateway.apply(
        _request(output=20.0, reads_measurements=False, quantity="temperature")
    )
    assert other_quantity.applied == 20.0, other_quantity.decision.describe()

    same_quantity = await gateway.apply(
        _request(output=30.0, reads_measurements=False, quantity="humidity")
    )
    assert same_quantity.applied is None
    assert same_quantity.decision.constraint == "output_hold"


async def test_a_hold_without_a_known_quantity_still_blocks_everything(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Unbekannte Herkunft (z. B. eine manuelle Aktion ohne Messgrösse) bleibt die
    vorsichtigere alte Regel: sperrt alles, nicht nur dieselbe Messgrösse."""
    await _setup(committed_session, clock)
    await manager.start()
    await gateway.apply(_request(output=80.0, actor=Actor.USER, duration_s=3600))

    blocked = await gateway.apply(
        _request(output=20.0, reads_measurements=False, quantity="temperature")
    )
    assert blocked.applied is None
    assert blocked.decision.constraint == "output_hold"


async def test_a_second_timed_action_keeps_the_original_restore_value(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock, initial_output=40.0)
    await manager.start()
    await gateway.apply(_request(output=80.0, actor=Actor.USER, duration_s=600))
    await gateway.apply(_request(output=90.0, actor=Actor.USER, duration_s=900))

    committed_session.expire_all()
    hold = await _hold(committed_session)
    assert hold is not None and hold.restore_output == 40.0


async def test_an_untimed_manual_action_ends_the_hold_without_restoring(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock, initial_output=40.0)
    await manager.start()
    await gateway.apply(_request(output=80.0, actor=Actor.USER, duration_s=600))
    await gateway.apply(_request(output=55.0, actor=Actor.USER))

    committed_session.expire_all()
    assert await _hold(committed_session) is None
    clock.advance(700)
    assert await gateway.release_expired_holds() == []
    assert manager.snapshot("exhaust-main").state.output == 55.0


async def test_a_rule_action_with_duration_creates_no_hold(
    gateway: ActuationGateway,
    manager: DeviceManager,
    committed_session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _setup(committed_session, clock)
    await manager.start()
    await gateway.apply(_request(output=70.0, duration_s=600))
    assert await _hold(committed_session) is None
