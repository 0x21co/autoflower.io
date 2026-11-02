"""Empfehlungs-Endpunkte (Spec §55, §31, §3 — WP-023a).

**Diese Endpunkte schalten nichts.** Auf Level 2 (§3) nimmt der Mensch an oder lehnt ab; die
Ausführung ist Level 3 (WP-023b) und läuft dann über das Actuation Gateway (ADR-0004). Es
gibt hier bewusst keinen Weg von „angenommen" zu einem Gerät.

Der Statusfluss aus §55 wird **durchgesetzt**, nicht dokumentiert: ein Sprung von `new` auf
`successful` ist ein 409 mit den erlaubten Zielen im Text. Der Grund steht im letzten Satz von
§55 — „dadurch kann später gemessen werden, wie gut AI-Empfehlungen tatsächlich waren", und
diese Messung ist nur so viel wert wie die Wege, auf denen ein Status entsteht.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi import status as http_status
from pydantic import BaseModel, ConfigDict, Field

from ai.recommendations import (
    EXECUTE_MIN_LEVEL,
    MIN_AUTONOMY_LEVEL,
    Recommendation,
    Source,
    Status,
    change_status,
    execute,
    generate,
    user_transitions,
)
from api.deps import ContextDep, SessionDep
from automation.rules import Rule
from grow.models import Grow

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


class RecommendationOut(BaseModel):
    """Die Felder aus §55 — alle, und in der Reihenfolge der Spec."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str
    source: Source
    title: str
    observation: str
    reasoning: str
    expected_result: str
    risk: str
    confidence: float
    relevant_data: dict[str, Any]
    status: Status
    status_note: str | None
    status_changed_at: datetime | None
    proposed_action: dict[str, Any] | None
    """Der konkrete Schaltvorgang, falls es einen gibt (§3, Level 3).

    `null` ist der Normalfall: die meisten Empfehlungen sind Hinweise, und dafür gibt es
    keinen Knopf, der etwas schaltet. Ein zeitlich begrenzter Vorschlag hängt zusätzlich an
    der Uhr — ausserhalb seines Fensters ist er den ganzen Tag ein richtiger Hinweis und nur
    eine Weile lang eine Aktion.
    """

    proposed_rule: dict[str, Any] | None
    """Eine noch nicht angelegte Dauerregel, falls die Empfehlung eine ist (WP-265).
    Höchstens eines von `proposed_action`/`proposed_rule` ist gesetzt."""

    proposed_rule_line: str | None
    """`Rule.describe()` der vorgeschlagenen Regel, für die Oberfläche — sonst müsste sie
    dieselbe Formatierung ein zweites Mal bauen."""

    audit_entry_id: str | None
    executed_at: datetime | None
    first_seen_at: datetime
    last_seen_at: datetime
    occurrences: int
    next_states: list[Status]
    """Welche Übergänge ein **Mensch** von hier aus wählen darf.

    Geht mit hinaus, damit eine Oberfläche keine Knöpfe zeigt, die einen 409 erzeugen — und
    damit sie die Regel nicht selbst nachbauen muss. Zwei Fassungen desselben Regelwerks
    driften auseinander.
    """

    can_execute_now: bool
    """Ob „Annehmen" und „Ausführen" ab hier zu einem Klick zusammenfallen dürfen (WP-328).

    `True` nur auf Status `new`, mit einem Schaltvorgang **und** Autonomie-Level ab
    `EXECUTE_MIN_LEVEL` (§3). Bleibt der Server-Zustandsautomat unverändert: die
    Oberfläche ruft bei `True` weiterhin nacheinander `/accept` und `/execute` auf —
    nur unter einem einzigen Knopf statt zweier. Unterhalb der Stufe oder ohne
    Schaltvorgang bleiben „Annehmen"/„Ausführen" zwei getrennte Schritte, wie bisher."""


def to_out(row: Recommendation, *, autonomy_level: int) -> RecommendationOut:
    return RecommendationOut(
        id=row.id,
        grow_id=row.grow_id,
        source=row.source,
        title=row.title,
        observation=row.observation,
        reasoning=row.reasoning,
        expected_result=row.expected_result,
        risk=row.risk,
        confidence=row.confidence,
        relevant_data=dict(row.relevant_data),
        proposed_action=dict(row.proposed_action) if row.proposed_action else None,
        proposed_rule=dict(row.proposed_rule) if row.proposed_rule else None,
        proposed_rule_line=(
            Rule.model_validate(dict(row.proposed_rule)).describe() if row.proposed_rule else None
        ),
        audit_entry_id=row.audit_entry_id,
        executed_at=row.executed_at,
        status=row.status,
        status_note=row.status_note,
        status_changed_at=row.status_changed_at,
        first_seen_at=row.first_seen_at,
        last_seen_at=row.last_seen_at,
        occurrences=row.occurrences,
        # `user_transitions`, nicht die volle Tabelle: `new` → `executed` gibt es, aber nur
        # für den Autopiloten (§3, Level 4). Als Knopf angeboten wäre es ein 409.
        next_states=user_transitions(row.status),
        can_execute_now=(
            row.status is Status.NEW
            and (row.proposed_action is not None or row.proposed_rule is not None)
            and autonomy_level >= EXECUTE_MIN_LEVEL
        ),
    )


@router.get("", response_model=list[RecommendationOut], summary="Empfehlungen auflisten")
async def list_recommendations(
    session: SessionDep,
    grow_id: str | None = Query(default=None),
    open_only: bool = Query(default=True, description="Nur was noch zu entscheiden ist."),
    status: Status | None = Query(
        default=None,
        description=(
            "Nur diesen Status. Gebraucht für die Oberfläche: eine angenommene Empfehlung mit "
            "Schaltvorgang wartet auf die Ausführung und gehört weiter angezeigt."
        ),
    ),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[RecommendationOut]:
    """Empfehlungen, neueste zürst.

    `open_only` ist der Standard: eine Liste mit allem, was je vorgeschlagen wurde, beantwortet
    nicht die Frage „was steht an". Entschiedene bleiben abrufbar — auch die abgelehnten, denn
    **eine Ablehnung mit Grund ist eine Information** (§41).
    """
    from sqlalchemy import select

    query = select(Recommendation).order_by(Recommendation.last_seen_at.desc()).limit(limit)
    if grow_id is not None:
        query = query.where(Recommendation.grow_id == grow_id)
    if status is not None:
        query = query.where(Recommendation.status == status)
    elif open_only:
        query = query.where(Recommendation.status == Status.NEW)
    rows = (await session.scalars(query)).all()
    # Ein Aufruf ohne `grow_id` (kein Fall aus der Oberfläche, die immer einen Grow
    # ausgewählt hat) kann Empfehlungen mehrerer Grows mischen — dafür je Zeile
    # nachzuschlagen, statt einen Grow einmal zu laden, waere hier vertretbar teuer,
    # weil dieser Pfad in der Praxis nicht vorkommt. `can_execute_now` faellt dann auf
    # `False` zurueck, nie auf einen falschen "True".
    grow = await session.get(Grow, grow_id) if grow_id is not None else None
    level = grow.autonomy_level if grow is not None else 0
    return [to_out(row, autonomy_level=level) for row in rows]


@router.post("/generate", response_model=list[RecommendationOut], summary="Jetzt erzeugen")
async def generate_now(
    session: SessionDep, context: ContextDep, grow_id: str = Query()
) -> list[RecommendationOut]:
    """Rechnet die Empfehlungen jetzt und liefert, was dabei herauskam.

    Eine **leere Antwort** ist der Normalfall und kein Fehler: entweder ist nichts zu
    empfehlen, oder es fehlt die Datenlage — oder der Grow steht auf Autonomie-Level 0 oder 1,
    und dort gibt es nach §3 keine Empfehlungen.
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    rows = await generate(
        session, grow_id=grow_id, now=context.clock.now(), zone=context.settings.zone
    )
    await session.commit()
    return [to_out(row, autonomy_level=grow.autonomy_level) for row in rows]


class Decision(BaseModel):
    """Eine Entscheidung über eine Empfehlung."""

    model_config = ConfigDict(extra="forbid")

    note: str | None = Field(default=None, max_length=2000)
    """Warum. Bei einer Ablehnung das Wichtigste am ganzen Eintrag — ohne Grund bleibt nur
    „nein", und niemand weiss später, ob der Vorschlag falsch war oder nur unpassend."""


@router.post("/{recommendation_id}/accept", response_model=RecommendationOut, summary="Annehmen")
async def accept(
    recommendation_id: str, payload: Decision, session: SessionDep, context: ContextDep
) -> RecommendationOut:
    """Nimmt eine Empfehlung an.

    **Angenommen heisst nicht ausgeführt.** Auf Level 2 (§3) ist das eine Notiz für den
    Menschen, der es tut. Wer hier eine Aktion erwartet, sucht Level 3 (WP-023b).
    """
    return await _transition(
        recommendation_id, Status.ACCEPTED, payload, session=session, context=context
    )


@router.post("/{recommendation_id}/reject", response_model=RecommendationOut, summary="Ablehnen")
async def reject(
    recommendation_id: str, payload: Decision, session: SessionDep, context: ContextDep
) -> RecommendationOut:
    """Lehnt eine Empfehlung ab. Sie wird **nicht gelöscht** (§41)."""
    return await _transition(
        recommendation_id, Status.REJECTED, payload, session=session, context=context
    )


class Outcome(BaseModel):
    """Wie eine ausgeführte Empfehlung ausgegangen ist (§55)."""

    model_config = ConfigDict(extra="forbid")

    status: Status
    note: str | None = Field(default=None, max_length=2000)


@router.post(
    "/{recommendation_id}/outcome", response_model=RecommendationOut, summary="Ergebnis festhalten"
)
async def outcome(
    recommendation_id: str, payload: Outcome, session: SessionDep, context: ContextDep
) -> RecommendationOut:
    """Hält fest, dass eine Empfehlung ausgeführt wurde und was daraus wurde (§55).

    Erlaubt sind `executed`, `successful` und `unsuccessful` — in dieser Reihenfolge, und die
    Reihenfolge wird geprüft: ein Erfolg ohne Ausführung wäre in der Auswertung nicht mehr von
    einem echten zu unterscheiden.

    **Wer das Ergebnis feststellt, ist in WP-023a der Mensch.** Es aus der Wirkungsmessung
    (§51) abzuleiten liegt nahe, braucht aber eine Ausführung, an der sie ansetzen kann — und
    die gibt es erst auf Level 3 (WP-023b).
    """
    if payload.status not in {Status.EXECUTED, Status.SUCCESSFUL, Status.UNSUCCESSFUL}:
        raise HTTPException(
            status_code=http_status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Für ein Ergebnis sind 'executed', 'successful' und 'unsuccessful' vorgesehen "
                "— annehmen und ablehnen haben eigene Endpunkte."
            ),
        )
    return await _transition(
        recommendation_id,
        payload.status,
        Decision(note=payload.note),
        session=session,
        context=context,
    )


async def _transition(
    recommendation_id: str,
    target: Status,
    payload: Decision,
    *,
    session: SessionDep,
    context: ContextDep,
) -> RecommendationOut:
    """Gemeinsamer Weg für alle Statuswechsel.

    Die Prüfung selbst steht in `ai/recommendations.change_status` — die Regel gehört zum
    Modell und nicht zur Schnittstelle, sonst gilt sie für den Hintergrundlauf nicht.
    """
    row = await session.get(Recommendation, recommendation_id)
    if row is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Empfehlung unbekannt"
        )
    change_status(row, target=target, now=context.clock.now(), note=payload.note)
    await session.commit()
    grow = await session.get(Grow, row.grow_id)
    return to_out(row, autonomy_level=grow.autonomy_level if grow is not None else 0)


class ExecutedOut(BaseModel):
    """Was bei der Freigabe herauskam."""

    recommendation: RecommendationOut
    applied: float | None
    blocked_reason: str | None
    """Warum nichts geschaltet wurde — **kein Fehler, ein Ergebnis**.

    Eine Blockade durch die Safety Policy (Blindflug, Schaltsperre, Wassermenge) lässt die
    Empfehlung auf `accepted` stehen: sie ist weiter ausführbar, sobald die Sperre vorbei ist.
    """

    audit_entry_id: str | None


@router.post(
    "/{recommendation_id}/execute", response_model=ExecutedOut, summary="Freigeben und ausführen"
)
async def execute_now(
    recommendation_id: str, session: SessionDep, context: ContextDep
) -> ExecutedOut:
    """Führt die vorgeschlagene Aktion aus (§3, Level 3).

    **Der Aktor im Protokoll ist `user`.** Wer freigibt, hat entschieden; die Anlage hat
    vorbereitet (§56 fragt, wer die Anlage verändert hat). Damit gilt dieselbe Prüfung wie für
    jeden Handgriff — nur die Autonomie-Sperre greift nicht, denn die soll verhindern, dass die
    *Anlage* selbst handelt.

    Ausgeführt wird **ausschliesslich über das Actuation Gateway** (ADR-0004): Safety Policy,
    Treiber, Zustand, Audit-Eintrag. Es gibt hier keinen zweiten Schaltweg.

    409, wenn Status, Autonomie-Level oder Aktion nicht passen. **200 mit
    `blocked_reason`**, wenn die Safety Policy die Aktion nicht durchlässt — das ist ein
    Ergebnis und kein Fehler der Anfrage.
    """
    row = await session.get(Recommendation, recommendation_id)
    if row is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="Empfehlung unbekannt"
        )
    grow = await session.get(Grow, row.grow_id)
    level = grow.autonomy_level if grow is not None else 0

    done = await execute(
        session,
        row=row,
        gateway=context.gateway,
        now=context.clock.now(),
        level=level,
    )
    await session.commit()
    return ExecutedOut(
        recommendation=to_out(done.recommendation, autonomy_level=level),
        applied=done.applied,
        blocked_reason=done.blocked_reason,
        audit_entry_id=done.audit_entry_id,
    )


class LevelsOut(BaseModel):
    """Was die Autonomie-Level bedeuten (§3) und wo dieser Grow steht."""

    level: int
    recommendations_enabled: bool
    minimum_for_recommendations: int
    explanation: str


@router.get("/levels", response_model=LevelsOut, summary="Autonomie-Level erklären")
async def levels(session: SessionDep, grow_id: str = Query()) -> LevelsOut:
    """Sagt, warum es Empfehlungen gibt oder nicht.

    **Der Endpunkt existiert wegen einer stillen Antwort:** auf Level 0 oder 1 liefert
    `generate` eine leere Liste, und das sieht genauso aus wie „nichts zu empfehlen". Wer
    wissen will, warum, soll es erfahren können, ohne die Spec zu lesen.
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    enabled = grow.autonomy_level >= MIN_AUTONOMY_LEVEL
    return LevelsOut(
        level=grow.autonomy_level,
        recommendations_enabled=enabled,
        minimum_for_recommendations=MIN_AUTONOMY_LEVEL,
        explanation=(
            "Level 2 und höher: die Anlage schlägt Änderungen vor, entscheiden tun Sie."
            if enabled
            else (
                f"Autonomie-Level {grow.autonomy_level}: die Anlage misst und beschreibt, "
                f"schlägt aber nichts vor (§3). Ab Level {MIN_AUTONOMY_LEVEL} entstehen "
                f"Empfehlungen."
            )
        ),
    )
