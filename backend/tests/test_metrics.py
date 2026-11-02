"""Derived Metrics Engine (Spec §21, §22)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import FrozenClock
from grow.models import Grow, GrowPhase, Zone
from sensors.metrics import (
    MIN_TREND_SAMPLES,
    STABILITY_TTL_S,
    DerivedMetricsEngine,
    Metric,
    MetricValue,
    StabilityCache,
    TargetRange,
    parse_targets,
    stability_percent,
    trend_per_10min,
    weighted_overall,
)
from sensors.models import DerivedMetric, Measurement, Sensor
from tests.conftest import ensure_sensor_types

# ── Trendberechnung ─────────────────────────────────────────────────────────────


def _points(values: list[float], step_s: int = 60) -> list[tuple[datetime, float]]:
    base = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
    return [(base + timedelta(seconds=step_s * i), value) for i, value in enumerate(values)]


def test_rising_series_has_a_positive_trend() -> None:
    """1 % je Minute sind 10 % je 10 Minuten — die Einheit aus Spec §17."""
    trend = trend_per_10min(_points([50.0, 51.0, 52.0, 53.0, 54.0]))
    assert trend == pytest.approx(10.0, rel=1e-6)


def test_falling_series_has_a_negative_trend() -> None:
    assert trend_per_10min(_points([60.0, 59.0, 58.0, 57.0])) == pytest.approx(-10.0)


def test_flat_series_has_no_trend() -> None:
    assert trend_per_10min(_points([55.0] * 6)) == pytest.approx(0.0)


def test_trend_is_robust_against_noise() -> None:
    """Der Grund für die Ausgleichsgerade: ein Differenzenquotient über zwei Punkte
    würde beim letzten Ausreißer eine Steigung von +36 %/10min melden."""
    noisy = [50.0, 50.6, 50.9, 51.6, 52.1, 52.4, 53.6]
    trend = trend_per_10min(_points(noisy))
    assert trend is not None
    assert 4.0 < trend < 7.0


def test_trend_needs_enough_points() -> None:
    """Eine erfundene Steigung wäre schlimmer als keine — eine Regel handelt darauf."""
    assert trend_per_10min(_points([50.0, 51.0])) is None
    assert trend_per_10min(_points([50.0] * (MIN_TREND_SAMPLES - 1))) is None
    assert trend_per_10min(_points([50.0] * MIN_TREND_SAMPLES)) is not None


def test_trend_of_points_at_the_same_instant_is_none() -> None:
    base = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
    assert trend_per_10min([(base, 1.0), (base, 2.0), (base, 3.0), (base, 4.0)]) is None


def test_trend_handles_uneven_spacing() -> None:
    """Bei Lücken in der Zeitreihe darf die Steigung nicht davonlaufen."""
    base = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)
    points = [
        (base, 50.0),
        (base + timedelta(minutes=1), 51.0),
        (base + timedelta(minutes=10), 60.0),
        (base + timedelta(minutes=11), 61.0),
    ]
    trend = trend_per_10min(points)
    assert trend == pytest.approx(10.0, rel=0.05)


# ── Zielbereiche ────────────────────────────────────────────────────────────────


def test_target_range_contains() -> None:
    target = TargetRange(minimum=22.0, target=25.0, maximum=28.0)
    assert target.contains(25.0)
    assert target.contains(22.0)
    assert target.contains(28.0)
    assert not target.contains(21.9)
    assert not target.contains(28.1)


def test_open_ended_target_is_not_a_violation() -> None:
    """Eine fehlende Grenze heißt "offen", nicht "verletzt"."""
    assert TargetRange(minimum=22.0).contains(500.0)
    assert TargetRange(maximum=28.0).contains(-100.0)


def test_target_without_bounds_is_not_defined() -> None:
    assert TargetRange(target=25.0).defined is False
    assert TargetRange(minimum=22.0).defined is True


def test_targets_are_parsed_from_the_phase() -> None:
    """Format aus Spec §12."""
    targets = parse_targets(
        {
            "temperature": {"min": 22, "target": 25, "max": 28},
            "humidity": {"min": 45, "target": 55, "max": 62},
            "quatsch": "kein Objekt",
        }
    )
    assert set(targets) == {"temperature", "humidity"}
    assert targets["temperature"].maximum == 28.0
    assert targets["humidity"].target == 55.0


def test_boolean_is_not_read_as_a_bound() -> None:
    assert parse_targets({"temperature": {"min": True}})["temperature"].minimum is None


# ── Stability Score ─────────────────────────────────────────────────────────────


def test_all_values_inside_the_range_score_full() -> None:
    target = TargetRange(minimum=22.0, maximum=28.0)
    assert stability_percent([24.0, 25.0, 26.0], target) == pytest.approx(100.0)


def test_half_outside_scores_half() -> None:
    target = TargetRange(minimum=22.0, maximum=28.0)
    assert stability_percent([25.0, 25.0, 30.0, 31.0], target) == pytest.approx(50.0)


def test_stability_measures_time_in_range_not_distance_from_target() -> None:
    """Ein Grow stabil bei 24 °C bei Ziel 25 °C ist stabil — nur falsch eingestellt.
    Die beiden Aussagen zu vermischen macht die Zahl unbrauchbar."""
    target = TargetRange(minimum=22.0, target=25.0, maximum=28.0)
    assert stability_percent([24.0] * 100, target) == pytest.approx(100.0)


def test_no_target_means_no_score() -> None:
    """100 % zu melden, wo kein Ziel gesetzt ist, wäre eine Falschaussage."""
    assert stability_percent([25.0], TargetRange()) is None


def test_no_values_means_no_score() -> None:
    assert stability_percent([], TargetRange(minimum=22.0)) is None


def test_overall_is_the_weighted_mean() -> None:
    scores = {
        Metric.STABILITY_TEMPERATURE: 93.0,
        Metric.STABILITY_HUMIDITY: 88.0,
        Metric.STABILITY_VPD: 91.0,
    }
    # Das Beispiel aus Spec §21: 93, 88, 91 -> 90,7 %.
    assert weighted_overall(scores) == pytest.approx(90.67, abs=0.01)


def test_overall_without_scores_is_none() -> None:
    assert weighted_overall({}) is None


def test_overall_ignores_unknown_metrics() -> None:
    assert weighted_overall({Metric.VPD: 50.0}) is None


# ── Engine ──────────────────────────────────────────────────────────────────────


async def _setup(
    session: AsyncSession, number: int = 200, with_phase: bool = True
) -> tuple[Grow, dict[str, Zone]]:
    grow = Grow(number=number, name="Metriken", started_at=date(2026, 8, 1))
    session.add(grow)
    await ensure_sensor_types(session)

    zones: dict[str, Zone] = {}
    for key, label in (("canopy", "Canopy"), ("room", "Room")):
        zone = Zone(grow_id=grow.id, key=key, name=label)
        session.add(zone)
        zones[key] = zone
    await session.flush()

    if with_phase:
        session.add(
            GrowPhase(
                grow_id=grow.id,
                name="flowering",
                ordinal=0,
                started_at=datetime(2026, 8, 1, tzinfo=UTC),
                targets={
                    "temperature": {"min": 22, "target": 25, "max": 28},
                    "humidity": {"min": 45, "target": 55, "max": 62},
                    "vpd": {"min": 1.0, "target": 1.3, "max": 1.6},
                },
            )
        )
        await session.flush()
    return grow, zones


async def _sensor(
    session: AsyncSession,
    grow: Grow,
    zone: Zone | None,
    sensor_type_id: str,
    value: float | None,
    clock: FrozenClock,
    age_s: float = 0.0,
) -> Sensor:
    sensor = Sensor(
        grow_id=grow.id,
        zone_id=zone.id if zone else None,
        sensor_type_id=sensor_type_id,
        name=f"{zone.key if zone else 'x'}-{sensor_type_id}",
        last_value=value,
        last_seen_at=clock.now() - timedelta(seconds=age_s) if value is not None else None,
    )
    session.add(sensor)
    await session.flush()
    return sensor


async def test_vpd_is_computed_from_temperature_and_humidity(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, zones = await _setup(session, 200)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock)

    values = await DerivedMetricsEngine(session, clock).compute_now(grow.id)
    by_metric = {value.metric: value for value in values}

    assert by_metric[Metric.VPD].value == pytest.approx(1.268, rel=0.02)
    assert by_metric[Metric.VPD].unit == "kpa"
    assert by_metric[Metric.VPD].inputs == {"temperature": 25.0, "humidity": 60.0}


async def test_absolute_humidity_and_dew_point_are_computed(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, zones = await _setup(session, 201)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock)

    by_metric = {
        value.metric: value
        for value in await DerivedMetricsEngine(session, clock).compute_now(grow.id)
    }
    assert by_metric[Metric.ABSOLUTE_HUMIDITY].value == pytest.approx(13.8, rel=0.02)
    assert by_metric[Metric.DEW_POINT].value == pytest.approx(16.7, abs=0.3)


async def test_leaf_vpd_needs_a_leaf_temperature(session: AsyncSession, clock: FrozenClock) -> None:
    grow, zones = await _setup(session, 202)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock)

    engine = DerivedMetricsEngine(session, clock)
    without = {value.metric for value in await engine.compute_now(grow.id)}
    assert Metric.LEAF_VPD not in without

    await _sensor(session, grow, zones["canopy"], "leaf_temperature", 27.0, clock)
    values = {value.metric: value for value in await engine.compute_now(grow.id)}
    assert Metric.LEAF_VPD in values
    assert values[Metric.LEAF_VPD].value > values[Metric.VPD].value


async def test_leaf_air_delta_is_positive_when_the_leaf_is_warmer_than_the_air(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """WP-240 (KI_VISION_HARDWAREPLAN.md §19, Schritt J): vorzeichenbehaftet, damit ein
    Blatt kälter als die Luft (Verdunstungskühlung) von wärmer als die Luft (der
    Normalfall unter Licht) unterscheidbar bleibt — anders als eine reine Spanne
    (`ZONE_TEMPERATURE_GRADIENT`)."""
    grow, zones = await _setup(session, 216)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock)

    engine = DerivedMetricsEngine(session, clock)
    without = {value.metric for value in await engine.compute_now(grow.id)}
    assert Metric.LEAF_AIR_DELTA not in without

    await _sensor(session, grow, zones["canopy"], "leaf_temperature", 27.0, clock)
    values = {value.metric: value for value in await engine.compute_now(grow.id)}
    assert values[Metric.LEAF_AIR_DELTA].value == pytest.approx(2.0)
    assert values[Metric.LEAF_AIR_DELTA].inputs["leaf_temperature"] == 27.0


async def test_leaf_air_delta_is_negative_when_the_leaf_is_cooler_than_the_air(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, zones = await _setup(session, 217)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock)
    await _sensor(session, grow, zones["canopy"], "leaf_temperature", 22.5, clock)

    values = {
        value.metric: value
        for value in await DerivedMetricsEngine(session, clock).compute_now(grow.id)
    }
    assert values[Metric.LEAF_AIR_DELTA].value == pytest.approx(-2.5)


async def test_stale_readings_are_ignored(session: AsyncSession, clock: FrozenClock) -> None:
    """Eine Kennzahl aus einem zehn Minuten alten Feuchtewert wäre eine Behauptung,
    keine Messung (Spec §35)."""
    grow, zones = await _setup(session, 203)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock, age_s=600)

    metrics = {
        value.metric for value in await DerivedMetricsEngine(session, clock).compute_now(grow.id)
    }
    assert Metric.VPD not in metrics


async def test_zone_gradient_is_the_span(session: AsyncSession, clock: FrozenClock) -> None:
    """Das Beispiel aus Spec §22: Room 21,4 · Canopy 25,2 → Spanne 3,8 K."""
    grow, zones = await _setup(session, 204)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.2, clock)
    await _sensor(session, grow, zones["room"], "temperature", 21.4, clock)

    values = {
        value.metric: value
        for value in await DerivedMetricsEngine(session, clock).compute_now(grow.id)
    }
    gradient = values[Metric.ZONE_TEMPERATURE_GRADIENT]
    assert gradient.value == pytest.approx(3.8, abs=0.01)
    assert gradient.inputs["warmest_zone"] == zones["canopy"].id


async def test_no_gradient_with_a_single_zone(session: AsyncSession, clock: FrozenClock) -> None:
    grow, zones = await _setup(session, 205)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    metrics = {
        value.metric for value in await DerivedMetricsEngine(session, clock).compute_now(grow.id)
    }
    assert Metric.ZONE_TEMPERATURE_GRADIENT not in metrics


# ── Trends aus der Zeitreihe ────────────────────────────────────────────────────


async def test_humidity_trend_from_measurements(session: AsyncSession, clock: FrozenClock) -> None:
    grow, zones = await _setup(session, 206)
    sensor = await _sensor(session, grow, zones["canopy"], "humidity", 58.0, clock)
    start = clock.now() - timedelta(minutes=10)
    session.add_all(
        Measurement(
            time=start + timedelta(minutes=i),
            sensor_id=sensor.id,
            grow_id=grow.id,
            zone_id=zones["canopy"].id,
            sensor_type_id="humidity",
            value=55.0 + i * 0.5,
            unit="percent",
        )
        for i in range(11)
    )
    await session.flush()

    trends = await DerivedMetricsEngine(session, clock).compute_trends(grow.id)
    humidity = next(item for item in trends if item.metric is Metric.HUMIDITY_TREND)
    assert humidity.value == pytest.approx(5.0, rel=0.01)
    assert humidity.unit == "percent_per_10min"
    assert humidity.inputs["samples"] == 11


async def test_implausible_values_are_excluded_from_trends(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """Ein defekter Sensor darf keinen Trend erzeugen, auf den eine Regel reagiert."""
    grow, zones = await _setup(session, 207)
    sensor = await _sensor(session, grow, zones["canopy"], "humidity", 58.0, clock)
    start = clock.now() - timedelta(minutes=10)
    session.add_all(
        [
            *(
                Measurement(
                    time=start + timedelta(minutes=i),
                    sensor_id=sensor.id,
                    grow_id=grow.id,
                    zone_id=zones["canopy"].id,
                    sensor_type_id="humidity",
                    value=55.0,
                    unit="percent",
                )
                for i in range(6)
            ),
            Measurement(
                time=start + timedelta(minutes=7),
                sensor_id=sensor.id,
                grow_id=grow.id,
                zone_id=zones["canopy"].id,
                sensor_type_id="humidity",
                value=900.0,
                unit="percent",
                quality=0.0,
            ),
        ]
    )
    await session.flush()

    trends = await DerivedMetricsEngine(session, clock).compute_trends(grow.id)
    humidity = next(item for item in trends if item.metric is Metric.HUMIDITY_TREND)
    assert humidity.value == pytest.approx(0.0, abs=0.01)


async def test_no_trend_without_history(session: AsyncSession, clock: FrozenClock) -> None:
    grow, _ = await _setup(session, 208)
    assert await DerivedMetricsEngine(session, clock).compute_trends(grow.id) == []


# ── Stability aus der Zeitreihe ─────────────────────────────────────────────────


async def _fill(
    session: AsyncSession,
    grow: Grow,
    zone: Zone,
    sensor: Sensor,
    sensor_type_id: str,
    values: list[float],
    clock: FrozenClock,
) -> None:
    start = clock.now() - timedelta(minutes=len(values))
    session.add_all(
        Measurement(
            time=start + timedelta(minutes=i),
            sensor_id=sensor.id,
            grow_id=grow.id,
            zone_id=zone.id,
            sensor_type_id=sensor_type_id,
            value=value,
            unit="",
        )
        for i, value in enumerate(values)
    )
    await session.flush()


async def test_stability_uses_the_phase_targets(session: AsyncSession, clock: FrozenClock) -> None:
    grow, zones = await _setup(session, 209)
    sensor = await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    # Acht Werte drin, zwei draußen -> 80 %.
    await _fill(
        session,
        grow,
        zones["canopy"],
        sensor,
        "temperature",
        [25.0] * 8 + [31.0, 32.0],
        clock,
    )

    values = await DerivedMetricsEngine(session, clock).compute_stability(grow.id)
    temperature = next(item for item in values if item.metric is Metric.STABILITY_TEMPERATURE)
    assert temperature.value == pytest.approx(80.0)
    # **Beide Bereiche**, nicht der gerade geltende (WP-088): der Wert ist gegen Tag
    # und Nacht gerechnet, und wer ihn nachvollziehen will, braucht beide.
    assert temperature.inputs["day"] == "22–28"


async def test_overall_stability_is_reported(session: AsyncSession, clock: FrozenClock) -> None:
    grow, zones = await _setup(session, 210)
    temperature = await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    humidity = await _sensor(session, grow, zones["canopy"], "humidity", 55.0, clock)
    await _fill(session, grow, zones["canopy"], temperature, "temperature", [25.0] * 10, clock)
    await _fill(
        session, grow, zones["canopy"], humidity, "humidity", [55.0] * 5 + [70.0] * 5, clock
    )

    values = {
        item.metric: item
        for item in await DerivedMetricsEngine(session, clock).compute_stability(grow.id)
    }
    assert values[Metric.STABILITY_TEMPERATURE].value == pytest.approx(100.0)
    assert values[Metric.STABILITY_HUMIDITY].value == pytest.approx(50.0)
    assert values[Metric.STABILITY_OVERALL].value == pytest.approx(75.0)


async def test_no_stability_without_a_phase(session: AsyncSession, clock: FrozenClock) -> None:
    """Ohne Zielbereiche wird nicht heimlich mit erfundenen Werten gerechnet (Spec §12)."""
    grow, zones = await _setup(session, 211, with_phase=False)
    sensor = await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _fill(session, grow, zones["canopy"], sensor, "temperature", [25.0] * 10, clock)

    assert await DerivedMetricsEngine(session, clock).compute_stability(grow.id) == []


# ── Persistenz ──────────────────────────────────────────────────────────────────


async def test_metrics_are_stored(session: AsyncSession, clock: FrozenClock) -> None:
    grow, zones = await _setup(session, 212)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock)

    engine = DerivedMetricsEngine(session, clock)
    values = await engine.compute_and_store(grow.id)
    await session.flush()

    rows = (
        await session.scalars(select(DerivedMetric).where(DerivedMetric.grow_id == grow.id))
    ).all()
    assert len(rows) == len(values)
    stored = {row.metric: row for row in rows}
    assert stored["vpd"].unit == "kpa"
    assert stored["vpd"].inputs["temperature"] == 25.0


async def test_storing_twice_overwrites_instead_of_failing(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """Abgeleitete Werte dürfen neu berechnet werden — ein Rohmesswert nie."""
    grow, zones = await _setup(session, 213)
    await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock)

    engine = DerivedMetricsEngine(session, clock)
    await engine.compute_and_store(grow.id)
    await engine.compute_and_store(grow.id)
    await session.flush()

    rows = (
        await session.scalars(
            select(DerivedMetric).where(
                DerivedMetric.grow_id == grow.id, DerivedMetric.metric == "vpd"
            )
        )
    ).all()
    assert len(rows) == 1


async def test_storing_nothing_is_a_noop(session: AsyncSession, clock: FrozenClock) -> None:
    grow, _ = await _setup(session, 214)
    assert await DerivedMetricsEngine(session, clock).store(grow.id, []) == 0


async def test_history_can_be_recomputed(session: AsyncSession, clock: FrozenClock) -> None:
    """Für einen Grow, der schon Daten hat, oder nach einer Formelkorrektur."""
    grow, zones = await _setup(session, 215)
    temperature = await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    humidity = await _sensor(session, grow, zones["canopy"], "humidity", 60.0, clock)
    start = clock.now() - timedelta(hours=2)
    session.add_all(
        [
            *(
                Measurement(
                    time=start + timedelta(minutes=5 * i),
                    sensor_id=temperature.id,
                    grow_id=grow.id,
                    zone_id=zones["canopy"].id,
                    sensor_type_id="temperature",
                    value=25.0,
                    unit="celsius",
                )
                for i in range(25)
            ),
            *(
                Measurement(
                    time=start + timedelta(minutes=5 * i),
                    sensor_id=humidity.id,
                    grow_id=grow.id,
                    zone_id=zones["canopy"].id,
                    sensor_type_id="humidity",
                    value=60.0,
                    unit="percent",
                )
                for i in range(25)
            ),
        ]
    )
    await session.flush()

    engine = DerivedMetricsEngine(session, clock)
    written = await engine.recompute_history(grow.id, start, clock.now(), timedelta(minutes=30))
    await session.flush()

    assert written > 0
    rows = (
        await session.scalars(
            select(DerivedMetric).where(
                DerivedMetric.grow_id == grow.id, DerivedMetric.metric == "vpd"
            )
        )
    ).all()
    assert len(rows) >= 4


# ── Frist fuer den Stability Score (WP-230) ─────────────────────────────────────


async def _grow_mit_score(
    session: AsyncSession, clock: FrozenClock, number: int
) -> tuple[Grow, dict[str, Zone]]:
    """Ein Grow mit zehn Temperaturwerten im Zielbereich — Score 100 %."""
    grow, zones = await _setup(session, number)
    sensor = await _sensor(session, grow, zones["canopy"], "temperature", 25.0, clock)
    await _fill(session, grow, zones["canopy"], sensor, "temperature", [25.0] * 10, clock)
    return grow, zones


async def _zehn_werte_ausserhalb(
    session: AsyncSession, clock: FrozenClock, grow: Grow, zones: dict[str, Zone]
) -> None:
    """Zehn Werte ausserhalb des Bereichs — wer jetzt neu rechnet, kommt auf 50 %.

    Ueber einen **zweiten** Sensor, nicht ueber denselben: der Primaerschluessel von
    `measurement` ist `(time, sensor_id)`, und ein zweiter Schwung zu denselben
    Zeitpunkten am selben Sensor waere kein Test, sondern ein Schluesselkonflikt.
    """
    zweiter = await _sensor(session, grow, zones["canopy"], "temperature", 35.0, clock)
    await _fill(session, grow, zones["canopy"], zweiter, "temperature", [35.0] * 10, clock)


def _score(values: list[MetricValue]) -> float:
    return next(item.value for item in values if item.metric is Metric.STABILITY_TEMPERATURE)


async def test_stability_is_not_recomputed_within_the_ttl(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """Zweite Frage innerhalb der Frist bekommt dieselbe Antwort ohne neuen Lauf.

    Nachgewiesen ueber die Daten und nicht ueber einen Aufrufzaehler: nach dem ersten
    Aufruf kommen zehn Werte ausserhalb des Bereichs dazu. Wuerde neu gerechnet, fiele
    der Score auf 50 %; er bleibt bei 100 %.
    """
    grow, zones = await _grow_mit_score(session, clock, 230)
    engine = DerivedMetricsEngine(session, clock, stability_cache=StabilityCache(clock))
    assert _score(await engine.compute_stability(grow.id)) == pytest.approx(100.0)

    await _zehn_werte_ausserhalb(session, clock, grow, zones)
    clock.advance(STABILITY_TTL_S - 1.0)

    assert _score(await engine.compute_stability(grow.id)) == pytest.approx(100.0)


async def test_stability_is_recomputed_after_the_ttl(
    session: AsyncSession, clock: FrozenClock
) -> None:
    grow, zones = await _grow_mit_score(session, clock, 231)
    engine = DerivedMetricsEngine(session, clock, stability_cache=StabilityCache(clock))
    assert _score(await engine.compute_stability(grow.id)) == pytest.approx(100.0)

    await _zehn_werte_ausserhalb(session, clock, grow, zones)
    clock.advance(STABILITY_TTL_S + 1.0)

    assert _score(await engine.compute_stability(grow.id)) == pytest.approx(50.0)


async def test_stability_without_a_cache_always_recomputes(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """Die Vorgabe bleibt „jedes Mal rechnen" — fuer Tests und einmalige Auswertungen."""
    grow, zones = await _grow_mit_score(session, clock, 232)
    engine = DerivedMetricsEngine(session, clock)
    assert _score(await engine.compute_stability(grow.id)) == pytest.approx(100.0)

    await _zehn_werte_ausserhalb(session, clock, grow, zones)

    assert _score(await engine.compute_stability(grow.id)) == pytest.approx(50.0)


async def test_a_different_window_does_not_read_the_stored_answer(
    session: AsyncSession, clock: FrozenClock
) -> None:
    """Der Schluessel traegt das Fenster — sonst bekaeme eine Stunde die 24-Stunden-Zahl."""
    grow, zones = await _grow_mit_score(session, clock, 233)
    engine = DerivedMetricsEngine(session, clock, stability_cache=StabilityCache(clock))
    assert _score(await engine.compute_stability(grow.id)) == pytest.approx(100.0)

    await _zehn_werte_ausserhalb(session, clock, grow, zones)

    assert _score(
        await engine.compute_stability(grow.id, window=timedelta(hours=1))
    ) == pytest.approx(50.0)
