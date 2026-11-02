"""Akzeptierte Probleme in Insights (WP-380a, `ai/acknowledgement.py`)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict

from ai.acknowledgement import (
    AcknowledgementSubject,
    acknowledge,
    list_for_grow,
    unacknowledge,
)
from ai.insights import Insight
from api.deps import ContextDep, SessionDep
from grow.models import Grow

router = APIRouter(prefix="/grows/{grow_id}/acknowledgements", tags=["acknowledgements"])


class AcknowledgementOut(BaseModel):
    subject_kind: AcknowledgementSubject
    subject_id: str
    acknowledged_at: datetime
    state_snapshot: dict[str, object]


class AcknowledgeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject_kind: AcknowledgementSubject
    subject_id: str


async def _grow_or_404(session: SessionDep, grow_id: str) -> Grow:
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    return grow


@router.get("", response_model=list[AcknowledgementOut], summary="Akzeptierte Probleme")
async def get_acknowledgements(session: SessionDep, grow_id: str) -> list[AcknowledgementOut]:
    """Alle aktuell akzeptierten Probleme dieses Grows.

    Ob eine Akzeptanz angesichts der aktuellen Daten noch gilt (z. B. gestiegene
    `occurrences` eines Insights), entscheidet die aufrufende Seite selbst — dieser
    Endpunkt liefert nur den gespeicherten Stand.
    """
    await _grow_or_404(session, grow_id)
    rows = await list_for_grow(session, grow_id)
    return [
        AcknowledgementOut(
            subject_kind=row.subject_kind,
            subject_id=row.subject_id,
            acknowledged_at=row.acknowledged_at,
            state_snapshot=row.state_snapshot,
        )
        for row in rows
    ]


@router.post("", response_model=AcknowledgementOut, summary="Problem akzeptieren")
async def acknowledge_problem(
    session: SessionDep, context: ContextDep, grow_id: str, payload: AcknowledgeIn
) -> AcknowledgementOut:
    """Akzeptiert ein Problem — verschwindet dadurch aus der dramatischen Darstellung auf
    `/` und „Heute", bis sich der Zustand wesentlich ändert (WP-380a).

    Bei `subject_kind = insight` wird die aktuelle `occurrences`-Zahl mitgespeichert, damit
    eine spätere Zunahme die Akzeptanz wieder aufhebt (`ai/insights.py::Insight` ist ein
    anhaltender Zustand, keine Einzelmeldung). Bei den anderen drei Arten trägt schon die
    Kennung selbst eine wesentliche Änderung — dort bleibt der Schnappschuss leer.
    """
    await _grow_or_404(session, grow_id)
    snapshot: dict[str, object] = {}
    if payload.subject_kind == AcknowledgementSubject.INSIGHT:
        insight = await session.get(Insight, payload.subject_id)
        if insight is None or insight.grow_id != grow_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Insight unbekannt")
        snapshot = {"occurrences": insight.occurrences}
    row = await acknowledge(
        session,
        grow_id=grow_id,
        subject_kind=payload.subject_kind,
        subject_id=payload.subject_id,
        now=context.clock.now(),
        state_snapshot=snapshot,
    )
    return AcknowledgementOut(
        subject_kind=row.subject_kind,
        subject_id=row.subject_id,
        acknowledged_at=row.acknowledged_at,
        state_snapshot=row.state_snapshot,
    )


@router.delete(
    "/{subject_kind}/{subject_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Akzeptanz zurücknehmen",
)
async def unacknowledge_problem(
    session: SessionDep, grow_id: str, subject_kind: AcknowledgementSubject, subject_id: str
) -> None:
    await _grow_or_404(session, grow_id)
    found = await unacknowledge(
        session, grow_id=grow_id, subject_kind=subject_kind, subject_id=subject_id
    )
    if not found:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Keine Akzeptanz vorhanden"
        )
