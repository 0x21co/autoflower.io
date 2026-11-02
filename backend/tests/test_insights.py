"""Insights (Spec §29, §55, WP-020a).

Zwei Muster aus §29, und die Tests prüfen vor allem, **wann kein Insight entsteht**. Das ist
bei einer Anomalieerkennung die schwierigere Hälfte: eine, die immer etwas findet, ist
nutzlos, und eine, die aus drei Messwerten schliesst, ist gefährlich.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from ai.insights import (
    DEVIATION_SIGMA,
    MIN_BASELINE_SAMPLES,
    MIN_GROWTH_SAMPLES,
    Insight,
    InsightKind,
    Observation,
    _merge_multivariate,
    analyse,
    baseline_of,
    detect_energy_drift,
    detect_growth_decline,
    detect_ineffective_actions,
    detect_rate_anomalies,
    detect_sensor_disagreement,
    record,
    resolve_missing,
)
from grow.models import Grow, Zone
from sensors.models import DerivedMetric, Measurement, Sensor
from tests.conftest import ensure_sensor_types

NOW = datetime(2026, 8, 20, 12, tzinfo=UTC)


async def make_grow(session: AsyncSession, number: int = 900) -> Grow:
    await ensure_sensor_types(session)
    grow = Grow(number=number, name="Insights", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    return grow


async def add_sensor(
    session: AsyncSession,
    grow: Grow,
    name: str,
    *,
    quantity: str = "humidity",
    zone_id: str | None = None,
) -> Sensor:
    sensor = Sensor(
        grow_id=grow.id,
        zone_id=zone_id,
        sensor_type_id=quantity,
        name=name,
        external_key=f"{grow.number}-{name}",
    )
    session.add(sensor)
    await session.flush()
    return sensor


async def add_series(
    session: AsyncSession,
    sensor: Sensor,
    grow: Grow,
    values: list[float],
    *,
    start: datetime,
    step: timedelta,
    unit: str = "percent",
) -> None:
    for index, value in enumerate(values):
        session.add(
            Measurement(
                time=start + step * index,
                sensor_id=sensor.id,
                grow_id=grow.id,
                zone_id=sensor.zone_id,
                sensor_type_id=sensor.sensor_type_id,
                unit=unit,
                value=value,
                quality=1.0,
            )
        )
    await session.flush()


async def add_growth_series(
    session: AsyncSession,
    grow: Grow,
    values: list[float],
    *,
    start: datetime,
    step: timedelta,
    zone_id: str = "zelt-1",
) -> None:
    """Eine `growth_rate`-Zeitreihe (WP-237) direkt in `derived_metric` — kein Bild, keine
    Kamera nötig, `detect_growth_decline` liest die Zeilen unabhängig von ihrer Quelle."""
    for index, value in enumerate(values):
        session.add(
            DerivedMetric(
                time=start + step * index,
                grow_id=grow.id,
                zone_id=zone_id,
                metric="growth_rate",
                value=value,
                unit="percent_per_day",
            )
        )
    await session.flush()


# ── Robuste Statistik ─────────────────────────────────────────────────────────


def test_the_minimum_belongs_to_the_caller_not_to_the_calculation() -> None:
    """**Am eigenen Code gefunden (WP-021b).**

    Die Untergrenze von 30 Werten passt zu Stundenmitteln. Eine Auswertung mit selteneren
    Werten (z. B. einem pro Tag) rechnet in einer anderen Grössenordnung — dort wären 30
    ein Monat Wartezeit, und sie bekäme still `None`, weil wenige Werte gegen eine Schwelle
    liefen, die für etwas anderes gedacht war. Die Rechnung ist dieselbe, die Bedeutung der
    Werte nicht.
    """
    fuenf = [8.0, 9.0, 8.5, 9.5, 8.0]
    assert baseline_of(fuenf) is None, "mit der Vorgabe für Messreihen zu wenig"

    aus_fuenf = baseline_of(fuenf, minimum=3)
    assert aus_fuenf is not None
    assert aus_fuenf.median == pytest.approx(8.5)
    assert aus_fuenf.samples == 5


def test_a_single_spike_does_not_define_normal() -> None:
    """**Der Grund für Median und MAD.**

    Mit Mittelwert und Standardabweichung hebt eine einzige Stunde mit einem Ausreisser die
    Schwelle so weit, dass der nächste nicht mehr auffällt — und genau die Ausreisser sind
    das, was gesucht wird.
    """
    ruhig = [1.0] * 40
    mit_spitze = [*ruhig, 50.0]

    ohne = baseline_of(ruhig)
    mit = baseline_of(mit_spitze)
    assert ohne is not None and mit is not None
    assert mit.median == pytest.approx(ohne.median), "der Median bleibt bei 1.0"
    assert mit.sigma == pytest.approx(ohne.sigma), "und die robuste Streuung auch"


def test_too_few_values_mean_no_baseline() -> None:
    """`None` heisst „ich weiss nicht, was normal ist" — die richtige Antwort, nicht die
    vorsichtige."""
    assert baseline_of([1.0] * (MIN_BASELINE_SAMPLES - 1)) is None
    assert baseline_of([1.0] * MIN_BASELINE_SAMPLES) is not None


def test_a_history_without_spread_uses_a_factor_instead_of_sigma() -> None:
    """**Beim Testschreiben gefunden.**

    Zeigt die Vorgeschichte keine Streuung, gibt es keine Sigma-Aussage. Mein erster Entwurf
    setzte einen kleinen Boden auf die Streuung — und eine künstlich ruhige Reihe löste
    damit einen Insight aus. Jetzt gilt eine Faktor-Regel: mindestens dreifach.
    """
    baseline = baseline_of([2.0] * 40)
    assert baseline is not None
    assert baseline.mad == 0.0
    assert baseline.sigma == 0.0

    assert baseline.is_unusual(4.0) is False, "das Doppelte ist noch kein Befund"
    assert baseline.is_unusual(6.0) is True, "das Dreifache schon"
    assert baseline.is_unusual(-6.0) is True, "die Richtung spielt keine Rolle"


def test_a_history_without_any_movement_says_nothing() -> None:
    """**Der Fall, in dem Schweigen die richtige Antwort ist.**

    Eine Vorgeschichte ohne jede Bewegung sagt nicht, was eine ungewöhnliche Bewegung
    wäre: „ein Sensor stand still" und „die Umgebung war stabil" sind von hier nicht zu
    unterscheiden. Aus einer solchen Reihe zu schliessen wäre geraten.
    """
    baseline = baseline_of([0.0] * 40)
    assert baseline is not None
    assert baseline.is_unusual(5.0) is False


def test_with_spread_the_sigma_rule_applies() -> None:
    baseline = baseline_of([1.0, 2.0] * 20)
    assert baseline is not None
    assert baseline.mad > 0.0
    assert baseline.is_unusual(1.5) is False
    assert baseline.is_unusual(20.0) is True


# ── Detektor: Änderungsrate ──────────────────────────────────────────────────


async def test_a_sudden_change_is_found(session: AsyncSession) -> None:
    """„RH steigt schneller als normal" (§29).

    Eine Woche ruhige Stundenwerte, dann ein Sprung. **Kein Refresh eines Aggregats
    nötig:** der Detektor bildet die Stundenmittel selbst aus den Rohdaten — sonst hätte
    er eine Vorgeschichte mit Löchern, sobald jemand Daten nachträgt.
    """
    grow = await make_grow(session, 901)
    sensor = await add_sensor(session, grow, "Canopy")
    start = NOW - timedelta(days=7)
    ruhig = [55.0 + (index % 2) * 0.2 for index in range(160)]
    await add_series(session, sensor, grow, ruhig, start=start, step=timedelta(hours=1))
    # Der Sprung in der letzten Stunde.
    await add_series(
        session,
        sensor,
        grow,
        [75.0],
        start=start + timedelta(hours=160),
        step=timedelta(hours=1),
    )

    now = start + timedelta(hours=161)
    found = await detect_rate_anomalies(session, grow_id=grow.id, now=now)

    assert len(found) == 1, found
    observation = found[0]
    assert observation.kind is InsightKind.RATE
    assert observation.subject == "humidity"
    assert "schnell" in observation.message
    assert observation.evidence["current_per_30min"] > 0
    assert observation.evidence["threshold_sigma"] == DEVIATION_SIGMA
    assert observation.evidence["baseline_samples"] >= MIN_BASELINE_SAMPLES


async def test_a_quiet_grow_produces_nothing(session: AsyncSession) -> None:
    """**Die schwierigere Hälfte.** Eine Erkennung, die immer etwas findet, ist nutzlos."""
    grow = await make_grow(session, 902)
    sensor = await add_sensor(session, grow, "Canopy")
    start = NOW - timedelta(days=7)
    await add_series(
        session,
        sensor,
        grow,
        [55.0 + (index % 3) * 0.1 for index in range(160)],
        start=start,
        step=timedelta(hours=1),
    )

    found = await detect_rate_anomalies(session, grow_id=grow.id, now=start + timedelta(hours=161))
    assert found == []


async def test_without_history_there_is_no_judgement(session: AsyncSession) -> None:
    """Aus drei Messwerten zu schliessen wäre gefährlich — dann lieber nichts."""
    grow = await make_grow(session, 903)
    sensor = await add_sensor(session, grow, "Canopy")
    await add_series(
        session,
        sensor,
        grow,
        [55.0, 60.0, 75.0],
        start=NOW - timedelta(hours=3),
        step=timedelta(hours=1),
    )

    assert await detect_rate_anomalies(session, grow_id=grow.id, now=NOW) == []


# ── Detektor: sinkendes Wachstum (WP-242) ─────────────────────────────────────


async def test_declining_growth_is_found(session: AsyncSession) -> None:
    """Das Beispiel aus dem Hardwareplan §16: das Wachstum fällt gegenüber dem Üblichen."""
    grow = await make_grow(session, 940)
    start = NOW - timedelta(days=20)
    ueblich = [5.0 + (index % 2) * 0.1 for index in range(19)]
    await add_growth_series(session, grow, ueblich, start=start, step=timedelta(days=1))
    # Der Einbruch am letzten Tag.
    await add_growth_series(
        session, grow, [0.2], start=start + timedelta(days=19), step=timedelta(days=1)
    )

    found = await detect_growth_decline(session, grow_id=grow.id, now=start + timedelta(days=19))
    assert len(found) == 1
    observation = found[0]
    assert observation.kind is InsightKind.GROWTH_DECLINE
    assert observation.subject == "growth_rate"
    assert "unter dem für diesen Grow üblichen Wert" in observation.message
    assert observation.evidence["current"] == pytest.approx(0.2)
    assert observation.evidence["baseline_samples"] >= MIN_GROWTH_SAMPLES


async def test_steady_growth_produces_nothing(session: AsyncSession) -> None:
    grow = await make_grow(session, 941)
    start = NOW - timedelta(days=20)
    await add_growth_series(
        session,
        grow,
        [5.0 + (index % 2) * 0.1 for index in range(20)],
        start=start,
        step=timedelta(days=1),
    )

    found = await detect_growth_decline(session, grow_id=grow.id, now=start + timedelta(days=19))
    assert found == []


async def test_faster_growth_than_usual_is_not_a_finding(session: AsyncSession) -> None:
    """Schnelleres Wachstum als sonst ist kein Befund — nur ein Absinken zählt (anders als
    bei `detect_rate_anomalies`, das beide Richtungen meldet)."""
    grow = await make_grow(session, 942)
    start = NOW - timedelta(days=20)
    await add_growth_series(
        session,
        grow,
        [5.0 + (index % 2) * 0.1 for index in range(19)],
        start=start,
        step=timedelta(days=1),
    )
    await add_growth_series(
        session, grow, [12.0], start=start + timedelta(days=19), step=timedelta(days=1)
    )

    found = await detect_growth_decline(session, grow_id=grow.id, now=start + timedelta(days=19))
    assert found == []


async def test_without_growth_history_there_is_no_judgement(session: AsyncSession) -> None:
    grow = await make_grow(session, 943)
    await add_growth_series(
        session, grow, [5.0, 5.1, 4.9], start=NOW - timedelta(days=3), step=timedelta(days=1)
    )

    assert await detect_growth_decline(session, grow_id=grow.id, now=NOW) == []


async def test_a_grow_without_reliable_growth_makes_no_claim(session: AsyncSession) -> None:
    """Median 0 (oder darunter) heisst: schon die Vorgeschichte zeigt kein verlässliches
    Wachstum — ein weiterer niedriger Wert ist dann keine neue Aussage."""
    grow = await make_grow(session, 944)
    start = NOW - timedelta(days=20)
    await add_growth_series(session, grow, [0.0] * 19, start=start, step=timedelta(days=1))
    await add_growth_series(
        session, grow, [-1.0], start=start + timedelta(days=19), step=timedelta(days=1)
    )

    found = await detect_growth_decline(session, grow_id=grow.id, now=start + timedelta(days=19))
    assert found == []


# ── Zusammenführung gleichzeitiger Befunde (WP-242, PI-05) ────────────────────


def _obs(kind: InsightKind, subject: str, message: str = "x") -> Observation:
    return Observation(kind=kind, subject=subject, message=message, evidence={})


def test_simultaneous_findings_in_two_domains_become_one_joint_finding() -> None:
    """Das Beispiel aus dem Produktkonzept, PI-05: gleichzeitig sinkendes Wachstum und
    sinkender Wasserverbrauch ergeben einen gemeinsamen statt zweier unverbundener
    Alarme."""
    growth = _obs(InsightKind.GROWTH_DECLINE, "growth_rate", "Wachstumsrate sinkt.")
    water = _obs(InsightKind.RATE, "water_usage", "Wasserverbrauch fällt ungewöhnlich schnell.")

    merged = _merge_multivariate([growth, water])

    assert len(merged) == 1
    joint = merged[0]
    assert joint.kind is InsightKind.JOINT_FINDING
    assert joint.subject == "growth_rate+water_usage"
    assert "Wachstumsrate sinkt." in joint.message
    assert "Wasserverbrauch fällt ungewöhnlich schnell." in joint.message
    assert joint.evidence["domains"] == ["Wachstum", "Wasser"]
    assert {component["subject"] for component in joint.evidence["components"]} == {
        "growth_rate",
        "water_usage",
    }


def test_a_single_domain_finding_is_not_merged() -> None:
    """Nur ein Bereich fällt auf — kein gemeinsamer Befund, nur eine einzelne
    Beobachtung."""
    humidity = _obs(InsightKind.RATE, "humidity")
    temperature = _obs(InsightKind.RATE, "temperature")

    merged = _merge_multivariate([humidity, temperature])

    assert merged == [humidity, temperature]


def test_device_related_kinds_are_never_merged() -> None:
    """Akzeptanz #4: eine unbekannte Geräteaktion darf nie als Ursache erscheinen — darum
    bleiben Wirkungs- und Energiebefunde von der Zusammenführung ausgeschlossen, selbst
    wenn sie gleichzeitig mit zwei anderen Bereichen auftreten."""
    growth = _obs(InsightKind.GROWTH_DECLINE, "growth_rate")
    water = _obs(InsightKind.RATE, "water_usage")
    no_effect = _obs(InsightKind.NO_EFFECT, "exhaust-1")

    merged = _merge_multivariate([growth, water, no_effect])

    assert no_effect in merged
    assert len(merged) == 2  # der Geräte-Befund plus der gemeinsame Umweltbefund
    joint = next(observation for observation in merged if observation is not no_effect)
    assert joint.kind is InsightKind.JOINT_FINDING


def test_a_quantity_without_a_known_domain_is_not_merged() -> None:
    """Ein Sensor-Typ ausserhalb von `QUANTITY_DOMAINS` (z. B. ein Plugin-Typ, Spec §7)
    bleibt unklassifiziert — lieber ein einzelner Alarm als eine erfundene Zuordnung."""
    growth = _obs(InsightKind.GROWTH_DECLINE, "growth_rate")
    unknown = _obs(InsightKind.RATE, "ph")

    merged = _merge_multivariate([growth, unknown])

    assert merged == [unknown, growth]


def test_the_joint_message_makes_no_causal_claim() -> None:
    growth = _obs(InsightKind.GROWTH_DECLINE, "growth_rate")
    water = _obs(InsightKind.RATE, "water_usage")

    joint = _merge_multivariate([growth, water])[0]

    assert "Ursache" in joint.message and "nicht belegt" in joint.message


async def test_analyse_produces_one_joint_finding_not_two_alarms(
    committed_session: AsyncSession,
) -> None:
    """Ende-zu-Ende, dieselbe Behauptung wie oben, jetzt über `analyse()`: ein Testverlauf
    mit gleichzeitig sinkendem Wachstum und sinkender Substratfeuchte (Wasserhaushalt)
    erzeugt einen gemeinsamen Befund statt mehrerer unverbundener Alarme (Akzeptanz #1)."""
    grow = await make_grow(committed_session, 945)
    now = NOW
    growth_start = now - timedelta(days=19)
    await add_growth_series(
        committed_session,
        grow,
        [5.0 + (index % 2) * 0.1 for index in range(19)],
        start=growth_start,
        step=timedelta(days=1),
    )
    await add_growth_series(committed_session, grow, [0.2], start=now, step=timedelta(days=1))

    substrate_sensor = await add_sensor(
        committed_session, grow, "Substrat", quantity="substrate_moisture"
    )
    hourly_start = now - timedelta(hours=160)
    ruhig = [55.0 + (index % 2) * 0.1 for index in range(159)]
    await add_series(
        committed_session,
        substrate_sensor,
        grow,
        ruhig,
        start=hourly_start,
        step=timedelta(hours=1),
        unit="percent",
    )
    await add_series(
        committed_session,
        substrate_sensor,
        grow,
        [15.0],
        start=now,
        step=timedelta(hours=1),
        unit="percent",
    )
    await committed_session.commit()

    found = await analyse(committed_session, grow_id=grow.id, now=now)
    await committed_session.commit()

    assert len(found) == 1, [item.kind for item in found]
    assert found[0].kind is InsightKind.JOINT_FINDING


# ── Detektor: Sensoren, die auseinanderlaufen ─────────────────────────────────


async def test_two_sensors_that_disagree_are_found(committed_session: AsyncSession) -> None:
    """„Sensor A weicht ungewöhnlich stark von Sensor B ab" (§29)."""
    grow = await make_grow(committed_session, 904)
    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    committed_session.add(zone)
    await committed_session.flush()

    first = await add_sensor(committed_session, grow, "Fühler A", zone_id=zone.id)
    second = await add_sensor(committed_session, grow, "Fühler B", zone_id=zone.id)
    start = NOW - timedelta(minutes=30)
    await add_series(
        committed_session, first, grow, [55.0] * 10, start=start, step=timedelta(minutes=2)
    )
    await add_series(
        committed_session, second, grow, [75.0] * 10, start=start, step=timedelta(minutes=2)
    )
    await committed_session.commit()

    found = await detect_sensor_disagreement(committed_session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    observation = found[0]
    assert observation.kind is InsightKind.SENSOR_DISAGREEMENT
    assert "Fühler A" in observation.message
    assert "Fühler B" in observation.message
    assert "derselben Zone" in observation.message
    assert observation.evidence["difference"] == pytest.approx(20.0)


async def test_sensors_in_different_zones_are_named_not_hidden(
    committed_session: AsyncSession,
) -> None:
    """Zwei Fühler in Canopy und Root Zone *sollen* verschieden messen (§22).

    Der Insight sagt das, statt es wegzurechnen. Sie automatisch herauszunehmen hiesse, den
    häufigsten echten Fund zu verstecken — zwei Fühler in **derselben** Zone, von denen
    einer driftet.
    """
    grow = await make_grow(committed_session, 905)
    canopy = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    root = Zone(grow_id=grow.id, key="root", name="Root Zone")
    committed_session.add_all([canopy, root])
    await committed_session.flush()

    first = await add_sensor(committed_session, grow, "Oben", zone_id=canopy.id)
    second = await add_sensor(committed_session, grow, "Unten", zone_id=root.id)
    start = NOW - timedelta(minutes=30)
    await add_series(
        committed_session, first, grow, [50.0] * 8, start=start, step=timedelta(minutes=2)
    )
    await add_series(
        committed_session, second, grow, [80.0] * 8, start=start, step=timedelta(minutes=2)
    )
    await committed_session.commit()

    found = await detect_sensor_disagreement(committed_session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    assert "verschiedenen Zonen" in found[0].message
    assert "gewollt" in found[0].message


async def test_a_small_difference_is_not_a_finding(committed_session: AsyncSession) -> None:
    """Zwei Fühler weichen immer etwas ab. Die Schwelle ist ein Zehntel des Messbereichs."""
    grow = await make_grow(committed_session, 906)
    first = await add_sensor(committed_session, grow, "A")
    second = await add_sensor(committed_session, grow, "B")
    start = NOW - timedelta(minutes=30)
    await add_series(
        committed_session, first, grow, [55.0] * 8, start=start, step=timedelta(minutes=2)
    )
    await add_series(
        committed_session, second, grow, [57.0] * 8, start=start, step=timedelta(minutes=2)
    )
    await committed_session.commit()

    assert await detect_sensor_disagreement(committed_session, grow_id=grow.id, now=NOW) == []


async def test_a_single_sensor_cannot_disagree(committed_session: AsyncSession) -> None:
    grow = await make_grow(committed_session, 907)
    sensor = await add_sensor(committed_session, grow, "Allein")
    await add_series(
        committed_session,
        sensor,
        grow,
        [55.0] * 8,
        start=NOW - timedelta(minutes=30),
        step=timedelta(minutes=2),
    )
    await committed_session.commit()

    assert await detect_sensor_disagreement(committed_session, grow_id=grow.id, now=NOW) == []


async def test_too_few_samples_mean_no_comparison(committed_session: AsyncSession) -> None:
    """Ein Insight aus zwei Messwerten wäre eine Behauptung über einen Sensor, die auf
    einem Wackelkontakt beruhen kann."""
    grow = await make_grow(committed_session, 908)
    first = await add_sensor(committed_session, grow, "A")
    second = await add_sensor(committed_session, grow, "B")
    start = NOW - timedelta(minutes=10)
    await add_series(
        committed_session, first, grow, [55.0, 55.0], start=start, step=timedelta(minutes=2)
    )
    await add_series(
        committed_session, second, grow, [85.0, 85.0], start=start, step=timedelta(minutes=2)
    )
    await committed_session.commit()

    assert await detect_sensor_disagreement(committed_session, grow_id=grow.id, now=NOW) == []


# ── Entprellung ───────────────────────────────────────────────────────────────


async def test_a_lasting_condition_is_one_insight(session: AsyncSession) -> None:
    """**Die Lehre aus WP-042**, diesmal von Anfang an: dort waren es 7.800 gleiche
    Audit-Zeilen an einem Tag."""
    grow = await make_grow(session, 909)
    observation = Observation(
        kind=InsightKind.RATE,
        subject="humidity",
        message="steigt schnell",
        evidence={"current_per_30min": 4.0},
    )

    first = await record(session, grow_id=grow.id, observation=observation, now=NOW)
    for step in range(1, 5):
        again = await record(
            session,
            grow_id=grow.id,
            observation=Observation(
                kind=observation.kind,
                subject=observation.subject,
                message="steigt weiter",
                evidence={"current_per_30min": 4.0 + step},
            ),
            now=NOW + timedelta(minutes=5 * step),
        )
        assert again.id == first.id

    assert first.occurrences == 5
    assert first.first_seen_at == NOW, "seit wann ist die halbe Information"
    assert first.last_seen_at == NOW + timedelta(minutes=20)
    assert first.message == "steigt weiter", "der Text traegt aktuelle Zahlen"
    assert first.evidence["current_per_30min"] == 8.0


async def test_two_subjects_are_two_insights(session: AsyncSession) -> None:
    """„RH steigt schnell" und „CO2 steigt schnell" sind zwei Beobachtungen."""
    grow = await make_grow(session, 910)
    for subject in ("humidity", "co2"):
        await record(
            session,
            grow_id=grow.id,
            observation=Observation(
                kind=InsightKind.RATE, subject=subject, message="x", evidence={}
            ),
            now=NOW,
        )

    from sqlalchemy import func, select

    total = await session.scalar(
        select(func.count()).select_from(Insight).where(Insight.grow_id == grow.id)
    )
    assert total == 2


async def test_what_stops_is_closed_not_deleted(session: AsyncSession) -> None:
    """Dass etwas aufgefallen ist, bleibt Teil der Geschichte des Grows (§41)."""
    grow = await make_grow(session, 911)
    insight = await record(
        session,
        grow_id=grow.id,
        observation=Observation(
            kind=InsightKind.RATE, subject="humidity", message="x", evidence={}
        ),
        now=NOW,
    )

    closed = await resolve_missing(
        session,
        grow_id=grow.id,
        seen=set(),
        kinds={InsightKind.RATE},
        now=NOW + timedelta(hours=1),
    )
    assert closed == 1
    assert insight.resolved_at == NOW + timedelta(hours=1)


async def test_a_run_only_closes_what_it_checked(session: AsyncSession) -> None:
    """Sonst wären die Beobachtungen aus WP-020b nach dem ersten Zyklus „vorbei", ohne dass
    jemand nachgesehen hat."""
    grow = await make_grow(session, 912)
    energy = await record(
        session,
        grow_id=grow.id,
        observation=Observation(
            kind=InsightKind.ENERGY_DRIFT, subject="exhaust", message="x", evidence={}
        ),
        now=NOW,
    )

    await resolve_missing(session, grow_id=grow.id, seen=set(), kinds={InsightKind.RATE}, now=NOW)
    assert energy.resolved_at is None, "eine Art, die nicht geprüft wurde, bleibt offen"


# ── Endpunkte ─────────────────────────────────────────────────────────────────


# ── Feedback (WP-244, Produktkonzept PI-07) ─────────────────────────────────────


async def test_a_new_insight_carries_the_engine_version_and_no_feedback(
    committed_session: AsyncSession,
) -> None:
    grow = await make_grow(committed_session, 991)
    insight = await record(
        committed_session,
        grow_id=grow.id,
        observation=Observation(
            kind=InsightKind.RATE, subject="humidity", message="m", evidence={}
        ),
        now=NOW,
    )
    assert insight.engine_version == "insights_v1"
    assert insight.feedback_helpful is None
    assert insight.feedback_at is None


# ── Detektor: Aktionen ohne Wirkung (WP-020b) ─────────────────────────────────


async def add_device(session: AsyncSession, grow: Grow, device_id: str) -> None:
    """Legt ein Gerät an, falls es noch nicht da ist.

    Gebraucht, weil die Meldung den **Anzeigenamen** nennt und nicht die Kennung: „Abluft
    Zelt A schaltet, ohne dass sich etwas ändert" statt „exhaust-zelt-a schaltet …".
    """
    from devices.models import Device

    if await session.get(Device, device_id) is None:
        session.add(
            Device(
                id=device_id,
                grow_id=grow.id,
                name=f"Abluft {device_id}",
                type="exhaust",
                driver_type="simulation",
                rated_power_w=80.0,
            )
        )
        await session.flush()


async def add_audit(
    session: AsyncSession,
    grow: Grow,
    device_id: str,
    effectiveness: str | None,
    *,
    when: datetime,
    rule: str | None = "humidity-control",
    device: bool = True,
) -> None:
    from automation.models import ActionOutcome, ActorType, AuditEntry, SubjectType

    if device:
        await add_device(session, grow, device_id)
    session.add(
        AuditEntry(
            grow_id=grow.id,
            occurred_at=when,
            actor_type=ActorType.AUTOMATION,
            subject_type=SubjectType.DEVICE,
            subject_id=device_id,
            action="actuate",
            outcome=ActionOutcome.APPLIED,
            reason="Test",
            automation_name=rule,
            effectiveness=effectiveness,
        )
    )
    await session.flush()


async def test_a_device_that_changes_nothing_is_found(session: AsyncSession) -> None:
    """„Temperatur reagiert trotz höherer Lüfterleistung nicht" (§29).

    Die Bewertung selbst kommt aus der Wirkungsmessung (§51, WP-013) — hier wird nur
    gezählt. Zwei Wege zu derselben Aussage wären zwei Wahrheiten.
    """
    grow = await make_grow(session, 920)
    for index in range(5):
        await add_audit(
            session, grow, "exhaust-main", "none", when=NOW - timedelta(hours=index + 1)
        )

    found = await detect_ineffective_actions(session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    observation = found[0]
    assert observation.kind is InsightKind.NO_EFFECT
    assert observation.subject == "exhaust-main"
    assert observation.message.startswith("Abluft "), observation.message
    assert "ohne dass sich etwas ändert" in observation.message
    assert observation.evidence["without_effect"] == 5
    assert observation.evidence["rules"] == ["humidity-control"]


async def test_an_action_on_a_deleted_device_keeps_its_id(session: AsyncSession) -> None:
    """Das Audit Log überlebt das Gerät (§56).

    Für einen Eintrag, dessen Gerät gelöscht ist, gibt es keinen Anzeigenamen mehr — dann
    steht die Kennung da. Das ist besser als keine Meldung: der Befund gilt trotzdem.
    """
    grow = await make_grow(session, 932)
    for index in range(5):
        await add_audit(
            session,
            grow,
            "exhaust-gone",
            "none",
            when=NOW - timedelta(hours=index + 1),
            device=False,
        )

    found = await detect_ineffective_actions(session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    assert found[0].message.startswith("exhaust-gone schaltet")


async def test_a_counterproductive_action_is_named_separately(
    session: AsyncSession,
) -> None:
    """**Der interessanteste Fall.** Die Größe ging in die falsche Richtung: entweder ist
    die Regel falsch gedacht, oder etwas wirkt stärker dagegen. Ihn unter „ohne Wirkung" zu
    verstecken wäre die schlechtere Meldung.
    """
    grow = await make_grow(session, 921)
    for index in range(4):
        await add_audit(
            session,
            grow,
            "heater-main",
            "counterproductive",
            when=NOW - timedelta(hours=index + 1),
        )

    found = await detect_ineffective_actions(session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    assert "falsche Richtung" in found[0].message
    # **Klartext, kein Markdown.** Die Meldung geht unverändert auf einen Bildschirm; `**`
    # erscheint dort als Sternchen. Im Bild aufgefallen (WP-023a), nachdem es hier eine
    # Session lang drin stand.
    assert "**" not in found[0].message
    assert found[0].evidence["counterproductive"] == 4


async def test_a_few_actions_are_not_a_verdict(session: AsyncSession) -> None:
    """Eine einzelne Aktion ohne Wirkung ist normal: die Tür stand offen, ein Fenster war
    auf, der Sensor hing."""
    grow = await make_grow(session, 922)
    for index in range(3):
        await add_audit(
            session, grow, "exhaust-main", "none", when=NOW - timedelta(hours=index + 1)
        )

    assert await detect_ineffective_actions(session, grow_id=grow.id, now=NOW) == []


async def test_a_device_that_mostly_works_is_not_reported(session: AsyncSession) -> None:
    """Eine Regel, die in einem Viertel der Fälle nichts bewirkt, kann richtig sein — die
    Umgebung ändert sich."""
    grow = await make_grow(session, 923)
    for index, value in enumerate(["high", "high", "medium", "none"]):
        await add_audit(session, grow, "exhaust-main", value, when=NOW - timedelta(hours=index + 1))

    assert await detect_ineffective_actions(session, grow_id=grow.id, now=NOW) == []


async def test_unjudged_actions_do_not_count(session: AsyncSession) -> None:
    """Eine Aktion, deren Wirkung noch nicht gemessen ist (`effectiveness = NULL`), ist
    keine Aussage — das Bewertungsfenster läuft noch."""
    grow = await make_grow(session, 924)
    for index in range(6):
        await add_audit(session, grow, "exhaust-main", None, when=NOW - timedelta(hours=index + 1))

    assert await detect_ineffective_actions(session, grow_id=grow.id, now=NOW) == []


# ── Detektor: Energieverbrauch driftet (WP-020b) ──────────────────────────────


async def add_energy(
    session: AsyncSession,
    grow: Grow,
    device_id: str,
    *,
    wh_per_day: float,
    days: range,
    estimated: bool = False,
) -> None:
    from devices.models import DeviceOutput

    await add_device(session, grow, device_id)

    for day in days:
        session.add(
            DeviceOutput(
                time=NOW - timedelta(days=day, hours=1),
                device_id=device_id,
                grow_id=grow.id,
                power=True,
                output=100.0,
                power_w=80.0,
                energy_wh=wh_per_day,
                energy_estimated=estimated,
                on_seconds=3600.0,
            )
        )
    await session.flush()


async def test_a_rising_consumption_is_found(session: AsyncSession) -> None:
    """„Energieverbrauch der Abluft seit drei Tagen erhöht" (§29)."""
    grow = await make_grow(session, 925)
    await add_energy(session, grow, "exhaust-drift", wh_per_day=1000.0, days=range(3, 17))
    await add_energy(session, grow, "exhaust-drift", wh_per_day=2000.0, days=range(0, 3))

    found = await detect_energy_drift(session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    observation = found[0]
    assert observation.kind is InsightKind.ENERGY_DRIFT
    assert observation.evidence["factor"] == pytest.approx(2.0, abs=0.1)
    assert observation.evidence["recent_days"] == 3
    assert "seit 3 Tagen mehr" in observation.message


async def test_a_steady_consumption_is_not_a_finding(session: AsyncSession) -> None:
    grow = await make_grow(session, 926)
    await add_energy(session, grow, "exhaust-steady", wh_per_day=1000.0, days=range(0, 17))

    assert await detect_energy_drift(session, grow_id=grow.id, now=NOW) == []


async def test_a_small_increase_is_weather_not_a_finding(session: AsyncSession) -> None:
    """Zwanzig Prozent mehr ist eine warme Woche, kein Defekt. Die Schwelle liegt bei 30 %."""
    grow = await make_grow(session, 927)
    await add_energy(session, grow, "exhaust-warm", wh_per_day=1000.0, days=range(3, 17))
    await add_energy(session, grow, "exhaust-warm", wh_per_day=1200.0, days=range(0, 3))

    assert await detect_energy_drift(session, grow_id=grow.id, now=NOW) == []


async def test_tiny_amounts_do_not_produce_findings(session: AsyncSession) -> None:
    """Von 0,01 auf 0,02 kWh ist eine Verdoppelung und keine Nachricht."""
    grow = await make_grow(session, 928)
    await add_energy(session, grow, "pump-tiny", wh_per_day=10.0, days=range(3, 17))
    await add_energy(session, grow, "pump-tiny", wh_per_day=30.0, days=range(0, 3))

    assert await detect_energy_drift(session, grow_id=grow.id, now=NOW) == []


async def test_estimated_energy_is_named_as_runtime(session: AsyncSession) -> None:
    """Bei einem Gerät ohne Leistungsmessung folgt der Verbrauch der Laufzeit — dann sagt
    der Insight genau das, was er messen kann."""
    grow = await make_grow(session, 929)
    await add_energy(
        session, grow, "exhaust-est", wh_per_day=1000.0, days=range(3, 17), estimated=True
    )
    await add_energy(
        session, grow, "exhaust-est", wh_per_day=2000.0, days=range(0, 3), estimated=True
    )

    found = await detect_energy_drift(session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    assert "Laufzeit" in found[0].message
    assert found[0].evidence["estimated"] is True


async def test_a_phase_change_in_the_window_is_named(session: AsyncSession) -> None:
    """**Der Punkt, den der Workplan vorab benannt hat.**

    Ein Insight, der nach einem Phasenwechsel anschlägt, weil die Ziele sich geändert
    haben, wäre Rauschen — und zwar Rauschen, das wie ein Befund aussieht. Herausgerechnet
    wird es nicht (dann wäre nach jedem Wechsel zwei Wochen Stille), sondern **gesagt**.
    """
    from grow.models import GrowPhase

    grow = await make_grow(session, 930)
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=1,
            started_at=NOW - timedelta(days=5),
            targets={"temperature": {"min": 20.0, "max": 26.0}},
        )
    )
    await session.flush()
    await add_energy(session, grow, "exhaust-phase", wh_per_day=1000.0, days=range(3, 17))
    await add_energy(session, grow, "exhaust-phase", wh_per_day=2000.0, days=range(0, 3))

    found = await detect_energy_drift(session, grow_id=grow.id, now=NOW)
    assert len(found) == 1
    assert "Phase" in found[0].message
    assert found[0].evidence["phase_changed"] is True


async def test_all_kinds_are_closed_by_a_run(session: AsyncSession) -> None:
    """**Ein Lauf darf nur schliessen, was er geprüft hat** — und ein Lauf prüft jede
    Art, die es gibt (seit WP-020b vier, seit WP-242 sechs). Fehlt eine in
    `CHECKED_KINDS`, bleiben ihre Beobachtungen ewig offen.
    """
    from ai.insights import CHECKED_KINDS

    assert set(InsightKind) == CHECKED_KINDS, "eine neue Art muss eingetragen werden"

    grow = await make_grow(session, 931)
    for kind in InsightKind:
        await record(
            session,
            grow_id=grow.id,
            observation=Observation(kind=kind, subject="x", message="y", evidence={}),
            now=NOW,
        )

    closed = await resolve_missing(
        session, grow_id=grow.id, seen=set(), kinds=CHECKED_KINDS, now=NOW + timedelta(hours=1)
    )
    assert closed == len(InsightKind)
