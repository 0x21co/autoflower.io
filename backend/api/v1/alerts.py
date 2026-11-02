"""Alert-Endpunkte (Spec §38)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from api.deps import ContextDep, SessionDep
from automation.models import Alert, Severity

router = APIRouter(prefix="/alerts", tags=["alerts"])


class AlertOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str | None
    severity: Severity
    code: str
    message: str
    subject_type: str | None
    subject_id: str | None
    value: float | None
    limit_value: float | None
    duration_s: int | None
    raised_at: datetime
    resolved_at: datetime | None
    notified_channels: dict[str, Any]
    """Welcher Kanal wann zugestellt hat. Ein Eintrag `failed: ...` bedeutet, dass die
    Zustellung nicht geklappt hat — sichtbar, damit es nicht als "kein Alarm" durchgeht.
    """


@router.get("", response_model=list[AlertOut], summary="Alerts auflisten")
async def list_alerts(
    session: SessionDep,
    grow_id: str | None = None,
    severity: Severity | None = None,
    only_open: bool = True,
    limit: int = Query(default=100, ge=1, le=1000),
) -> list[Alert]:
    """Alerts, neueste zürst.

    `only_open=true` ist die Vorgabe: was gerade los ist, interessiert zürst. Die
    Historie bleibt erhalten (`only_open=false`) — sie gehört zum Grow Report (§41).
    """
    query = select(Alert).order_by(Alert.raised_at.desc()).limit(limit)
    if grow_id is not None:
        query = query.where(Alert.grow_id == grow_id)
    if severity is not None:
        query = query.where(Alert.severity == severity)
    if only_open:
        query = query.where(Alert.resolved_at.is_(None))
    return list((await session.scalars(query)).all())


class EvaluationResult(BaseModel):
    raised: list[str]
    resolved: list[str]
    pending: list[str]
    """Zustände, die die Mindestdauer noch nicht erreicht haben (Spec §38)."""


@router.post("/evaluate", response_model=EvaluationResult, summary="Jetzt pruefen")
async def evaluate(grow_id: str, context: ContextDep) -> EvaluationResult:
    """Prüft die Grenzen sofort, statt auf den nächsten Zyklus zu warten."""
    report = await context.alerts.evaluate(grow_id)
    return EvaluationResult(raised=report.raised, resolved=report.resolved, pending=report.pending)
