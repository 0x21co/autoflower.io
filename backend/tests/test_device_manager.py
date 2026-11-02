"""Device Manager (Spec §10, §36)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import FrozenClock
from core.database import Database
from core.errors import DriverError, NotFoundError
from core.events import Event, EventBus
from devices.driver import DeviceDriver
from devices.events import DeviceHealthChanged, DeviceStateChanged
from devices.manager import OUTPUT_SAMPLE_INTERVAL_S, DeviceManager
from devices.models import ControlMode, Device, DeviceOutput
from devices.models import DeviceState as DeviceStateRow
from devices.registry import DriverRegistry
from devices.schemas import DeviceState, HealthStatus
from grow.models import Grow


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


async def _device(
    session: AsyncSession,
    device_id: str = "exhaust-main",
    driver_type: str = "simulation",
    config: dict[str, object] | None = None,
    **overrides: object,
) -> Device:
    grow = await session.scalar(select(Grow).where(Grow.number == 400))
    if grow is None:
        grow = Grow(number=400, name="Manager", started_at=date(2026, 8, 1))
        session.add(grow)
        await session.flush()
    device = Device(
        id=device_id,
        grow_id=grow.id,
        name=device_id,
        type="exhaust",
        driver_type=driver_type,
        driver_config=config if config is not None else {"rated_power_w": 85.0},
        control_mode=ControlMode.PERCENT,
        rated_power_w=85.0,
        **overrides,
    )
    session.add(device)
    await session.flush()
    session.add(DeviceStateRow(device_id=device.id))
    await session.commit()
    return device


# ── Laden ───────────────────────────────────────────────────────────────────────


async def test_start_builds_drivers_and_snapshots(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session)
    await manager.start()

    snapshot = manager.snapshot("exhaust-main")
    assert snapshot.name == "exhaust-main"
    assert snapshot.driver_type == "simulation"
    assert snapshot.usable is True
    assert manager.has_driver("exhaust-main")


async def test_disabled_device_gets_no_driver(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session, enabled=False)
    await manager.start()

    snapshot = manager.snapshot("exhaust-main")
    assert snapshot.enabled is False
    assert manager.has_driver("exhaust-main") is False
    assert snapshot.usable is False


async def test_broken_configuration_does_not_stop_the_start(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    """Ein falsch konfiguriertes Gerät darf den Hub nicht am Start hindern (Spec §60).

    Es verschwindet auch nicht — es ist sichtbar und begründet unbenutzbar.
    """
    await _device(committed_session, device_id="mqtt-ohne-grow", driver_type="mqtt", config={})
    await manager.start()

    snapshot = manager.snapshot("mqtt-ohne-grow")
    assert snapshot.driver_error is not None
    assert snapshot.usable is False
    assert snapshot.health.status is HealthStatus.UNREACHABLE


async def test_unknown_driver_is_reported_on_the_device(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session, device_id="fremd", driver_type="gibt-es-nicht", config={})
    await manager.start()
    assert manager.snapshot("fremd").driver_error is not None


async def test_snapshot_of_an_unknown_device_raises(manager: DeviceManager) -> None:
    with pytest.raises(NotFoundError):
        manager.snapshot("gibt-es-nicht")


async def test_driver_access_without_a_driver_raises(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session, enabled=False)
    await manager.start()
    with pytest.raises(DriverError, match="Kein Treiber"):
        manager.driver("exhaust-main")


async def test_snapshots_are_sorted(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session, device_id="b-device")
    await _device(committed_session, device_id="a-device")
    await manager.start()
    assert [item.device_id for item in manager.snapshots()] == ["a-device", "b-device"]


# ── Grenzen ─────────────────────────────────────────────────────────────────────


async def test_effective_limits_take_the_narrower_pair(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    """Konfigurierte Grenzen (§10) und technische (§9) können auseinanderliegen."""
    await _device(
        committed_session,
        config={"min_output": 10.0, "max_output": 90.0},
        min_output=20.0,
        max_output=100.0,
    )
    await manager.start()

    low, high = manager.snapshot("exhaust-main").effective_limits()
    assert low == 20.0
    assert high == 90.0


# ── Zustand ─────────────────────────────────────────────────────────────────────


async def test_record_state_persists_and_publishes(
    manager: DeviceManager,
    committed_session: AsyncSession,
    events: EventBus,
    session: AsyncSession,
) -> None:
    await _device(committed_session)
    await manager.start()

    seen: list[Event] = []
    events.subscribe(DeviceStateChanged, seen.append)

    await manager.record_state(
        "exhaust-main", DeviceState(power=True, output=47.0, power_w=40.0), source="user"
    )

    assert len(seen) == 1
    assert manager.snapshot("exhaust-main").state.output == 47.0

    stored = await session.get(DeviceStateRow, "exhaust-main")
    assert stored is not None
    await session.refresh(stored)
    assert stored.output == 47.0
    assert stored.source == "user"
    assert stored.changed_at is not None


async def test_a_polled_state_does_not_start_the_switch_lock(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    """WP-460: Nach Neustart/Wiederverbindung liest die Abfrage "an" statt des
    Anfangswerts "aus". Das ist kein Schaltvorgang des Systems und darf die
    Schaltsperre nicht starten — sonst kann die Automatik das Geraet 600 s lang
    nicht ausschalten (Luftbefeuchter bei 84 % Luftfeuchte, 2026-09-20)."""
    await _device(committed_session)
    await manager.start()

    await manager.record_state("exhaust-main", DeviceState(power=True, output=100.0), source="poll")
    assert manager.snapshot("exhaust-main").changed_at is None

    await manager.record_state("exhaust-main", DeviceState(power=False, output=0.0), source="user")
    assert manager.snapshot("exhaust-main").changed_at is not None


async def test_unchanged_state_publishes_nothing(
    manager: DeviceManager, committed_session: AsyncSession, events: EventBus
) -> None:
    """Sonst wäre das Audit Log voll mit Nicht-Änderungen."""
    await _device(committed_session)
    await manager.start()

    seen: list[Event] = []
    events.subscribe(DeviceStateChanged, seen.append)

    await manager.record_state("exhaust-main", DeviceState(power=True, output=50.0))
    await manager.record_state("exhaust-main", DeviceState(power=True, output=50.0))

    assert len(seen) == 1


async def test_no_point_is_written_for_an_unchanged_state_within_the_interval(
    manager: DeviceManager, committed_session: AsyncSession, session: AsyncSession
) -> None:
    """Ein unveränderter Zustand braucht keinen zweiten Punkt — aber nach dem
    Abtastintervall doch, sonst hat ein Tagesdiagramm ein Loch (Spec §24)."""
    await _device(committed_session)
    await manager.start()
    await manager.record_state("exhaust-main", DeviceState(power=True, output=50.0))
    await manager.record_state("exhaust-main", DeviceState(power=True, output=50.0))

    count = await session.scalar(
        select(func.count())
        .select_from(DeviceOutput)
        .where(DeviceOutput.device_id == "exhaust-main")
    )
    assert count == 1


async def test_a_point_is_written_again_after_the_sample_interval(
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    await _device(committed_session)
    await manager.start()
    await manager.record_state("exhaust-main", DeviceState(power=True, output=50.0))
    clock.advance(OUTPUT_SAMPLE_INTERVAL_S + 1)
    await manager.record_state("exhaust-main", DeviceState(power=True, output=50.0))

    count = await session.scalar(
        select(func.count())
        .select_from(DeviceOutput)
        .where(DeviceOutput.device_id == "exhaust-main")
    )
    assert count == 2


async def test_energy_uses_the_power_that_flowed_during_the_interval(
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """Der Fehler, den dieser Test gefunden hat: die Energie einer Stunde bei 100 %
    darf nicht mit der neuen Leistung von 50 % gerechnet werden."""
    await _device(committed_session)
    await manager.start()

    await manager.record_state("exhaust-main", DeviceState(power=True, output=100.0))
    clock.advance(3600)
    await manager.record_state("exhaust-main", DeviceState(power=True, output=50.0))

    points = (
        await session.scalars(
            select(DeviceOutput)
            .where(DeviceOutput.device_id == "exhaust-main")
            .order_by(DeviceOutput.time)
        )
    ).all()
    # 85 W (100 % von 85 W Nennleistung) über eine Stunde.
    assert points[-1].energy_wh == pytest.approx(85.0, rel=0.01)
    assert points[-1].power_w == pytest.approx(42.5)


async def test_state_change_writes_a_time_series_point(
    manager: DeviceManager, committed_session: AsyncSession, session: AsyncSession
) -> None:
    """Charts legen Geräteausgänge über die Messwerte (Spec §24)."""
    await _device(committed_session)
    await manager.start()
    await manager.record_state("exhaust-main", DeviceState(power=True, output=47.0))

    points = (
        await session.scalars(select(DeviceOutput).where(DeviceOutput.device_id == "exhaust-main"))
    ).all()
    assert points
    assert points[-1].output == 47.0


async def test_power_is_estimated_when_the_device_cannot_measure(
    manager: DeviceManager, committed_session: AsyncSession, session: AsyncSession
) -> None:
    """Eine Schätzung ist besser als eine Lücke in der Energieabrechnung."""
    await _device(committed_session)
    await manager.start()
    await manager.record_state("exhaust-main", DeviceState(power=True, output=50.0))

    point = await session.scalar(
        select(DeviceOutput)
        .where(DeviceOutput.device_id == "exhaust-main")
        .order_by(DeviceOutput.time.desc())
    )
    assert point is not None
    assert point.power_w == pytest.approx(42.5)


async def test_refresh_state_reads_from_the_device(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session)
    await manager.start()
    driver: DeviceDriver = manager.driver("exhaust-main")
    await driver.set_state(DeviceState(power=True, output=63.0))

    state = await manager.refresh_state("exhaust-main")
    assert state.output == 63.0
    assert manager.snapshot("exhaust-main").state.output == 63.0


async def test_record_state_for_an_unknown_device_raises(manager: DeviceManager) -> None:
    with pytest.raises(NotFoundError):
        await manager.record_state("gibt-es-nicht", DeviceState())


# ── Health ──────────────────────────────────────────────────────────────────────


async def test_health_change_is_published(
    manager: DeviceManager, committed_session: AsyncSession, events: EventBus
) -> None:
    await _device(committed_session, config={"rated_power_w": 85.0})
    await manager.start()

    seen: list[DeviceHealthChanged] = []
    events.subscribe(DeviceHealthChanged, seen.append)

    # Den Treiber auf Ausfall stellen und erneut prüfen.
    driver = manager.driver("exhaust-main")
    driver.config["fail"] = True  # type: ignore[attr-defined]
    health = await manager.check_health("exhaust-main")

    assert health.status is HealthStatus.UNREACHABLE
    assert len(seen) == 1
    assert seen[0].became_unusable is True
    assert seen[0].previous is HealthStatus.OK


async def test_unchanged_health_publishes_nothing(
    manager: DeviceManager, committed_session: AsyncSession, events: EventBus
) -> None:
    await _device(committed_session)
    await manager.start()
    seen: list[Event] = []
    events.subscribe(DeviceHealthChanged, seen.append)
    await manager.check_health("exhaust-main")
    await manager.check_health("exhaust-main")
    assert seen == []


async def test_check_all_survives_a_failing_device(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    """Eine fehlgeschlagene Prüfung darf die anderen nicht stoppen."""
    await _device(committed_session, device_id="gut")
    await _device(committed_session, device_id="schlecht", config={"fail": True})
    await manager.start()

    results = await manager.check_all()
    assert set(results) == {"gut", "schlecht"}
    assert results["gut"].status is HealthStatus.OK
    assert results["schlecht"].status is HealthStatus.UNREACHABLE


async def test_check_all_synchronizes_a_state_changed_outside_the_manager(
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
) -> None:
    """Ein Taster am Gerät darf keinen veralteten Zustand im Regelwerk hinterlassen."""
    await _device(committed_session)
    await manager.start()

    driver = manager.driver("exhaust-main")
    await driver.set_state(DeviceState(power=True, output=63.0))
    assert manager.snapshot("exhaust-main").state.output == 0.0

    await manager.check_all()

    assert manager.snapshot("exhaust-main").state.output == 63.0
    stored = await session.get(DeviceStateRow, "exhaust-main")
    assert stored is not None
    await session.refresh(stored)
    assert stored.output == 63.0
    assert stored.source == "poll"


async def test_summary_counts_the_states(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session, device_id="gut")
    await _device(committed_session, device_id="aus", enabled=False)
    await _device(committed_session, device_id="kaputt", driver_type="mqtt", config={})
    await manager.start()

    summary = manager.summary()
    assert summary["total"] == 3
    assert summary["enabled"] == 2
    assert summary["failed"] == 1


# ── Neuaufbau ───────────────────────────────────────────────────────────────────


async def test_reload_picks_up_a_changed_configuration(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    """Ohne Neuaufbau arbeitete der Hub mit der alten Konfiguration weiter."""
    device = await _device(committed_session, config={"min_output": 0.0})
    await manager.start()
    assert manager.snapshot("exhaust-main").capabilities.min_output == 0.0

    device.driver_config = {"min_output": 30.0}
    await committed_session.commit()

    snapshot = await manager.reload("exhaust-main")
    assert snapshot.capabilities.min_output == 30.0


async def test_reload_of_a_deleted_device_raises(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session)
    await manager.start()
    device = await committed_session.get(Device, "exhaust-main")
    assert device is not None
    await committed_session.delete(device)
    await committed_session.commit()

    with pytest.raises(NotFoundError):
        await manager.reload("exhaust-main")


async def test_forget_removes_the_device(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    await _device(committed_session)
    await manager.start()
    await manager.forget("exhaust-main")
    assert manager.has_driver("exhaust-main") is False
    with pytest.raises(NotFoundError):
        manager.snapshot("exhaust-main")


async def test_start_creates_a_missing_state_row(
    manager: DeviceManager, committed_session: AsyncSession, session: AsyncSession
) -> None:
    """Ein Gerät ohne Zustandszeile darf nicht zum Absturz führen."""
    grow = Grow(number=401, name="Ohne Zustand", started_at=date(2026, 8, 1))
    committed_session.add(grow)
    await committed_session.flush()
    committed_session.add(
        Device(
            id="ohne-zustand",
            grow_id=grow.id,
            name="X",
            type="exhaust",
            driver_type="simulation",
            driver_config={},
        )
    )
    await committed_session.commit()

    await manager.start()
    assert manager.snapshot("ohne-zustand") is not None
    count = await session.scalar(
        select(func.count())
        .select_from(DeviceStateRow)
        .where(DeviceStateRow.device_id == "ohne-zustand")
    )
    assert count == 1


async def test_snapshots_can_be_filtered_by_grow(
    manager: DeviceManager, committed_session: AsyncSession
) -> None:
    """Ein Dashboard, das die Geräte eines anderen Grows zeigt, ist schlimmer als eines
    ohne Geräte — die Filterung gehört in den Manager, nicht in den Aufrufer."""
    first = await _device(committed_session, device_id="a-device")
    other = Grow(number=402, name="Zweiter", started_at=date(2026, 8, 1))
    committed_session.add(other)
    await committed_session.flush()
    committed_session.add(
        Device(
            id="b-device",
            grow_id=other.id,
            name="B",
            type="exhaust",
            driver_type="simulation",
            driver_config={},
        )
    )
    await committed_session.commit()
    await manager.start()

    assert len(manager.snapshots()) == 2
    assert [item.device_id for item in manager.snapshots(first.grow_id)] == ["a-device"]
    assert [item.device_id for item in manager.snapshots(other.id)] == ["b-device"]


async def test_the_first_interval_after_a_restart_is_not_lost(
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """WP-446: der Manager kennt nach dem Neustart keinen vorigen Punkt im Speicher — der
    letzte gespeicherte Punkt dient als Vergleich, sonst fehlt das Intervall in den kWh."""
    await _device(committed_session)
    await manager.start()
    await manager.record_state("exhaust-main", DeviceState(power=True, output=100.0))

    clock.advance(600)
    manager._last_output.clear()  # noqa: SLF001 — simuliert den Neustart
    await manager.record_state("exhaust-main", DeviceState(power=True, output=100.0))

    last = (
        await session.scalars(
            select(DeviceOutput)
            .where(DeviceOutput.device_id == "exhaust-main")
            .order_by(DeviceOutput.time.desc())
        )
    ).first()
    assert last is not None
    # 85 W Nennleistung über 10 Minuten.
    assert last.energy_wh == pytest.approx(85.0 * 600 / 3600, rel=0.01)


async def test_a_missing_power_report_while_running_carries_the_last_measurement(
    manager: DeviceManager,
    committed_session: AsyncSession,
    session: AsyncSession,
    clock: FrozenClock,
) -> None:
    """WP-446: ein Shelly meldet nach dem Einschalten eine Weile keine Leistung. Das Intervall
    zählt dann mit der zuletzt gemessenen Leistung — als Schätzung gekennzeichnet."""
    device = await _device(committed_session)
    device.rated_power_w = None
    await committed_session.commit()
    await manager.start()

    await manager.record_state("exhaust-main", DeviceState(power=True, output=100.0, power_w=20.0))
    clock.advance(300)
    await manager.record_state("exhaust-main", DeviceState(power=True, output=100.0, power_w=None))
    clock.advance(300)
    await manager.record_state("exhaust-main", DeviceState(power=True, output=100.0, power_w=22.0))

    points = (
        await session.scalars(
            select(DeviceOutput)
            .where(DeviceOutput.device_id == "exhaust-main")
            .order_by(DeviceOutput.time)
        )
    ).all()
    assert points[-1].energy_wh == pytest.approx(20.0 * 300 / 3600, rel=0.01)
    assert points[-1].energy_estimated is True
