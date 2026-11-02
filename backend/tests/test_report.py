"""Grow-Report (Spec §41, WP-030a).

Die zwei Tests, um die es geht:

* `test_a_phase_that_never_started_is_not_scored` — am laufenden Stack gefunden: zwei
  Phasen bekamen dieselben Messwerte und dieselben 91,7 %, und die Blüte wurde bewertet,
  obwohl sie noch nicht begonnen hatte.
* `test_stability_uses_the_targets_of_each_phase` — eine einzige Stabilitätszahl gegen die
  Ziele der aktuellen Phase wäre ein Blütenziel auf Sämlingsdaten.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from analytics.report import build
from automation.models import ActionOutcome, ActorType, AuditEntry, SubjectType
from grow.models import CostCategory, CostEntry, Grow, GrowPhase
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types

UTC_ZONE = ZoneInfo("UTC")
START = date(2026, 8, 1)
NOW = datetime(2026, 8, 11, 12, tzinfo=UTC)


async def make_grow(session: AsyncSession, *, number: int = 700, **fields: Any) -> Grow:
    await ensure_sensor_types(session)
    grow = Grow(number=number, name="Report", started_at=START, **fields)
    session.add(grow)
    await session.flush()
    return grow


async def add_phase(
    session: AsyncSession,
    grow: Grow,
    name: str,
    ordinal: int,
    *,
    started: datetime | None,
    ended: datetime | None = None,
    targets: dict[str, Any] | None = None,
) -> GrowPhase:
    phase = GrowPhase(
        grow_id=grow.id,
        name=name,
        ordinal=ordinal,
        started_at=started,
        ended_at=ended,
        # `is None` und nicht `or`: ein ausdrücklich leeres `{}` ist eine Aussage („keine
        # Zielbereiche") und darf nicht durch den Standard ersetzt werden. Genau daran ist
        # der Test „Phase ohne Ziele" zürst gescheitert.
        targets=(
            {"temperature": {"min": 22.0, "target": 25.0, "max": 28.0}}
            if targets is None
            else targets
        ),
    )
    session.add(phase)
    await session.flush()
    return phase


async def add_measurements(
    session: AsyncSession,
    grow: Grow,
    values: list[tuple[datetime, float]],
    *,
    quantity: str = "temperature",
    unit: str = "celsius",
) -> None:
    sensor = Sensor(grow_id=grow.id, sensor_type_id=quantity, name=f"{quantity}-{grow.number}")
    session.add(sensor)
    await session.flush()
    for when, value in values:
        session.add(
            Measurement(
                time=when,
                sensor_id=sensor.id,
                grow_id=grow.id,
                sensor_type_id=quantity,
                unit=unit,
                value=value,
                quality=1.0,
            )
        )
    await session.flush()


# ── Dauer ─────────────────────────────────────────────────────────────────────


async def test_the_duration_counts_the_first_day(session: AsyncSession) -> None:
    """Tag 1 ist der Starttag, wie in der Timeline (§25).

    Ein Grow, der heute begonnen hat, dauert einen Tag und nicht null.
    """
    grow = await make_grow(session)
    report = await build(session, grow, now=datetime(2026, 8, 1, 18, tzinfo=UTC), zone=UTC_ZONE)
    assert report.duration_days == 1


async def test_a_finished_grow_has_a_fixed_duration(session: AsyncSession) -> None:
    grow = await make_grow(session, ended_at=date(2026, 8, 10))
    report = await build(session, grow, now=NOW + timedelta(days=100), zone=UTC_ZONE)
    assert report.duration_days == 10


# ── Klimastabilität ──────────────────────────────────────────────────────────


async def test_stability_uses_the_targets_of_each_phase(session: AsyncSession) -> None:
    """**Der Kern des Pakets.**

    Eine einzige Zahl gegen die Ziele der aktuellen Phase gerechnet legte ein Blütenziel
    auf Sämlingsdaten. Hier hat die zweite Phase ein anderes Ziel, und dieselben Messwerte
    ergeben darum unterschiedliche Bewertungen.
    """
    grow = await make_grow(session, number=701)
    await add_phase(
        session,
        grow,
        "vegetative",
        0,
        started=datetime(2026, 8, 1, tzinfo=UTC),
        ended=datetime(2026, 8, 5, tzinfo=UTC),
        targets={"temperature": {"min": 22.0, "max": 28.0}},
    )
    await add_phase(
        session,
        grow,
        "flowering",
        1,
        started=datetime(2026, 8, 5, tzinfo=UTC),
        targets={"temperature": {"min": 18.0, "max": 22.0}},
    )
    # 25 °C: in der ersten Phase im Ziel, in der zweiten zu warm.
    await add_measurements(
        session,
        grow,
        [(datetime(2026, 8, 2, hour, tzinfo=UTC), 25.0) for hour in range(10)]
        + [(datetime(2026, 8, 6, hour, tzinfo=UTC), 25.0) for hour in range(10)],
    )

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    scores = {phase.phase: phase.percent for phase in report.stability_by_phase}
    assert scores == {"vegetative": pytest.approx(100.0), "flowering": pytest.approx(0.0)}
    assert report.stability_percent == pytest.approx(50.0), "gewichtet über beide Phasen"


async def test_a_phase_that_never_started_is_not_scored(session: AsyncSession) -> None:
    """**Am laufenden Stack gefunden.** Der erste Entwurf setzte ersatzweise den
    Grow-Start ein; dadurch bekamen zwei Phasen dieselben 20 Messwerte und dieselben
    91,7 %, und die Blüte wurde bewertet, obwohl sie noch nicht begonnen hatte.
    """
    grow = await make_grow(session, number=702)
    await add_phase(session, grow, "vegetative", 0, started=datetime(2026, 8, 1, tzinfo=UTC))
    await add_phase(session, grow, "flowering", 1, started=None)
    await add_measurements(
        session, grow, [(datetime(2026, 8, 2, hour, tzinfo=UTC), 25.0) for hour in range(5)]
    )

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert [phase.phase for phase in report.stability_by_phase] == ["vegetative"]


async def test_a_phase_without_targets_is_not_scored(session: AsyncSession) -> None:
    """Ein 0-%-Eintrag sähe wie ein schlechtes Ergebnis aus und bedeutete nur, dass
    nichts eingestellt war."""
    grow = await make_grow(session, number=703)
    await add_phase(
        session, grow, "ohne Ziele", 0, started=datetime(2026, 8, 1, tzinfo=UTC), targets={}
    )
    await add_measurements(session, grow, [(datetime(2026, 8, 2, tzinfo=UTC), 25.0)])

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.stability_by_phase == []
    assert report.stability_percent is None
    assert any("Klimastabilität" in item for item in report.missing)


async def test_the_overall_score_is_weighted_by_samples(session: AsyncSession) -> None:
    """Nicht ungewichtet: eine zweitägige Anfangsphase wäre sonst so schwer wie acht
    Wochen Blüte. Und nicht nach Dauer: eine Phase mit ausgefallenem Sensor soll nicht so
    zählen wie eine mit durchgehender Messung."""
    grow = await make_grow(session, number=704)
    await add_phase(
        session,
        grow,
        "kurz",
        0,
        started=datetime(2026, 8, 1, tzinfo=UTC),
        ended=datetime(2026, 8, 2, tzinfo=UTC),
        targets={"temperature": {"min": 18.0, "max": 22.0}},
    )
    await add_phase(
        session,
        grow,
        "lang",
        1,
        started=datetime(2026, 8, 2, tzinfo=UTC),
        targets={"temperature": {"min": 22.0, "max": 28.0}},
    )
    await add_measurements(
        session,
        grow,
        [(datetime(2026, 8, 1, 1, tzinfo=UTC), 25.0)]  # 1 Wert, 0 %
        + [(datetime(2026, 8, 3, hour, tzinfo=UTC), 25.0) for hour in range(9)],  # 9 Werte, 100 %
    )

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.stability_percent == pytest.approx(90.0)


# ── Mittelwerte ───────────────────────────────────────────────────────────────


async def test_averages_are_weighted_by_samples(session: AsyncSession) -> None:
    """Der Mittelwert von Stundenmittelwerten ist nur dann der Mittelwert der Messwerte,
    wenn jede Stunde gleich viele hat — und das ist sie nicht, sobald ein Sensor ausfällt.
    """
    grow = await make_grow(session, number=705)
    # Stunde 1: neun Werte à 20 °C. Stunde 2: ein Wert à 30 °C.
    values = [(datetime(2026, 8, 2, 1, minute, tzinfo=UTC), 20.0) for minute in range(9)]
    values.append((datetime(2026, 8, 2, 2, tzinfo=UTC), 30.0))
    await add_measurements(session, grow, values)

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    temperature = next(item for item in report.averages if item.quantity == "temperature")
    assert temperature.value == pytest.approx(21.0), "ungewichtet wären es 25 °C"
    assert temperature.samples == 10


async def test_without_measurements_the_gap_is_named(session: AsyncSession) -> None:
    grow = await make_grow(session, number=706)
    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.averages == []
    assert any("Durchschnittswerte" in item for item in report.missing)


# ── Wasser ────────────────────────────────────────────────────────────────────


async def test_water_comes_from_the_cost_entries(session: AsyncSession) -> None:
    """Spec §41 zeigt „Water 81.2 L" als Menge."""
    grow = await make_grow(session, number=707)
    for quantity in (40.0, 41.2):
        session.add(
            CostEntry(
                grow_id=grow.id,
                category=CostCategory.WATER,
                label="Gießen",
                amount=2.0,
                quantity=quantity,
                unit="l",
                occurred_on=date(2026, 8, 2),
            )
        )
    await session.flush()

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.water_litres == pytest.approx(81.2)


async def test_missing_water_is_named_not_zero(session: AsyncSession) -> None:
    """**Ein Bericht mit „Water 0.0 L" behauptet, es sei nicht gegossen worden.**"""
    grow = await make_grow(session, number=708)
    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.water_litres is None
    assert any("Wasser" in item for item in report.missing)
    assert "nicht erfasst" in report.describe()


async def test_water_in_another_unit_is_not_reported_as_litres(session: AsyncSession) -> None:
    grow = await make_grow(session, number=709)
    session.add(
        CostEntry(
            grow_id=grow.id,
            category=CostCategory.WATER,
            label="Kanister",
            amount=2.0,
            quantity=5.0,
            unit="gal",
            occurred_on=date(2026, 8, 2),
        )
    )
    await session.flush()

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.water_litres is None
    assert any("Liter" in item for item in report.missing)


# ── Interventionen ────────────────────────────────────────────────────────────


async def test_interventions_are_counted_per_actor(session: AsyncSession) -> None:
    """Spec §41: „Automation interventions 284   AI 37   Manual 19"."""
    grow = await make_grow(session, number=710)
    for actor, count in ((ActorType.AUTOMATION, 3), (ActorType.USER, 2), (ActorType.AI, 1)):
        for index in range(count):
            session.add(
                AuditEntry(
                    grow_id=grow.id,
                    occurred_at=datetime(2026, 8, 2, index, tzinfo=UTC),
                    actor_type=actor,
                    action="actuate",
                    subject_type=SubjectType.DEVICE,
                    subject_id="light-1",
                    outcome=ActionOutcome.APPLIED,
                    reason="Test",
                )
            )
    await session.flush()

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.interventions.automation == 3
    assert report.interventions.manual == 2
    assert report.interventions.ai == 1
    assert report.interventions.total == 6


async def test_repeated_entries_count_with_their_repeat_count(session: AsyncSession) -> None:
    """Seit WP-042 ist ein anhaltender Zustand **ein** Eintrag mit Zähler.

    Ohne `repeat_count` hänge die Zahl an der Entprellung, und zwei Grows wären nicht
    vergleichbar (§42) — der ganze Zweck der Zahl.
    """
    grow = await make_grow(session, number=711)
    session.add(
        AuditEntry(
            grow_id=grow.id,
            occurred_at=datetime(2026, 8, 2, tzinfo=UTC),
            actor_type=ActorType.AUTOMATION,
            action="actuate",
            subject_type=SubjectType.DEVICE,
            subject_id="light-1",
            outcome=ActionOutcome.CLAMPED,
            reason="Test",
            repeat_count=108,
        )
    )
    await session.flush()

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.interventions.automation == 108


# ── Endpunkt ──────────────────────────────────────────────────────────────────


async def test_the_endpoint_answers_the_layout_from_the_spec(client: AsyncClient) -> None:
    grow = (
        await client.post("/api/v1/grows", json={"name": "Report", "started_at": "2026-08-01"})
    ).json()
    response = await client.get(f"/api/v1/grows/{grow['id']}/report")
    assert response.status_code == 200
    body = response.json()

    assert body["number"] == grow["number"]
    assert "GROW #" in body["summary"]
    assert "Duration" in body["summary"]
    assert body["computed_at"] is not None, "der Report wird gerechnet, nicht eingefroren"
    assert isinstance(body["missing"], list)


async def test_the_report_of_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/grows/gibt-es-nicht/report")).status_code == 404
