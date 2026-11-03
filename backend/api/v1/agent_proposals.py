"""Vorschläge von Agenten für Sicherheitsgrenzen und Autonomie-Level (ADR-0038).

Ein Agent darf diese beiden Dinge nicht ändern (ADR-0037, Entscheidung 3). Er darf sie
**vorschlagen**. Ein Vorschlag ist eine Zeile ohne jede Wirkung; erst die Freigabe durch einen
`admin` schreibt — über denselben Weg wie die manuelle Änderung, mit Eintrag im Audit Log.
`approve` und `reject` sind für Agenten gesperrt (`api/auth_guard.AGENT_BLOCKED`), sonst
könnte ein Agent seinen eigenen Vorschlag freigeben.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select

from api.deps import ContextDep, SessionDep, require_admin
from auth.models import AgentProposal, ProposalKind, ProposalStatus, User
from automation import ai_mode
from automation.models import ActionOutcome, ActorType, AuditEntry, SubjectType
from automation.safety import SafetyLimits
from grow.models import Grow

router = APIRouter(prefix="/agent-proposals", tags=["agent-proposals"])

MAX_PENDING_PER_GROW = 10


class ProposalIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    grow_id: str
    kind: ProposalKind
    payload: dict[str, Any]
    """`safety_limits`: dieselben Felder wie `PUT /safety/{grow_id}`. `autonomy_level`:
    `{"autonomy_level": 0..5}`."""

    reason: str = Field(min_length=10, max_length=2000)
    """Warum — in Worten, die ein Mensch bei der Freigabe liest."""


class ProposalOut(BaseModel):
    id: str
    grow_id: str
    grow_name: str | None
    kind: ProposalKind
    payload: dict[str, Any]
    current: Any
    """Was heute gilt, damit die Freigabe einen Vergleich sieht."""

    reason: str
    proposed_by: str
    status: ProposalStatus
    created_at: datetime
    decided_by: str | None
    decided_at: datetime | None


def _normalise(kind: ProposalKind, payload: dict[str, Any]) -> dict[str, Any]:
    """Prüft die Nutzlast **beim Vorschlagen**, nicht erst bei der Freigabe: ein Vorschlag, der
    sich nicht anwenden lässt, soll gar nicht erst in der Liste stehen."""
    if kind is ProposalKind.AUTONOMY_LEVEL:
        level = payload.get("autonomy_level")
        if set(payload) != {"autonomy_level"} or not isinstance(level, int) or not 0 <= level <= 5:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail='Nutzlast: {"autonomy_level": 0 bis 5}.',
            )
        return {"autonomy_level": level}
    try:
        limits = SafetyLimits.model_validate(payload)
    except ValidationError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Sicherheitsgrenzen unlesbar: {error.errors()[0]['msg']}",
        ) from error
    return limits.model_dump(mode="json", exclude_defaults=True)


def _current(kind: ProposalKind, grow: Grow | None) -> Any:
    if grow is None:
        return None
    if kind is ProposalKind.AUTONOMY_LEVEL:
        return {"autonomy_level": grow.autonomy_level}
    return dict(grow.safety_limits)


async def _out(session: SessionDep, row: AgentProposal) -> ProposalOut:
    grow = await session.get(Grow, row.grow_id)
    return ProposalOut(
        id=row.id,
        grow_id=row.grow_id,
        grow_name=grow.name if grow else None,
        kind=row.kind,
        payload=dict(row.payload),
        current=_current(row.kind, grow),
        reason=row.reason,
        proposed_by=row.proposed_by,
        status=row.status,
        created_at=row.created_at,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
    )


def _actor(request: Request) -> str:
    user = getattr(request.state, "user", None)
    return user.name if isinstance(user, User) else "anlage"


@router.get("", response_model=list[ProposalOut], summary="Vorschläge von Agenten")
async def list_proposals(
    session: SessionDep,
    status_filter: ProposalStatus | None = Query(default=None, alias="status"),
    grow_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[ProposalOut]:
    query = select(AgentProposal).order_by(AgentProposal.created_at.desc()).limit(limit)
    if status_filter is not None:
        query = query.where(AgentProposal.status == status_filter)
    if grow_id is not None:
        query = query.where(AgentProposal.grow_id == grow_id)
    return [await _out(session, row) for row in (await session.scalars(query)).all()]


@router.post(
    "", response_model=ProposalOut, status_code=status.HTTP_201_CREATED, summary="Vorschlag machen"
)
async def propose(
    payload: ProposalIn, request: Request, session: SessionDep, context: ContextDep
) -> ProposalOut:
    """Legt einen Vorschlag an. **Verändert nichts an der Anlage.**"""
    grow = await session.get(Grow, payload.grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    body = _normalise(payload.kind, payload.payload)
    token = getattr(request.state, "api_token", None)
    proposer = f"mcp:{token.name}" if token is not None else _actor(request)

    now = context.clock.now()
    pending = (
        await session.scalars(
            select(AgentProposal).where(
                AgentProposal.grow_id == grow.id, AgentProposal.status == ProposalStatus.PENDING
            )
        )
    ).all()
    # Ein neuer Vorschlag gleicher Art ersetzt den alten, statt eine Liste anwachsen zu lassen.
    for old in pending:
        if old.kind is payload.kind:
            old.status = ProposalStatus.REJECTED
            old.decided_by = "ersetzt"
            old.decided_at = now
    open_count = await session.scalar(
        select(func.count())
        .select_from(AgentProposal)
        .where(AgentProposal.grow_id == grow.id, AgentProposal.status == ProposalStatus.PENDING)
    )
    if (open_count or 0) >= MAX_PENDING_PER_GROW:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Für diesen Grow warten schon viele Vorschläge. Bitte zuerst entscheiden.",
        )
    row = AgentProposal(
        grow_id=grow.id,
        kind=payload.kind,
        payload=body,
        reason=payload.reason.strip(),
        proposed_by=proposer,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return await _out(session, row)


async def _pending(session: SessionDep, proposal_id: str) -> AgentProposal:
    row = await session.get(AgentProposal, proposal_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unbekannter Vorschlag")
    if row.status is not ProposalStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Über diesen Vorschlag ist schon entschieden.",
        )
    return row


@router.post("/{proposal_id}/approve", response_model=ProposalOut, summary="Vorschlag freigeben")
async def approve(
    proposal_id: str, request: Request, session: SessionDep, context: ContextDep
) -> ProposalOut:
    """Schreibt die Änderung — wie die manuelle, und mit Eintrag im Audit Log."""
    require_admin(request, "einen Vorschlag freizugeben")
    row = await _pending(session, proposal_id)
    grow = await session.get(Grow, row.grow_id)
    if grow is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Grow existiert nicht mehr"
        )
    now = context.clock.now()
    before = _current(row.kind, grow)

    if row.kind is ProposalKind.AUTONOMY_LEVEL:
        previous = grow.autonomy_level
        grow.autonomy_level = int(row.payload["autonomy_level"])  # type: ignore[call-overload]
        if ai_mode.crosses_dry_run_boundary(previous, grow.autonomy_level):
            await session.flush()
            await ai_mode.sync_level(session, grow, now)
    else:
        grow.safety_limits = dict(row.payload)

    row.status = ProposalStatus.APPROVED
    row.decided_by = _actor(request)
    row.decided_at = now
    session.add(
        AuditEntry(
            occurred_at=now,
            actor_type=ActorType.USER,
            actor_id=_actor(request),
            subject_type=SubjectType.CONFIGURATION,
            subject_id=f"{row.kind.value}:{grow.id}"[:120],
            action="approve_proposal",
            grow_id=grow.id,
            value_before={"value": before},
            value_after={"value": dict(row.payload)},
            outcome=ActionOutcome.APPLIED,
            reason=f"Vorschlag von {row.proposed_by} freigegeben: {row.reason}",
        )
    )
    await session.commit()
    return await _out(session, row)


@router.post("/{proposal_id}/reject", response_model=ProposalOut, summary="Vorschlag ablehnen")
async def reject(
    proposal_id: str, request: Request, session: SessionDep, context: ContextDep
) -> ProposalOut:
    require_admin(request, "einen Vorschlag abzulehnen")
    row = await _pending(session, proposal_id)
    row.status = ProposalStatus.REJECTED
    row.decided_by = _actor(request)
    row.decided_at = context.clock.now()
    await session.commit()
    return await _out(session, row)
