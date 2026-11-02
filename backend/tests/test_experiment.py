"""Experiment-Framework (Spec §43, WP-030c).

Vier Fälle, und jeder hat einen eigenen Satz in der Antwort:

1. Ein Wert fehlt → **keine Aussage**. „Nicht erfasst" ist kein Ergebnis.
2. Die Kennzahl hat keine Richtung → nur der Unterschied. Eine Durchschnittstemperatur ist
   nicht „besser", wenn sie höher ist.
3. Der Unterschied ist kleiner als die Schwelle → kein nennenswerter Unterschied.
4. Sonst besser oder schlechter — als **Hinweis**, denn ein Lauf je Bedingung ist kein
   Beweis.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from analytics.experiment import PRIMARY_METRICS, RELEVANT_PERCENT, build
from grow.models import CostCategory, CostEntry, Grow
from tests.conftest import ensure_sensor_types

UTC_ZONE = ZoneInfo("UTC")
NOW = datetime(2026, 9, 1, 12, tzinfo=UTC)


async def make_grow(session: AsyncSession, number: int, **fields: Any) -> Grow:
    await ensure_sensor_types(session)
    grow = Grow(
        number=number,
        name=f"Grow {number}",
        started_at=date(2026, 8, 1),
        ended_at=date(2026, 8, 20),
        **fields,
    )
    session.add(grow)
    await session.flush()
    return grow


async def add_water(session: AsyncSession, grow: Grow, litres: float) -> None:
    session.add(
        CostEntry(
            grow_id=grow.id,
            category=CostCategory.WATER,
            label="Gießen",
            amount=1.0,
            quantity=litres,
            unit="l",
            occurred_on=date(2026, 8, 2),
        )
    )
    await session.flush()


# ── Aufbau ────────────────────────────────────────────────────────────────────


async def test_an_incomplete_experiment_names_what_is_missing(session: AsyncSession) -> None:
    """**Kein Fehler.** Eine halb aufgeschriebene Frage ist ein normaler Zwischenstand."""
    grow = await make_grow(session, 760, is_experiment=True)
    report = await build(session, grow, now=NOW, zone=UTC_ZONE)

    assert report.ready is False
    assert report.outcome is None
    assert len(report.missing) == 3, report.missing
    assert any("Frage" in item for item in report.missing)
    assert any("Baseline" in item for item in report.missing)
    assert any("Primary Metric" in item for item in report.missing)


async def test_a_grow_cannot_be_its_own_baseline(session: AsyncSession) -> None:
    grow = await make_grow(session, 761, is_experiment=True)
    grow.baseline_grow_id = grow.id
    grow.experiment_question = "Frage"
    grow.experiment_primary_metric = "water_total"
    await session.flush()

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.ready is False
    assert any("eigene Baseline" in item for item in report.missing)


async def test_free_text_as_a_metric_is_named_not_ignored(session: AsyncSession) -> None:
    """Das Beispiel aus §43 lautet „RH peaks after lights-off" — das kann die Plattform
    nicht von selbst rechnen. Die Frage bleibt trotzdem stehen: sie aufzuschreiben ist
    besser, als sie nicht aufzuschreiben.
    """
    baseline = await make_grow(session, 762)
    grow = await make_grow(
        session,
        763,
        is_experiment=True,
        experiment_question="Senkt vorgezogene Abluft die Feuchtespitzen?",
        experiment_primary_metric="RH peaks after lights-off",
        baseline_grow_id=baseline.id,
    )

    report = await build(session, grow, now=NOW, zone=UTC_ZONE)
    assert report.ready is False
    assert report.outcome is None
    assert report.comparison is not None, "der volle Vergleich steht stattdessen da"
    assert any("RH peaks after lights-off" in item for item in report.missing)
    assert any("water_total" in item for item in report.missing), "die Auswahl wird genannt"


# ── Urteil ────────────────────────────────────────────────────────────────────


async def _experiment(
    session: AsyncSession,
    *,
    numbers: tuple[int, int],
    baseline_litres: float | None,
    experiment_litres: float | None,
    metric: str = "water_total",
) -> Any:
    baseline = await make_grow(session, numbers[0])
    grow = await make_grow(
        session,
        numbers[1],
        is_experiment=True,
        experiment_question="Spart das Wasser?",
        experiment_primary_metric=metric,
        baseline_grow_id=baseline.id,
    )
    if baseline_litres is not None:
        await add_water(session, baseline, baseline_litres)
    if experiment_litres is not None:
        await add_water(session, grow, experiment_litres)
    return await build(session, grow, now=NOW, zone=UTC_ZONE)


async def test_a_clear_improvement_is_called_a_hint_not_a_proof(
    session: AsyncSession,
) -> None:
    """**Die Haltung des Pakets.** Ein Framework, das aus n=1 ein Resultat macht, wäre die
    gefährlichste Funktion des Projekts — es trüge Entscheidungen, die es nicht tragen
    kann.
    """
    report = await _experiment(
        session, numbers=(764, 765), baseline_litres=100.0, experiment_litres=80.0
    )
    assert report.ready is True
    outcome = report.outcome
    assert outcome is not None
    assert outcome.difference == pytest.approx(-20.0)
    assert outcome.percent == pytest.approx(-20.0)
    assert "besser" in outcome.verdict
    assert "Hinweis" in outcome.verdict
    assert "Beweis" in outcome.verdict


async def test_a_worse_result_is_named_as_such(session: AsyncSession) -> None:
    report = await _experiment(
        session, numbers=(766, 767), baseline_litres=80.0, experiment_litres=100.0
    )
    assert report.outcome is not None
    assert "schlechter" in report.outcome.verdict


async def test_a_small_difference_is_not_a_result(session: AsyncSession) -> None:
    """Unter der Schwelle liegt der Unterschied in der Unsicherheit der Eingangsdaten —
    geschätzte Energie, Sensorabdeckung, Wetter bewegen mehr als das."""
    report = await _experiment(
        session, numbers=(768, 769), baseline_litres=100.0, experiment_litres=98.0
    )
    assert report.outcome is not None
    assert "Kein nennenswerter Unterschied" in report.outcome.verdict
    assert f"{RELEVANT_PERCENT:.0f}" in report.outcome.verdict


async def test_exactly_at_the_threshold_counts_as_a_difference(
    session: AsyncSession,
) -> None:
    """Die Schwelle ist eine Festlegung; ihr Rand muss trotzdem eindeutig sein."""
    report = await _experiment(
        session, numbers=(770, 771), baseline_litres=100.0, experiment_litres=95.0
    )
    assert report.outcome is not None
    assert "besser" in report.outcome.verdict


async def test_a_missing_value_yields_no_statement(session: AsyncSession) -> None:
    """„Nicht erfasst" ist kein Ergebnis — und ohne beide Zahlen gibt es keinen
    Unterschied zu messen."""
    report = await _experiment(
        session, numbers=(772, 773), baseline_litres=None, experiment_litres=80.0
    )
    assert report.outcome is not None
    assert report.outcome.difference is None
    assert "Keine Aussage" in report.outcome.verdict
    assert "Baseline" in report.outcome.verdict


async def test_a_metric_without_direction_gets_no_verdict(session: AsyncSession) -> None:
    """Eine Durchschnittstemperatur ist nicht „besser", wenn sie höher ist."""
    baseline = await make_grow(session, 774)
    grow = await make_grow(
        session,
        775,
        is_experiment=True,
        experiment_question="Frage",
        experiment_primary_metric="manual_interventions",
        baseline_grow_id=baseline.id,
    )
    report = await build(session, grow, now=NOW, zone=UTC_ZONE)

    assert report.outcome is not None
    assert "keine Richtung" in report.outcome.verdict
    assert "besser" not in report.outcome.verdict.replace("nicht besser", "")


async def test_the_comparison_comes_along(session: AsyncSession) -> None:
    """Der Vergleich (§42) steht dabei — die Primary Metric ist eine Zeile daraus, keine
    zweite Rechnung."""
    report = await _experiment(
        session, numbers=(776, 777), baseline_litres=100.0, experiment_litres=80.0
    )
    assert report.comparison is not None
    assert len(report.comparison.columns) == 2
    assert report.caveats, "die Einschränkungen des Vergleichs gelten auch hier"


async def test_every_metric_key_matches_a_comparison_row(session: AsyncSession) -> None:
    """**Absicherung gegen ein stilles Auseinanderlaufen.**

    Jede Primary Metric verweist auf eine Zeile in `analytics/comparison.py`. Wird eine
    Zeile dort umbenannt, liefert das Experiment sonst „nicht erfasst" — formal richtig und
    in der Sache ein Fehler.
    """
    baseline = await make_grow(session, 778)
    grow = await make_grow(session, 779)
    from analytics.comparison import compare

    comparison = await compare(session, [baseline, grow], now=NOW, zone=UTC_ZONE)
    rows = {row.metric for row in comparison.rows}
    for spec in PRIMARY_METRICS:
        assert spec.row in rows, f"{spec.key} zeigt auf keine Vergleichszeile"


# ── Endpunkt ──────────────────────────────────────────────────────────────────


async def test_a_grow_that_is_no_experiment_is_refused_with_the_way_forward(
    client: AsyncClient,
) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Normal"})).json()
    response = await client.get(f"/api/v1/grows/{grow['id']}/experiment")
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "Einstellungen" in detail
    assert "Baseline" in detail


async def test_the_endpoint_answers_the_block_from_the_spec(client: AsyncClient) -> None:
    """Spec §43: Question, Baseline, Experiment, Primary metric."""
    baseline = (await client.post("/api/v1/grows", json={"name": "Baseline"})).json()
    grow = (
        await client.post(
            "/api/v1/grows",
            json={
                "name": "Versuch",
                "is_experiment": True,
                "experiment_question": "Spart das Wasser?",
                "experiment_primary_metric": "water_total",
                "baseline_grow_id": baseline["id"],
            },
        )
    ).json()

    body = (await client.get(f"/api/v1/grows/{grow['id']}/experiment")).json()
    assert body["question"] == "Spart das Wasser?"
    assert body["baseline_number"] == baseline["number"]
    assert body["experiment_name"] == "Versuch"
    assert body["primary_metric"] == "water_total"
    assert [item["key"] for item in body["available_metrics"]]


async def test_the_baseline_can_be_set_afterwards(client: AsyncClient) -> None:
    """**Die Reihenfolge, in der es tatsächlich passiert:** erst läuft ein Grow, dann
    fällt jemandem der Vergleich ein. `baseline_grow_id` fehlte bis WP-030c in `PATCH` —
    `extra=\"forbid\"` hat den Versuch abgelehnt und die Lücke sichtbar gemacht.
    """
    baseline = (await client.post("/api/v1/grows", json={"name": "Vorher"})).json()
    grow = (await client.post("/api/v1/grows", json={"name": "Nachher"})).json()

    response = await client.patch(
        f"/api/v1/grows/{grow['id']}",
        json={"is_experiment": True, "baseline_grow_id": baseline["id"]},
    )
    assert response.status_code == 200
    assert response.json()["baseline_grow_id"] == baseline["id"]


async def test_an_unknown_baseline_is_refused(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "X"})).json()
    response = await client.patch(
        f"/api/v1/grows/{grow['id']}", json={"baseline_grow_id": "gibt-es-nicht"}
    )
    assert response.status_code == 422


async def test_a_grow_cannot_be_patched_to_be_its_own_baseline(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Selbst"})).json()
    response = await client.patch(
        f"/api/v1/grows/{grow['id']}", json={"baseline_grow_id": grow["id"]}
    )
    assert response.status_code == 422
