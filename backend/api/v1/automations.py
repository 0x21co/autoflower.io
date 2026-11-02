"""Endpunkte für Automationen (Spec §18, §44).

**Kein Ausführungs-Endpunkt.** Die Engine erzeugt Vorschläge; ausgeführt werden sie vom
Actuation Gateway hinter der Safety Policy Engine (ADR-0004, WP-012).

Der wichtigste Endpunkt hier ist `POST /automations/evaluate`: er rechnet die Regeln
gegen den aktuellen Zustand durch und liefert **auch die nicht angewandten Regeln mit
Grund**. „Warum passiert nichts" ist die häufigste Frage an eine Automationsengine, und
sie muss ohne Logsuche beantwortbar sein.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select

from api.deps import ContextDep, SessionDep
from automation import consistency
from automation.engine import EvaluationResult, RuleEngine
from automation.lighting import schedule_from
from automation.models import Automation
from automation.models import Priority as PriorityColumn
from automation.rules import Priority, Rule, rule_from_row, rule_to_columns
from automation.safety import SafetyPolicy
from devices.models import Device
from grow.models import Grow, GrowPhase
from grow.queries import current_phase
from sensors.metrics import DerivedMetricsEngine

router = APIRouter(prefix="/automations", tags=["automations"])


def get_rule_engine(session: SessionDep, context: ContextDep) -> RuleEngine:
    return RuleEngine(
        session=session,
        clock=context.clock,
        devices=context.devices,
        metrics=DerivedMetricsEngine(
            session=session,
            clock=context.clock,
            stability_cache=context.stability_cache,
            tz=context.settings.zone,
        ),
        zone=context.settings.zone,
    )


EngineDep = Annotated[RuleEngine, Depends(get_rule_engine)]


class AutomationIn(BaseModel):
    """Anlage einer Automation.

    Die Regel selbst wird gegen `automation.rules.Rule` geprüft — dort greift auch die
    Hysterese-Pflicht aus Spec §19.
    """

    model_config = ConfigDict(extra="forbid")

    grow_id: str | None = None
    """`None` für eine Regel, die für alle Grows gilt."""

    rule: Rule


class AutomationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule: Rule | None = None
    enabled: bool | None = None


class AutomationOut(BaseModel):
    id: str
    grow_id: str | None
    rule: Rule
    description_line: str
    """Einzeiler für Protokoll und Oberfläche."""

    last_triggered_at: datetime | None
    trigger_count: int


def _to_out(row: Automation) -> AutomationOut:
    rule = rule_from_row(row)
    return AutomationOut(
        id=row.id,
        grow_id=row.grow_id,
        rule=rule,
        description_line=rule.describe(),
        last_triggered_at=row.last_triggered_at,
        trigger_count=row.trigger_count,
    )


async def _reject_pid_on_non_dimmable_device(session: SessionDep, rule: Rule) -> None:
    """PID-Regler ergeben nur an Geräten mit stetigem Ausgang einen Sinn (Spec §20).

    Ein ON/OFF-Relais kennt kein „halb" — `devices.driver.set_state` rundet jeden
    Zwischenwert auf 0 oder 100, bevor er die Hardware erreicht. Der PID-Regler
    vergleicht danach seinen eigenen, gebrochenen Sollwert mit diesem gerundeten
    Ist-Wert, hält seinen Integrator dadurch dauerhaft an (`automation/pid.py`,
    `FOLLOW_TOLERANCE`) und lässt das Gerät zwischen 0 % und 100 % pendeln, ohne
    dass das je als Fehler auffällt. `automation/synthesis.py` weicht deshalb für
    `ControlMode.ON_OFF`-Geräte schon auf eine Hysterese-Regel aus — dieselbe
    Prüfung fehlte hier, dem einzigen Weg, eine Regel von Hand oder über eine
    andere Stelle als die Synthese anzulegen.
    """
    if rule.action.pid is None or rule.action.device is None:
        return
    device = await session.get(Device, rule.action.device)
    if device is not None and not device.is_dimmable:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Gerät '{device.id}' ist nicht dimmbar (control_mode="
                f"'{device.control_mode.value}') und kann keinem PID-Regler "
                "folgen — stattdessen eine Schwellwert-/Hysterese-Regel anlegen "
                "(Spec §19)."
            ),
        )


def _apply(row: Automation, rule: Rule) -> None:
    for key, value in rule_to_columns(rule).items():
        setattr(row, key, value)
    row.priority = PriorityColumn(rule.priority.value)


@router.get("", response_model=list[AutomationOut], summary="Automationen auflisten")
async def list_automations(
    session: SessionDep, grow_id: str | None = None, enabled: bool | None = None
) -> list[AutomationOut]:
    query = select(Automation).order_by(Automation.name)
    if grow_id is not None:
        query = query.where((Automation.grow_id == grow_id) | (Automation.grow_id.is_(None)))
    if enabled is not None:
        query = query.where(Automation.enabled.is_(enabled))
    return [_to_out(row) for row in (await session.scalars(query)).all()]


@router.post(
    "",
    response_model=AutomationOut,
    status_code=status.HTTP_201_CREATED,
    summary="Automation anlegen",
)
async def create_automation(payload: AutomationIn, session: SessionDep) -> AutomationOut:
    await _reject_pid_on_non_dimmable_device(session, payload.rule)
    row = Automation(grow_id=payload.grow_id, name=payload.rule.name)
    _apply(row, payload.rule)
    session.add(row)
    await session.commit()
    return _to_out(row)


class ProposedActionOut(BaseModel):
    """Ein Vorschlag der Engine im Format aus Spec §2."""

    device_id: str
    from_output: float
    output: float
    power: bool
    reason: str
    automation_name: str
    automation_id: str | None
    priority: Priority
    trigger_value: float | None
    inputs: dict[str, Any]
    expires_at: datetime | None
    line: str
    """Einzeiler wie in Spec §2: `exhaust-main 40 % → 70 % · Grund · Automation`."""


class SkippedRuleOut(BaseModel):
    automation_id: str | None
    automation_name: str
    reason: str
    detail: str | None


class EvaluationOut(BaseModel):
    """Ergebnis eines Probelaufs."""

    evaluated_at: datetime | None
    actions: list[ProposedActionOut]
    skipped: list[SkippedRuleOut]
    """Die nicht angewandten Regeln **mit Grund** — damit „warum passiert nichts"
    ohne Logsuche beantwortbar ist."""


def _to_evaluation(result: EvaluationResult) -> EvaluationOut:
    return EvaluationOut(
        evaluated_at=result.evaluated_at,
        actions=[
            ProposedActionOut(
                device_id=action.device_id,
                from_output=action.from_output,
                output=action.output,
                power=action.power,
                reason=action.reason,
                automation_name=action.automation_name,
                automation_id=action.automation_id,
                priority=action.priority,
                trigger_value=action.trigger_value,
                inputs=action.inputs,
                expires_at=action.expires_at,
                line=action.describe(),
            )
            for action in result.actions
        ],
        skipped=[
            SkippedRuleOut(
                automation_id=item.automation_id,
                automation_name=item.automation_name,
                reason=item.skip.value,
                detail=item.detail,
            )
            for item in result.skipped
        ],
    )


@router.post("/evaluate", response_model=EvaluationOut, summary="Regeln jetzt durchrechnen")
async def evaluate(grow_id: str, engine: EngineDep) -> EvaluationOut:
    """Rechnet alle Regeln gegen den aktuellen Zustand durch, **ohne zu schalten**.

    Ausgeführt wird nichts: die Engine erzeugt Vorschläge, das Actuation Gateway führt
    sie aus (ADR-0004, WP-012).
    """
    return _to_evaluation(await engine.evaluate(grow_id))


class PreviewRequest(BaseModel):
    """Probelauf einer noch nicht gespeicherten Regel."""

    model_config = ConfigDict(extra="forbid")

    grow_id: str
    rule: Rule


@router.post("/preview", response_model=EvaluationOut, summary="Regel vor dem Speichern prüfen")
async def preview(payload: PreviewRequest, engine: EngineDep, session: SessionDep) -> EvaluationOut:
    """Rechnet eine ungespeicherte Regel gegen den aktuellen Zustand.

    Ohne Cooldown: ein Probelauf soll nicht am Cooldown der letzten echten Aktion
    hängen.
    """
    await _reject_pid_on_non_dimmable_device(session, payload.rule)
    state = await engine.collect_state(payload.grow_id)
    return _to_evaluation(engine.evaluate_rules([(None, payload.rule)], state))


class FindingOut(BaseModel):
    """Ein Befund der Logikprüfung (WP-298)."""

    severity: consistency.Severity
    code: str
    message: str
    rule_names: list[str]


class ConsistencyCheckOut(BaseModel):
    """Ergebnis der Logikprüfung über den ganzen Regelsatz eines Grows."""

    findings: list[FindingOut]
    checked_rules: int
    phase_name: str | None


@router.get(
    "/consistency-check",
    response_model=ConsistencyCheckOut,
    summary="Regelsatz, Sicherheitsgrenzen und Lichtpläne gegeneinander prüfen",
)
async def consistency_check(grow_id: str, session: SessionDep) -> ConsistencyCheckOut:
    """Prüft, ob Regeln, Sicherheitsgrenzen und Lichtpläne **zusammen** Sinn ergeben.

    Anders als `/evaluate`: hier fliesst kein aktueller Messwert ein. Geprüft wird die
    Konfiguration selbst — widersprüchliche Regeln auf demselben Gerät, Zielwerte
    jenseits der Sicherheitsgrenzen, auffällig knappe Hysteresen und Ähnliches (siehe
    `automation.consistency`).
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    rows = (
        await session.scalars(
            select(Automation).where(
                (Automation.grow_id == grow_id) | (Automation.grow_id.is_(None))
            )
        )
    ).all()
    rules = [(row.name, rule_from_row(row)) for row in rows]

    safety = SafetyPolicy.from_json(dict(grow.safety_limits)).limits

    phase = await current_phase(session, grow_id)
    phase_targets = dict(phase.targets) if phase is not None else None

    phase_rows = (
        await session.scalars(select(GrowPhase).where(GrowPhase.grow_id == grow_id))
    ).all()

    def _hat_lichtplan(light_schedule: object) -> bool:
        # **`schedule_from` wirft absichtlich bei einem unlesbaren Plan** (siehe dessen
        # Docstring) — hier ist genau das kein Fehler, sondern dieselbe Aussage wie ein
        # leerer Plan: diese Phase hat keinen auswertbaren Lichtplan. Ohne den Fang
        # stürzte die Logikprüfung an einer Phase mit einem alten, nicht mehr lesbaren
        # Eintrag (z. B. `{"on": "off", "off": "off"}`) mit 500 ab — gefunden auf
        # `site-001` beim ersten echten Aufruf nach WP-298 (WP-315).
        try:
            return schedule_from(light_schedule) is not None
        except ValueError:
            return False

    phases_with_light_schedule = {
        row.name for row in phase_rows if _hat_lichtplan(row.light_schedule)
    }

    devices_by_role: dict[str, list[str]] = {}
    device_rows = (
        await session.scalars(
            select(Device).where(
                Device.grow_id == grow_id, Device.enabled.is_(True), Device.role.is_not(None)
            )
        )
    ).all()
    for device in device_rows:
        if device.role is not None:
            devices_by_role.setdefault(device.role.value, []).append(device.id)

    findings = consistency.check_rules(
        rules,
        safety,
        phase_targets=phase_targets,
        phase_name=phase.name if phase is not None else None,
        phases_with_light_schedule=phases_with_light_schedule,
        devices_by_role=devices_by_role,
    )
    return ConsistencyCheckOut(
        findings=[
            FindingOut(
                severity=finding.severity,
                code=finding.code,
                message=finding.message,
                rule_names=list(finding.rule_names),
            )
            for finding in findings
        ],
        checked_rules=len(rules),
        phase_name=phase.name if phase is not None else None,
    )


@router.get("/{automation_id}", response_model=AutomationOut, summary="Einzelne Automation")
async def get_automation(automation_id: str, session: SessionDep) -> AutomationOut:
    row = await session.get(Automation, automation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Automation unbekannt")
    return _to_out(row)


@router.patch("/{automation_id}", response_model=AutomationOut, summary="Automation ändern")
async def update_automation(
    automation_id: str, payload: AutomationUpdate, session: SessionDep
) -> AutomationOut:
    row = await session.get(Automation, automation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Automation unbekannt")
    if payload.rule is not None:
        await _reject_pid_on_non_dimmable_device(session, payload.rule)
        row.name = payload.rule.name
        _apply(row, payload.rule)
    if payload.enabled is not None:
        row.enabled = payload.enabled
    await session.commit()
    return _to_out(row)


@router.delete(
    "/{automation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Automation entfernen",
)
async def delete_automation(automation_id: str, session: SessionDep) -> Response:
    row = await session.get(Automation, automation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Automation unbekannt")
    await session.delete(row)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class ResetResult(BaseModel):
    cleared: int


@router.post(
    "/{automation_id}/reset-cooldown",
    response_model=ResetResult,
    summary="Cooldown zurücksetzen",
)
async def reset_cooldown(automation_id: str, session: SessionDep) -> ResetResult:
    """Setzt den Cooldown einer Regel zurück.

    Praktisch beim Einrichten: sonst muss man nach jeder Änderung fünf Minuten warten,
    um zu sehen, ob die Regel greift.
    """
    row = await session.get(Automation, automation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Automation unbekannt")
    row.last_triggered_at = None
    await session.commit()
    return ResetResult(cleared=1)
