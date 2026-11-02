"""Grow-Vergleich (Spec §42, WP-030b).

Der Vergleich ist eine Ansicht auf die Reports (`analytics/report.py`) — die Rechnung wird
dort geprüft. Hier geht es um das, was den Vergleich ehrlich macht:

* **Absolut und je Tag.** Ein kürzerer Grow verbraucht weniger, ohne sparsamer zu sein.
* **`None` statt 0**, wenn etwas nicht erfasst ist.
* **Einschränkungen benennen.** Ohne sie liest jemand aus „83 gegen 94 kWh" eine
  Verbesserung, die nur eine kürzere Laufzeit ist.
* **Kein Sieger.** Bei manuellen Eingriffen gibt es nicht einmal eine Richtung.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from analytics.comparison import Direction, compare
from devices.models import Device, DeviceOutput
from grow.models import CostCategory, CostEntry, Grow
from tests.conftest import ensure_sensor_types

UTC_ZONE = ZoneInfo("UTC")
NOW = datetime(2026, 9, 1, 12, tzinfo=UTC)


async def make_grow(
    session: AsyncSession,
    number: int,
    *,
    started: date = date(2026, 8, 1),
    ended: date | None = date(2026, 8, 20),
    price: float | None = 0.30,
) -> Grow:
    await ensure_sensor_types(session)
    grow = Grow(
        number=number,
        name=f"Grow {number}",
        started_at=started,
        ended_at=ended,
        electricity_price_per_kwh=price,
    )
    session.add(grow)
    await session.flush()
    return grow


async def add_energy(session: AsyncSession, grow: Grow, kwh: float) -> None:
    device = Device(
        id=f"light-{grow.number}",
        grow_id=grow.id,
        name="Licht",
        type="light",
        driver_type="simulation",
        rated_power_w=200.0,
    )
    session.add(device)
    await session.flush()
    session.add(
        DeviceOutput(
            time=datetime(2026, 8, 2, 12, tzinfo=UTC),
            device_id=device.id,
            grow_id=grow.id,
            power=True,
            output=100.0,
            power_w=200.0,
            energy_wh=kwh * 1000.0,
            energy_estimated=False,
            on_seconds=3600.0,
        )
    )
    await session.flush()


async def add_water(session: AsyncSession, grow: Grow, litres: float) -> None:
    session.add(
        CostEntry(
            grow_id=grow.id,
            category=CostCategory.WATER,
            label="Gießen",
            amount=2.0,
            quantity=litres,
            unit="l",
            occurred_on=date(2026, 8, 2),
        )
    )
    await session.flush()


def row(result: Any, metric: str) -> Any:
    return next(item for item in result.rows if item.metric == metric)


# ── Absolut und je Tag ────────────────────────────────────────────────────────


async def test_the_comparison_has_absolute_and_per_day_rows(session: AsyncSession) -> None:
    """**Der Kern.** Ein Grow, der 10 Tage lief, verbraucht weniger als einer mit 20 Tagen,
    ohne sparsamer zu sein — die Zahl je Tag ist die vergleichbare."""
    short = await make_grow(session, 720, started=date(2026, 8, 1), ended=date(2026, 8, 10))
    long = await make_grow(session, 721, started=date(2026, 8, 1), ended=date(2026, 8, 20))
    await add_energy(session, short, 50.0)
    await add_energy(session, long, 80.0)

    result = await compare(session, [short, long], now=NOW, zone=UTC_ZONE)
    assert row(result, "Energie").values == [pytest.approx(50.0), pytest.approx(80.0)]
    per_day = row(result, "Energie je Tag").values
    assert per_day[0] == pytest.approx(5.0), "10 Tage"
    assert per_day[1] == pytest.approx(4.0), "20 Tage — je Tag der sparsamere"


async def test_the_longer_grow_looks_worse_absolutely_and_better_per_day(
    session: AsyncSession,
) -> None:
    """Genau die Verwechslung, die §42 gefährlich macht: absolut mehr, je Tag weniger."""
    short = await make_grow(session, 722, ended=date(2026, 8, 5))
    long = await make_grow(session, 723, ended=date(2026, 8, 20))
    await add_energy(session, short, 30.0)
    await add_energy(session, long, 60.0)

    result = await compare(session, [short, long], now=NOW, zone=UTC_ZONE)
    absolute = row(result, "Energie").values
    per_day = row(result, "Energie je Tag").values
    assert absolute[0] < absolute[1]
    assert per_day[0] > per_day[1]


# ── None statt 0 ──────────────────────────────────────────────────────────────


async def test_a_grow_without_devices_shows_none_not_zero(session: AsyncSession) -> None:
    """**Am laufenden Stack aufgefallen.** Ein Grow ohne Geräte stand mit 0.0 kWh neben
    einem mit 3,67 kWh und sah damit aus wie der sparsamere."""
    with_device = await make_grow(session, 724)
    without = await make_grow(session, 725)
    await add_energy(session, with_device, 10.0)

    result = await compare(session, [with_device, without], now=NOW, zone=UTC_ZONE)
    assert row(result, "Energie").values == [pytest.approx(10.0), None]
    assert row(result, "Energie je Tag").values[1] is None


async def test_missing_water_is_none_and_named(session: AsyncSession) -> None:
    first = await make_grow(session, 726)
    second = await make_grow(session, 727)
    await add_water(session, first, 40.0)

    result = await compare(session, [first, second], now=NOW, zone=UTC_ZONE)
    assert row(result, "Wasser").values == [pytest.approx(40.0), None]
    assert any("Wassermenge" in caveat for caveat in result.caveats)


async def test_a_grow_without_any_cost_shows_none(session: AsyncSession) -> None:
    """`0.00` behauptet, der Grow sei umsonst gewesen."""
    first = await make_grow(session, 728, price=None)
    second = await make_grow(session, 729, price=None)
    await add_water(session, first, 10.0)

    result = await compare(session, [first, second], now=NOW, zone=UTC_ZONE)
    values = row(result, "Kosten").values
    assert values[0] is not None
    assert values[1] is None


# ── Einschränkungen ──────────────────────────────────────────────────────────


async def test_different_durations_are_named(session: AsyncSession) -> None:
    short = await make_grow(session, 730, ended=date(2026, 8, 5))
    long = await make_grow(session, 731, ended=date(2026, 8, 25))

    result = await compare(session, [short, long], now=NOW, zone=UTC_ZONE)
    assert any("unterschiedlich lang" in caveat for caveat in result.caveats)


async def test_similar_durations_are_not_flagged(session: AsyncSession) -> None:
    """Ein Tag Unterschied ist kein Einwand — sonst steht die Warnung immer da und
    niemand liest sie mehr."""
    first = await make_grow(session, 732, ended=date(2026, 8, 20))
    second = await make_grow(session, 733, ended=date(2026, 8, 21))

    result = await compare(session, [first, second], now=NOW, zone=UTC_ZONE)
    assert not any("unterschiedlich lang" in caveat for caveat in result.caveats)


async def test_a_running_grow_is_named(session: AsyncSession) -> None:
    finished = await make_grow(session, 734)
    running = await make_grow(session, 735, ended=None)

    result = await compare(session, [finished, running], now=NOW, zone=UTC_ZONE)
    assert any(
        "Nicht abgeschlossen" in caveat or "abgeschlossen" in caveat for caveat in result.caveats
    )


async def test_estimated_energy_is_named(session: AsyncSession) -> None:
    """Zwei Grows mit verschieden vielen messenden Geräten vergleichen unterschiedlich
    genaue Zahlen."""
    first = await make_grow(session, 736)
    second = await make_grow(session, 737)
    await add_energy(session, first, 10.0)
    await add_energy(session, second, 12.0)
    # Die Energie des zweiten Grows als geschätzt markieren.
    from sqlalchemy import update

    await session.execute(
        update(DeviceOutput).where(DeviceOutput.grow_id == second.id).values(energy_estimated=True)
    )
    await session.flush()

    result = await compare(session, [first, second], now=NOW, zone=UTC_ZONE)
    assert any("geschätzt" in caveat for caveat in result.caveats)


async def test_the_last_caveat_says_that_a_difference_is_not_a_cause(
    session: AsyncSession,
) -> None:
    """**Die Haltung des Pakets.** §42 fragt „welche Änderung hat etwas gebracht?" — ein
    Vergleich von zwei Läufen beantwortet das nicht, und das muss dastehen."""
    first = await make_grow(session, 738)
    second = await make_grow(session, 739)

    result = await compare(session, [first, second], now=NOW, zone=UTC_ZONE)
    assert "keine Ursache" in result.caveats[-1]
    assert "§43" in result.caveats[-1], "der Weg zur Antwort wird genannt"


# ── Richtung ──────────────────────────────────────────────────────────────────


async def test_manual_interventions_have_no_direction(session: AsyncSession) -> None:
    """Wenige können eine gut eingestellte Anlage bedeuten — oder einen Grow, um den sich
    niemand gekümmert hat."""
    first = await make_grow(session, 740)
    second = await make_grow(session, 741)

    result = await compare(session, [first, second], now=NOW, zone=UTC_ZONE)
    assert row(result, "Eingriffe manuell").direction == Direction.NONE
    assert row(result, "Energie").direction == Direction.LOWER
    assert row(result, "Klimastabilität").direction == Direction.HIGHER


async def test_the_duration_has_no_direction(session: AsyncSession) -> None:
    """Ein langer Grow ist nicht schlechter als ein kurzer."""
    first = await make_grow(session, 742)
    second = await make_grow(session, 743)

    result = await compare(session, [first, second], now=NOW, zone=UTC_ZONE)
    assert row(result, "Dauer").direction == Direction.NONE


# ── Mehr als zwei ─────────────────────────────────────────────────────────────


async def test_three_grows_can_be_compared(session: AsyncSession) -> None:
    """§42 zeigt zwei Spalten; drei sind dieselbe Frage. Eine Grenze bei zwei wäre
    willkürlich."""
    grows = [await make_grow(session, 744 + index) for index in range(3)]
    result = await compare(session, grows, now=NOW, zone=UTC_ZONE)
    assert len(result.columns) == 3
    assert all(len(item.values) == 3 for item in result.rows)


# ── Endpunkt ──────────────────────────────────────────────────────────────────


async def test_the_endpoint_compares_two_grows(client: AsyncClient) -> None:
    first = (await client.post("/api/v1/grows", json={"name": "A"})).json()
    second = (await client.post("/api/v1/grows", json={"name": "B"})).json()

    response = await client.get(f"/api/v1/grows/compare?ids={first['id']},{second['id']}")
    assert response.status_code == 200
    body = response.json()
    assert len(body["columns"]) == 2
    assert body["caveats"], "Einschränkungen stehen immer dabei"
    assert any(row["per_day"] for row in body["rows"])


async def test_one_grow_is_not_a_comparison(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Allein"})).json()
    response = await client.get(f"/api/v1/grows/compare?ids={grow['id']}")
    assert response.status_code == 422
    assert "zwei" in response.json()["detail"]


async def test_a_grow_cannot_be_compared_with_itself(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Selbst"})).json()
    response = await client.get(f"/api/v1/grows/compare?ids={grow['id']},{grow['id']}")
    assert response.status_code == 422


async def test_an_unknown_grow_is_404(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Da"})).json()
    response = await client.get(f"/api/v1/grows/compare?ids={grow['id']},gibt-es-nicht")
    assert response.status_code == 404
    assert "gibt-es-nicht" in response.json()["detail"]


async def test_the_compare_route_is_not_shadowed_by_the_grow_route(
    client: AsyncClient,
) -> None:
    """`/grows/{grow_id}` fängt `/grows/compare` ab, wenn es vorher deklariert ist —
    live passiert, Antwort war „Grow unbekannt". Der Test hält die Reihenfolge fest.
    """
    first = (await client.post("/api/v1/grows", json={"name": "X"})).json()
    second = (await client.post("/api/v1/grows", json={"name": "Y"})).json()
    response = await client.get(f"/api/v1/grows/compare?ids={first['id']},{second['id']}")
    assert response.status_code == 200, "die Reihenfolge der Routen ist verrutscht"
