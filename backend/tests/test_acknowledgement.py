"""Akzeptierte Probleme in Insights (WP-380a)."""

from __future__ import annotations

from datetime import UTC, date, datetime

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from ai.acknowledgement import (
    AcknowledgementSubject,
    acknowledge,
    list_for_grow,
    unacknowledge,
)
from ai.insights import Insight, InsightKind
from grow.models import Grow

NOW = datetime(2026, 9, 16, 12, 0, tzinfo=UTC)


async def _grow(session: AsyncSession, number: int = 900) -> Grow:
    grow = Grow(number=number, name="Akzeptanz-Grow", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    return grow


async def test_acknowledging_the_same_subject_twice_updates_instead_of_duplicating(
    session: AsyncSession,
) -> None:
    grow = await _grow(session)
    first = await acknowledge(
        session,
        grow_id=grow.id,
        subject_kind=AcknowledgementSubject.ALERT,
        subject_id="alert-1",
        now=NOW,
    )
    second = await acknowledge(
        session,
        grow_id=grow.id,
        subject_kind=AcknowledgementSubject.ALERT,
        subject_id="alert-1",
        now=NOW,
    )
    assert first.id == second.id
    rows = await list_for_grow(session, grow.id)
    assert len(rows) == 1


async def test_unacknowledge_removes_the_row_and_reports_whether_one_existed(
    session: AsyncSession,
) -> None:
    grow = await _grow(session)
    await acknowledge(
        session,
        grow_id=grow.id,
        subject_kind=AcknowledgementSubject.RECOMMENDATION,
        subject_id="rec-1",
        now=NOW,
    )
    removed = await unacknowledge(
        session,
        grow_id=grow.id,
        subject_kind=AcknowledgementSubject.RECOMMENDATION,
        subject_id="rec-1",
    )
    assert removed is True
    assert await list_for_grow(session, grow.id) == []
    again = await unacknowledge(
        session,
        grow_id=grow.id,
        subject_kind=AcknowledgementSubject.RECOMMENDATION,
        subject_id="rec-1",
    )
    assert again is False


async def test_acknowledgements_are_scoped_to_their_grow(session: AsyncSession) -> None:
    grow_a = await _grow(session, number=901)
    grow_b = await _grow(session, number=902)
    await acknowledge(
        session,
        grow_id=grow_a.id,
        subject_kind=AcknowledgementSubject.FORECAST,
        subject_id="forecast-1",
        now=NOW,
    )
    assert len(await list_for_grow(session, grow_a.id)) == 1
    assert len(await list_for_grow(session, grow_b.id)) == 0


async def test_api_acknowledges_an_insight_and_snapshots_its_occurrences(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    grow = await _grow(committed_session, number=903)
    insight = Insight(
        grow_id=grow.id,
        kind=InsightKind.RATE,
        subject="humidity",
        message="Steigt schneller als üblich.",
        first_seen_at=NOW,
        last_seen_at=NOW,
        occurrences=3,
    )
    committed_session.add(insight)
    await committed_session.commit()

    response = await client.post(
        f"/api/v1/grows/{grow.id}/acknowledgements",
        json={"subject_kind": "insight", "subject_id": insight.id},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["subject_kind"] == "insight"
    assert body["state_snapshot"] == {"occurrences": 3}

    listing = await client.get(f"/api/v1/grows/{grow.id}/acknowledgements")
    assert listing.status_code == 200
    assert len(listing.json()) == 1


async def test_api_acknowledging_an_unknown_insight_is_404(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    grow = await _grow(committed_session, number=904)
    await committed_session.commit()
    response = await client.post(
        f"/api/v1/grows/{grow.id}/acknowledgements",
        json={"subject_kind": "insight", "subject_id": "missing"},
    )
    assert response.status_code == 404


async def test_api_unacknowledging_a_missing_entry_is_404(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    grow = await _grow(committed_session, number=905)
    await committed_session.commit()
    response = await client.delete(f"/api/v1/grows/{grow.id}/acknowledgements/alert/missing")
    assert response.status_code == 404


async def test_api_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/grows/missing/acknowledgements")).status_code == 404
