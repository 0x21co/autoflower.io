"""Audit Log (Spec §2, §51, §56).

„Nichts darf stillschweigend passieren" — also muss alles lesbar sein. Der Endpunkt
liefert die Einträge in der Form, die Spec §2 verlangt: vorher, nachher, Grund,
Messwerte, auslösende Automation, und ob die Aktion ausgeführt, begrenzt oder blockiert
wurde.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from api.deps import SessionDep
from automation.models import ActionOutcome, ActorType, AuditEntry, SubjectType

router = APIRouter(prefix="/audit", tags=["audit"])


class AuditEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    occurred_at: datetime
    actor_type: ActorType
    actor_id: str | None
    subject_type: SubjectType
    subject_id: str
    action: str
    grow_id: str | None
    value_before: dict[str, Any]
    value_after: dict[str, Any]
    outcome: ActionOutcome
    reason: str
    automation_name: str | None
    confidence: float | None
    observations: dict[str, Any]
    prediction: dict[str, Any]
    blocked_reason: str | None
    correlation_id: str | None

    repeat_count: int
    """Wie oft dieselbe Aktion unmittelbar hintereinander gewünscht wurde (WP-042).

    `1` heisst einmal. Größere Werte heissen: derselbe Vorgang lief weiter — etwa eine
    Regel, die mehr will, als eine Sicherheitsgrenze erlaubt. `occurred_at` ist der
    Zeitpunkt der ersten, `last_repeated_at` der der letzten.
    """

    last_repeated_at: datetime | None

    effect_window_s: int | None
    effect: dict[str, Any]
    effectiveness: str | None


@router.get("", response_model=list[AuditEntryOut], summary="Audit Log lesen")
async def list_audit(
    session: SessionDep,
    grow_id: str | None = None,
    subject_id: str | None = None,
    actor_type: ActorType | None = None,
    outcome: ActionOutcome | None = None,
    since: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[AuditEntry]:
    """Einträge, neueste zürst.

    `outcome=blocked` beantwortet die Frage „was wurde verhindert und warum" — die
    Gegenprobe zu „was ist passiert".
    """
    query = select(AuditEntry).order_by(AuditEntry.occurred_at.desc()).limit(limit).offset(offset)
    if grow_id is not None:
        query = query.where(AuditEntry.grow_id == grow_id)
    if subject_id is not None:
        query = query.where(AuditEntry.subject_id == subject_id)
    if actor_type is not None:
        query = query.where(AuditEntry.actor_type == actor_type)
    if outcome is not None:
        query = query.where(AuditEntry.outcome == outcome)
    if since is not None:
        query = query.where(AuditEntry.occurred_at >= since)
    return list((await session.scalars(query)).all())


class Explanation(BaseModel):
    """Ein Eintrag im Format aus Spec §2.

    Die Spec zeigt dort einen Textblock:

    ```
    19:43:27
    Exhaust Fan          42 % -> 51 %
    Reason:              Humidity rising faster than expected.
    Current RH:          62.4 %
    Target RH:           58 %
    Rate:                +1.8 % / 10 min
    Predicted RH 30 min: 66.1 %
    Automation:          Climate Autopilot
    Confidence:          91 %
    ```

    Ausgeliefert werden **beide** Formen: die Felder einzeln, damit eine Oberfläche sie
    frei anordnen kann, und der fertige Textblock, damit Protokoll, Alert-Text und
    AI-Kontext dieselbe Darstellung benutzen und nicht drei Varianten entstehen.
    """

    id: str
    at: datetime
    device: str
    from_output: float | None
    to_output: float | None
    reason: str
    outcome: ActionOutcome
    blocked_reason: str | None
    automation: str | None
    actor: ActorType
    confidence: float | None
    observations: dict[str, Any]
    prediction: dict[str, Any]
    effect: dict[str, Any]
    effectiveness: str | None
    text: str


def _render(entry: AuditEntry) -> str:
    """Baut den Textblock aus Spec §2."""
    lines = [entry.occurred_at.strftime("%H:%M:%S"), ""]
    before = entry.value_before.get("output")
    after = entry.value_after.get("output")
    if before is not None and after is not None:
        lines.append(f"{entry.subject_id}")
        lines.append(f"{before:g} % -> {after:g} %")
    else:
        lines.append(f"{entry.subject_id} ({entry.outcome.value})")
    lines += ["", "Reason:", entry.reason]

    if entry.observations:
        lines.append("")
        for key, value in entry.observations.items():
            lines.append(f"{key}: {value}")
    if entry.prediction:
        lines.append("")
        for key, value in entry.prediction.items():
            lines.append(f"Predicted {key}: {value}")
    if entry.blocked_reason:
        lines += ["", "Safety:", entry.blocked_reason]
    if entry.automation_name:
        lines += ["", "Automation:", entry.automation_name]
    if entry.confidence is not None:
        lines += ["", "Confidence:", f"{entry.confidence * 100:.0f} %"]
    if entry.effect:
        lines += ["", "Effect:"]
        for key, value in entry.effect.items():
            lines.append(f"{key}: {value}")
    if entry.effectiveness:
        lines += ["", "Effectiveness:", entry.effectiveness]
    return "\n".join(lines)


@router.get(
    "/{entry_id}/explanation",
    response_model=Explanation,
    summary="Eine Aktion erklaeren",
)
async def explain(entry_id: str, session: SessionDep) -> Explanation:
    """Liefert einen Audit-Eintrag im Format aus Spec §2."""
    entry = await session.get(AuditEntry, entry_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Eintrag unbekannt")
    return Explanation(
        id=entry.id,
        at=entry.occurred_at,
        device=entry.subject_id,
        from_output=entry.value_before.get("output"),
        to_output=entry.value_after.get("output"),
        reason=entry.reason,
        outcome=entry.outcome,
        blocked_reason=entry.blocked_reason,
        automation=entry.automation_name,
        actor=entry.actor_type,
        confidence=entry.confidence,
        observations=dict(entry.observations),
        prediction=dict(entry.prediction),
        effect=dict(entry.effect),
        effectiveness=entry.effectiveness,
        text=_render(entry),
    )
