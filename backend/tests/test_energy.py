"""Energie und Stromkosten (Spec §39, WP-029a).

**Der wichtigste Test ist `test_measured_and_estimated_are_kept_apart`.** Energie entsteht
aus einer Messung oder aus einer Schätzung nach Nennleistung, und eine Summe, die das
vermischt, sieht genauer aus als sie ist.

Der zweitwichtigste ist `test_a_device_without_any_power_data_is_named`: ein Gerät, dessen
Verbrauch gar nicht erfasst wird, fällt in einer Summe nicht auf — die Zahl sieht
vollständig aus.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from analytics.energy import day_bounds, devices_without_power_data, energy_between
from devices.models import Device, DeviceOutput
from grow.models import Grow

BERLIN = ZoneInfo("Europe/Berlin")
NOON = datetime(2026, 8, 5, 12, tzinfo=UTC)
IN_WINDOW = NOON + timedelta(minutes=5)
"""Ein Punkt **innerhalb** des Fensters.

Der Zeitpunkt eines Punktes ist das **Ende** des Intervalls, das seine `energy_wh`
beschreibt. Ein Punkt genau auf `since` beschreibt also die Zeit davor und gehört nicht
dazu. Die Tests legen ihre Punkte deshalb hinein und nicht auf die Kante — sonst prüfen
sie die Kante und nicht die Rechnung.
"""


async def make_grow(session: AsyncSession, *, price: float | None = None) -> Grow:
    grow = Grow(
        number=630,
        name="Energie",
        started_at=datetime(2026, 8, 1, tzinfo=UTC).date(),
        electricity_price_per_kwh=price,
    )
    session.add(grow)
    await session.flush()
    return grow


async def make_device(
    session: AsyncSession,
    grow_id: str,
    device_id: str,
    *,
    device_type: str = "light",
    rated: float | None = 200.0,
    measures: bool = False,
) -> Device:
    device = Device(
        id=device_id,
        grow_id=grow_id,
        name=device_id,
        type=device_type,
        driver_type="simulation",
        rated_power_w=rated,
        capabilities={"power_measurement": measures},
    )
    session.add(device)
    await session.flush()
    return device


async def add_point(
    session: AsyncSession,
    device_id: str,
    grow_id: str,
    when: datetime,
    *,
    wh: float,
    estimated: bool,
    on_seconds: float = 300.0,
    power_w: float = 200.0,
) -> None:
    session.add(
        DeviceOutput(
            time=when,
            device_id=device_id,
            grow_id=grow_id,
            power=on_seconds > 0,
            output=100.0,
            power_w=power_w,
            energy_wh=wh,
            energy_estimated=estimated,
            on_seconds=on_seconds,
        )
    )
    await session.flush()


# ── Die Rechnung ──────────────────────────────────────────────────────────────


async def test_energy_is_summed_per_device(session: AsyncSession) -> None:
    grow = await make_grow(session)
    await make_device(session, grow.id, "light-1")
    for step in range(1, 5):
        await add_point(
            session,
            "light-1",
            grow.id,
            NOON + timedelta(minutes=5 * step),
            wh=250.0,
            estimated=False,
        )

    report = await energy_between(
        session, grow_id=grow.id, since=NOON, until=NOON + timedelta(hours=1)
    )
    assert report.total_kwh == pytest.approx(1.0)
    assert report.devices[0].hours_on == pytest.approx(4 * 300 / 3600)


async def test_measured_and_estimated_are_kept_apart(session: AsyncSession) -> None:
    """**Die Entscheidung des Pakets.** 30 EUR gemessen und 30 EUR geschätzt sind nicht
    dieselbe Aussage; wer eine Anlage optimiert, muss wissen, welche er vor sich hat."""
    grow = await make_grow(session)
    await make_device(session, grow.id, "light-1", measures=True)
    await make_device(session, grow.id, "fan-1", device_type="exhaust", rated=80.0)

    await add_point(session, "light-1", grow.id, IN_WINDOW, wh=600.0, estimated=False)
    await add_point(session, "fan-1", grow.id, IN_WINDOW, wh=400.0, estimated=True)

    report = await energy_between(
        session, grow_id=grow.id, since=NOON, until=NOON + timedelta(hours=1)
    )
    assert report.total_kwh == pytest.approx(1.0)
    assert report.measured_kwh == pytest.approx(0.6)
    assert report.estimated_kwh == pytest.approx(0.4)


async def test_energy_is_grouped_by_device_type(session: AsyncSession) -> None:
    """Die Darstellung aus Spec §39: „Light 1.42 kWh   Exhaust 0.31 kWh"."""
    grow = await make_grow(session)
    await make_device(session, grow.id, "light-1")
    await make_device(session, grow.id, "light-2")
    await make_device(session, grow.id, "fan-1", device_type="exhaust")

    await add_point(session, "light-1", grow.id, IN_WINDOW, wh=1000.0, estimated=True)
    await add_point(session, "light-2", grow.id, IN_WINDOW, wh=420.0, estimated=True)
    await add_point(session, "fan-1", grow.id, IN_WINDOW, wh=310.0, estimated=True)

    report = await energy_between(
        session, grow_id=grow.id, since=NOON, until=NOON + timedelta(hours=1)
    )
    assert report.by_type == {"light": pytest.approx(1.42), "exhaust": pytest.approx(0.31)}
    assert list(report.by_type) == ["light", "exhaust"], "grösster Verbraucher zuerst"


async def test_a_device_with_no_consumption_is_still_listed(session: AsyncSession) -> None:
    """Ein Gerät, das nicht lief, gehört mit 0 kWh in die Liste.

    Es weglassen hiesse, dass „das Gerät ist nicht dabei" und „das Gerät lief nicht"
    dasselbe aussehen — und dann sucht jemand nach einem Fehler in der Erfassung.
    """
    grow = await make_grow(session)
    await make_device(session, grow.id, "heater-1", device_type="heater")

    report = await energy_between(
        session, grow_id=grow.id, since=NOON, until=NOON + timedelta(hours=1)
    )
    assert [device.device_id for device in report.devices] == ["heater-1"]
    assert report.total_kwh == 0.0


async def test_a_point_exactly_on_the_lower_bound_belongs_to_the_period_before(
    session: AsyncSession,
) -> None:
    """Der Zeitpunkt eines Punktes ist das **Ende** seines Intervalls.

    Bei fünf Minuten Abstand ist der Unterschied klein — aber bei zwei aneinander
    grenzenden Tagesauswertungen wäre derselbe Punkt sonst zweimal gezählt, und die
    Summe der Tage wäre größer als der Grow.
    """
    grow = await make_grow(session)
    await make_device(session, grow.id, "light-1")
    await add_point(session, "light-1", grow.id, NOON, wh=500.0, estimated=True)

    before = await energy_between(
        session, grow_id=grow.id, since=NOON - timedelta(hours=1), until=NOON
    )
    after = await energy_between(
        session, grow_id=grow.id, since=NOON, until=NOON + timedelta(hours=1)
    )
    assert before.total_kwh == pytest.approx(0.5)
    assert after.total_kwh == 0.0


async def test_points_outside_the_window_do_not_count(session: AsyncSession) -> None:
    grow = await make_grow(session)
    await make_device(session, grow.id, "light-1")
    await add_point(
        session, "light-1", grow.id, NOON - timedelta(days=1), wh=5000.0, estimated=True
    )
    await add_point(session, "light-1", grow.id, IN_WINDOW, wh=100.0, estimated=True)

    report = await energy_between(
        session, grow_id=grow.id, since=NOON, until=NOON + timedelta(hours=1)
    )
    assert report.total_kwh == pytest.approx(0.1)


async def test_another_grows_devices_do_not_count(session: AsyncSession) -> None:
    grow = await make_grow(session)
    other = Grow(number=631, name="Anderer", started_at=grow.started_at)
    session.add(other)
    await session.flush()
    await make_device(session, grow.id, "light-1")
    await make_device(session, other.id, "light-2")
    await add_point(session, "light-2", other.id, IN_WINDOW, wh=900.0, estimated=True)

    report = await energy_between(
        session, grow_id=grow.id, since=NOON, until=NOON + timedelta(hours=1)
    )
    assert report.total_kwh == 0.0


# ── Kosten ────────────────────────────────────────────────────────────────────


async def test_without_a_price_there_are_no_costs(session: AsyncSession) -> None:
    """**Kein Standardpreis.** Ein geratener Preis erzeugt eine Zahl, die aussieht wie
    eine Rechnung und keine ist — und niemand prüft sie nach (Spec §6)."""
    grow = await make_grow(session, price=None)
    await make_device(session, grow.id, "light-1")
    await add_point(session, "light-1", grow.id, IN_WINDOW, wh=1000.0, estimated=True)

    report = await energy_between(
        session, grow_id=grow.id, since=NOON, until=NOON + timedelta(hours=1)
    )
    assert report.cost(None) is None
    assert report.cost(0.33) == pytest.approx(0.33)


# ── Geräte ohne Erfassung ────────────────────────────────────────────────────


async def test_a_device_without_any_power_data_is_named(session: AsyncSession) -> None:
    """**Der gefährlichste der drei Fälle.** Ein Relais ohne Messung und ohne
    Nennleistung liefert keine Energie — weder gemessen noch geschätzt. Sein Verbrauch
    fehlt in der Summe vollständig, und die Zahl sieht trotzdem vollständig aus.
    """
    grow = await make_grow(session)
    await make_device(session, grow.id, "light-1", rated=200.0)
    await make_device(session, grow.id, "pump-1", device_type="irrigation", rated=None)

    blind = await devices_without_power_data(session, grow.id)
    assert blind == ["pump-1"]


async def test_a_measuring_device_without_rated_power_is_fine(session: AsyncSession) -> None:
    grow = await make_grow(session)
    await make_device(session, grow.id, "plug-1", rated=None, measures=True)
    assert await devices_without_power_data(session, grow.id) == []


async def test_a_disabled_device_is_not_reported_as_blind(session: AsyncSession) -> None:
    """Ein stillgelegtes Gerät verbraucht nichts; es als Lücke zu melden wäre Rauschen."""
    grow = await make_grow(session)
    device = await make_device(session, grow.id, "pump-1", rated=None)
    device.enabled = False
    await session.flush()
    assert await devices_without_power_data(session, grow.id) == []


# ── Tagesgrenzen ──────────────────────────────────────────────────────────────


def test_the_day_starts_at_local_midnight() -> None:
    """„Energie heute" meint den Kalendertag der Anlage.

    In UTC gerechnet begänne der Tag in Mitteleuropa um 02:00 Ortszeit, und zwei Stunden
    Lampenlauf fielen dem Vortag zu — dieselbe Falle wie beim Lichtplan (WP-010).
    """
    since, until = day_bounds(datetime(2026, 8, 5, tzinfo=UTC).date(), BERLIN)
    assert since.astimezone(UTC).hour == 22, "Mitternacht in Berlin ist 22:00 UTC am Vortag"
    assert (until - since) == timedelta(days=1)


# ── Endpunkte ─────────────────────────────────────────────────────────────────


@pytest.fixture
async def grow_with_energy(client: AsyncClient, committed_session: AsyncSession) -> dict[str, Any]:
    grow = await make_grow(committed_session, price=0.33)
    await make_device(committed_session, grow.id, "light-1", measures=True)
    await make_device(committed_session, grow.id, "fan-1", device_type="exhaust", rated=80.0)
    await make_device(committed_session, grow.id, "pump-1", device_type="irrigation", rated=None)
    await committed_session.commit()
    return {"id": grow.id}


async def test_a_deleted_device_keeps_counting(session: AsyncSession) -> None:
    """WP-446, Befund site-001: gelöschte Geräte nahmen ihre kWh mit, die Stromkosten sanken.
    Die Zeilen bleiben (kein Fremdschlüssel) und stehen unter der alten ID als „gelöscht"."""
    grow = await make_grow(session, price=0.4)
    await make_device(session, grow.id, "light-1")
    await add_point(session, "light-1", grow.id, IN_WINDOW, wh=100.0, estimated=False)
    await add_point(session, "weg-1", grow.id, IN_WINDOW, wh=400.0, estimated=False)

    report = await energy_between(
        session,
        grow_id=grow.id,
        since=NOON,
        until=NOON + timedelta(hours=1),
    )

    assert report.total_kwh == pytest.approx(0.5)
    deleted = next(device for device in report.devices if device.device_id == "weg-1")
    assert "gelöscht" in deleted.name
    assert deleted.kwh == pytest.approx(0.4)
