"""Prognosen und Selbstbenotung (WP-243, Produktkonzept PI-06).

Der grösste Teil läuft direkt gegen `ai.forecasts` — dieselbe Wahl wie bei
`from_missing_rules()` in `test_recommendations.py`: die Funktionen nehmen `now`
explizit entgegen, ein Test steuert damit exakt, was „jetzt" und „in einer Stunde"
bedeutet, ohne an die reale Uhr gebunden zu sein. Der letzte Abschnitt („Über HTTP")
prüft stattdessen die Anbindung selbst — Router, Pydantic-Schema, Statuscodes —, die
die direkten Aufrufe nicht sehen können.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.forecasts import (
    HORIZON,
    ForecastResolution,
    generate,
    quality,
    resolve_due,
)
from grow.models import Grow, GrowPhase
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types

NOW = datetime(2026, 8, 20, 12, 0, tzinfo=UTC)
"""Mitten am Tag beim Lichtplan `06:00`–`22:00` — `NOW` und `NOW + HORIZON` liegen
beide im Taglicht, solange ein Test nichts anderes braucht."""

TARGETS: dict[str, object] = {
    "temperature": {"min": 20.0, "target": 24.0, "max": 26.0},
    "temperature_night": {"min": 16.0, "target": 18.0, "max": 20.0},
}
LIGHT_SCHEDULE = {"on": "06:00", "off": "22:00", "ramp_min": 0}


async def _tent(session: AsyncSession, *, now: datetime = NOW) -> Grow:
    await ensure_sensor_types(session)
    highest = await session.scalar(select(func.max(Grow.number)))
    grow = Grow(
        number=int(highest or 0) + 1,
        name="Prognose",
        started_at=(now - timedelta(days=20)).date(),
    )
    session.add(grow)
    await session.flush()
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=1,
            started_at=now - timedelta(days=10),
            targets=TARGETS,
            light_schedule=LIGHT_SCHEDULE,
        )
    )
    await session.flush()
    return grow


async def _feed(
    session: AsyncSession,
    grow: Grow,
    quantity: str,
    values: list[float],
    *,
    end: datetime,
    step: timedelta = timedelta(minutes=5),
) -> None:
    """Legt einen Sensor an und speist `values` in gleichmässigem Abstand ein, der

    jüngste Wert bei `end`."""
    sensor = Sensor(grow_id=grow.id, sensor_type_id=quantity, name=quantity)
    session.add(sensor)
    await session.flush()
    start = end - step * (len(values) - 1)
    for index, value in enumerate(values):
        session.add(
            Measurement(
                time=start + step * index,
                sensor_id=sensor.id,
                grow_id=grow.id,
                sensor_type_id=quantity,
                value=value,
                unit="°C",
            )
        )
    await session.flush()


# ── Erzeugen ─────────────────────────────────────────────────────────────────────


async def test_a_rising_trend_predicts_leaving_the_day_band(
    committed_session: AsyncSession,
) -> None:
    """25.8 °C steigt seit Kurzem stetig — in einer Stunde über 26 °C, dem Tag-Maximum."""
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0, 24.4, 24.8, 25.2, 25.8], end=NOW)

    forecasts = await generate(committed_session, grow_id=grow.id, now=NOW)

    assert len(forecasts) == 1
    forecast = forecasts[0]
    assert forecast.quantity == "temperature"
    assert forecast.target_at == NOW + HORIZON
    assert forecast.predicted_band_min == 20.0
    assert forecast.predicted_band_max == 26.0
    assert forecast.predicted_value > 26.0
    assert forecast.predicted_exit is True
    assert forecast.resolution == ForecastResolution.PENDING


async def test_a_stable_value_predicts_staying_in_band(committed_session: AsyncSession) -> None:
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0] * 5, end=NOW)

    forecasts = await generate(committed_session, grow_id=grow.id, now=NOW)

    assert len(forecasts) == 1
    assert forecasts[0].predicted_exit is False


async def test_too_few_measurements_yield_no_forecast(committed_session: AsyncSession) -> None:
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0, 24.5, 25.0], end=NOW)

    assert await generate(committed_session, grow_id=grow.id, now=NOW) == []


async def test_a_grow_without_a_phase_predicts_nothing(committed_session: AsyncSession) -> None:
    await ensure_sensor_types(committed_session)
    highest = await committed_session.scalar(select(func.max(Grow.number)))
    grow = Grow(
        number=int(highest or 0) + 1, name="Ohne Phase", started_at=(NOW - timedelta(days=1)).date()
    )
    committed_session.add(grow)
    await committed_session.flush()

    assert await generate(committed_session, grow_id=grow.id, now=NOW) == []


async def test_a_repeated_call_within_the_gap_does_not_duplicate(
    committed_session: AsyncSession,
) -> None:
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0] * 5, end=NOW)

    first = await generate(committed_session, grow_id=grow.id, now=NOW)
    second = await generate(committed_session, grow_id=grow.id, now=NOW + timedelta(minutes=10))

    assert len(first) == 1
    assert second == []


async def test_the_band_at_the_target_time_is_used_not_the_current_one(
    committed_session: AsyncSession,
) -> None:
    """`now` ist noch Tag (21:30), `target_at` (22:30) liegt schon nach `off` (22:00) —

    die Prognose muss am **Nacht**-Band gemessen werden. 24 °C ist im Tagband (20–26)
    unauffällig, aber über dem Nacht-Maximum von 20 °C.
    """
    now = datetime(2026, 8, 20, 21, 30, tzinfo=UTC)
    grow = await _tent(committed_session, now=now)
    await _feed(committed_session, grow, "temperature", [24.0] * 5, end=now)

    forecasts = await generate(committed_session, grow_id=grow.id, now=now)

    assert len(forecasts) == 1
    forecast = forecasts[0]
    assert forecast.predicted_band_min == 16.0
    assert forecast.predicted_band_max == 20.0
    assert forecast.predicted_exit is True


# ── Selbstbenotung ────────────────────────────────────────────────────────────────


async def test_a_correct_prediction_is_scored_as_a_hit(committed_session: AsyncSession) -> None:
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0, 24.4, 24.8, 25.2, 25.8], end=NOW)
    forecasts = await generate(committed_session, grow_id=grow.id, now=NOW)
    forecast = forecasts[0]
    assert forecast.predicted_exit is True

    target_at = forecast.target_at
    await _feed(committed_session, grow, "temperature", [27.0], end=target_at, step=timedelta())

    resolved = await resolve_due(
        committed_session, grow_id=grow.id, now=target_at + timedelta(minutes=1)
    )

    assert len(resolved) == 1
    assert resolved[0].resolution == ForecastResolution.HIT
    assert resolved[0].actual_exit is True
    assert resolved[0].actual_value == 27.0


async def test_a_wrong_prediction_is_scored_as_a_miss(committed_session: AsyncSession) -> None:
    """Dieselbe Prognose wie im Treffer-Fall, aber die Wirklichkeit blieb im Zielband —

    Produktkonzept-Akzeptanz 1: eine absichtlich falsche Prognose verschlechtert die
    ausgewiesene Qualität.
    """
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0, 24.4, 24.8, 25.2, 25.8], end=NOW)
    forecasts = await generate(committed_session, grow_id=grow.id, now=NOW)
    forecast = forecasts[0]
    assert forecast.predicted_exit is True

    target_at = forecast.target_at
    await _feed(committed_session, grow, "temperature", [24.5], end=target_at, step=timedelta())

    resolved = await resolve_due(
        committed_session, grow_id=grow.id, now=target_at + timedelta(minutes=1)
    )

    assert resolved[0].resolution == ForecastResolution.MISS
    assert resolved[0].actual_exit is False


async def test_missing_follow_up_data_is_neither_hit_nor_miss(
    committed_session: AsyncSession,
) -> None:
    """Produktkonzept-Akzeptanz 2: fehlende Folgedaten zählen nicht als Erfolg oder

    Misserfolg."""
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0] * 5, end=NOW)
    forecast = (await generate(committed_session, grow_id=grow.id, now=NOW))[0]

    resolved = await resolve_due(
        committed_session, grow_id=grow.id, now=forecast.target_at + timedelta(minutes=1)
    )

    assert resolved[0].resolution == ForecastResolution.NO_DATA
    assert resolved[0].actual_value is None
    assert resolved[0].resolution_reason is not None


async def test_a_forecast_before_its_target_time_is_left_pending(
    committed_session: AsyncSession,
) -> None:
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0] * 5, end=NOW)
    forecast = (await generate(committed_session, grow_id=grow.id, now=NOW))[0]

    resolved = await resolve_due(
        committed_session, grow_id=grow.id, now=NOW + timedelta(minutes=30)
    )

    assert resolved == []
    assert forecast.resolution == ForecastResolution.PENDING


# ── Qualität ─────────────────────────────────────────────────────────────────────


async def test_quality_reports_hit_rate_and_sample_size_together(
    committed_session: AsyncSession,
) -> None:
    """Produktkonzept-Akzeptanz 3: Trefferquote und Stichprobengrösse stehen immer

    zusammen — beide sind Felder derselben Auskunft."""
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0, 24.4, 24.8, 25.2, 25.8], end=NOW)
    forecast = (await generate(committed_session, grow_id=grow.id, now=NOW))[0]
    await _feed(
        committed_session, grow, "temperature", [27.0], end=forecast.target_at, step=timedelta()
    )
    await resolve_due(
        committed_session, grow_id=grow.id, now=forecast.target_at + timedelta(minutes=1)
    )

    report = await quality(committed_session, grow_id=grow.id)

    assert len(report) == 1
    assert report[0].sample_count == 1
    assert report[0].hits == 1
    assert report[0].hit_rate == pytest.approx(1.0)


async def test_no_data_forecasts_are_excluded_from_the_hit_rate(
    committed_session: AsyncSession,
) -> None:
    grow = await _tent(committed_session)
    await _feed(committed_session, grow, "temperature", [24.0] * 5, end=NOW)
    forecast = (await generate(committed_session, grow_id=grow.id, now=NOW))[0]
    await resolve_due(
        committed_session, grow_id=grow.id, now=forecast.target_at + timedelta(minutes=1)
    )

    report = await quality(committed_session, grow_id=grow.id)

    assert report[0].no_data == 1
    assert report[0].sample_count == 0
    assert report[0].hit_rate is None


# ── Über HTTP ────────────────────────────────────────────────────────────────────


async def test_the_endpoints_generate_list_and_report_quality_over_http(
    client: AsyncClient, session: AsyncSession
) -> None:
    """Rundweg über die echten Endpunkte — die direkten Aufrufe oben prüfen die

    Rechnung, dieser Test prüft die Anbindung: Router registriert, Pydantic-Schema
    passt zu den ORM-Feldern, Statuscodes stimmen.

    Ein durchgehend offener Lichtplan (`00:00`–`23:59`), damit dieser Test nicht davon
    abhängt, zu welcher Tageszeit er läuft — dieselbe Vorsicht wie in
    `test_api_monitoring.py`.
    """
    jetzt = datetime.now(UTC)
    await ensure_sensor_types(session)
    highest = await session.scalar(select(func.max(Grow.number)))
    grow = Grow(
        number=int(highest or 0) + 1,
        name="Prognose HTTP",
        started_at=(jetzt - timedelta(days=5)).date(),
    )
    session.add(grow)
    await session.flush()
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=1,
            started_at=jetzt - timedelta(days=2),
            targets={"temperature": {"min": 20.0, "target": 24.0, "max": 26.0}},
            light_schedule={"on": "00:00", "off": "23:59", "ramp_min": 0},
        )
    )
    await _feed(session, grow, "temperature", [24.0, 24.4, 24.8, 25.2, 25.8], end=jetzt)
    await session.commit()

    generated = await client.post(f"/api/v1/forecasts/generate?grow_id={grow.id}")
    assert generated.status_code == 200, generated.text
    rows = generated.json()
    assert len(rows) == 1
    assert rows[0]["quantity"] == "temperature"
    assert rows[0]["predicted_exit"] is True
    assert rows[0]["resolution"] == "pending"
    forecast_id = rows[0]["id"]

    listed = await client.get(f"/api/v1/forecasts?grow_id={grow.id}")
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [forecast_id]

    quality_report = await client.get(f"/api/v1/forecasts/quality?grow_id={grow.id}")
    assert quality_report.status_code == 200
    # Noch nichts bewertet — die Prognose ist erst in einer Stunde fällig.
    assert quality_report.json() == []


async def test_generating_for_an_unknown_grow_is_a_404(client: AsyncClient) -> None:
    response = await client.post("/api/v1/forecasts/generate?grow_id=gibtsnicht")
    assert response.status_code == 404
