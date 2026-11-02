"""Endpunkte des AI-Modus (WP-085, Spec §3, §12).

Der Modus hält einen Grow anhand seiner Wachstumsphase selbst auf den Zielwerten. Wie er
das tut, steht in `automation/ai_mode.py`; **was** er tut, beantwortet
`GET /ai-mode/{grow_id}` — als lesbarer Regelsatz, nicht als Blackbox.

Die Endpunkte liegen bewusst nicht unter `/grows/{id}`: das Ein- und Ausschalten
verlangt `admin`, während unter `/grows` die tägliche Arbeit liegt, die `operator`
gehört (§57). Ein eigener Präfix macht diese Grenze in der Rollentabelle ablesbar,
statt sie in einen Endpunkt zu verstecken.
"""

from __future__ import annotations

from dataclasses import fields
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from api.deps import ContextDep, SessionDep
from automation import ai_mode, simulation, target_usage
from automation.models import SimulatedAction
from automation.synthesis import LEADING_METRICS, PID_TUNING_FIELDS, SynthesisConfig
from core.logging import get_logger
from grow.models import Grow

log = get_logger(__name__)

router = APIRouter(prefix="/ai-mode", tags=["ai-mode"])


class PreflightOut(BaseModel):
    """Was dem Start im Weg steht — vollständig, nicht das erste Hindernis."""

    ok: bool
    summary: str
    problems: list[str]
    warnings: list[str]
    phase: str | None
    roles_ok: bool
    missing_roles: list[str]
    missing_sensor_types: list[str]
    safety_missing: bool


class RuleOut(BaseModel):
    name: str
    description: str | None
    enabled: bool
    priority: str
    last_triggered_at: datetime | None


class StateOut(BaseModel):
    """Die Antwort auf „was tut der Modus gerade"."""

    enabled: bool
    dry_run: bool
    autonomy_level: int
    phase: str | None
    phase_day: int | None
    planned_days: int | None
    targets: dict[str, dict[str, float]]
    """Die **für heute interpolierten** Zielwerte, nicht die rohen aus der Phase.
    Genau danach wird geregelt."""

    rules: list[RuleOut]
    notes: list[str]
    advance_due: bool
    advance_hint: str | None
    leading_metric: str


class ModeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    config: dict[str, Any] | None = Field(
        default=None,
        description="Einstellungen des Modus; Aufbau in automation.synthesis.SynthesisConfig",
    )


class ModeOut(BaseModel):
    enabled: bool
    ok: bool
    dry_run: bool
    summary: str
    rules: list[str]
    removed: int
    notes: list[str]
    skipped: list[dict[str, str]]
    problems: list[str]
    warnings: list[str]


async def _grow(session: SessionDep, grow_id: str) -> Grow:
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"kein Grow '{grow_id}'")
    return grow


def _to_out(report: ai_mode.ModeReport) -> ModeOut:
    return ModeOut(
        enabled=report.enabled,
        ok=report.ok,
        dry_run=report.dry_run,
        summary=report.describe(),
        rules=report.rules,
        removed=report.removed,
        notes=report.notes,
        skipped=[{"was": what, "grund": why} for what, why in report.skipped],
        problems=report.problems,
        warnings=report.warnings,
    )


@router.get("/{grow_id}", response_model=StateOut, summary="Was der Modus gerade tut")
async def read_state(grow_id: str, session: SessionDep, context: ContextDep) -> StateOut:
    grow = await _grow(session, grow_id)
    state = await ai_mode.state(session, grow, context.clock.now(), context.settings.zone)
    return StateOut(
        enabled=state.enabled,
        dry_run=state.dry_run,
        autonomy_level=state.autonomy_level,
        phase=state.phase,
        phase_day=state.phase_day,
        planned_days=state.planned_days,
        targets=state.targets,
        rules=[RuleOut(**rule) for rule in state.rules],
        notes=state.notes,
        advance_due=state.advance_due,
        advance_hint=state.advance_hint,
        leading_metric=state.leading_metric,
    )


class QuantityUsageOut(BaseModel):
    """Eine Zeile der Tabelle „Zielwerte für heute" (Konzept Abschnitt 4.1) — was
    AutoFlower für diese Messgrösse tatsächlich tut, aus echten Geräten und Regeln
    abgeleitet, nicht aus einer festen Liste (WP-376a, ersetzt `GEREGELT` im Frontend)."""

    quantity: str
    label: str
    controlled: bool
    controlling_roles: list[str]
    device_ids: list[str]
    explanation: str


@router.get(
    "/{grow_id}/target-usage",
    response_model=list[QuantityUsageOut],
    summary="Was AutoFlower für jede Messgrösse heute tatsächlich tut",
)
async def read_target_usage(
    grow_id: str, session: SessionDep, context: ContextDep
) -> list[QuantityUsageOut]:
    """Ersetzt die feste Frontend-Liste `GEREGELT` (WP-376a Punkt 3, Konzept 4.1).

    Betrachtet werden die Messgrössen der **heute** gültigen Zielwerte
    (`automation.ai_mode.state`); für jede wird aus echten, eingeschalteten Geräten und
    tatsächlich aktiven Regeln abgeleitet, ob und wodurch AutoFlower sie steuert — siehe
    `automation.target_usage`.
    """
    grow = await _grow(session, grow_id)
    state = await ai_mode.state(session, grow, context.clock.now(), context.settings.zone)
    usage = await target_usage.usage_for(session, grow, state.targets)
    return [
        QuantityUsageOut(
            quantity=entry.quantity,
            label=entry.label,
            controlled=entry.controlled,
            controlling_roles=[role.value for role in entry.controlling_roles],
            device_ids=entry.device_ids,
            explanation=entry.explanation,
        )
        for entry in usage
    ]


@router.get("/{grow_id}/preflight", response_model=PreflightOut, summary="Kann der Modus starten")
async def read_preflight(grow_id: str, session: SessionDep) -> PreflightOut:
    """Dieselbe Prüfung, die auch das Einschalten macht — nur ohne einzuschalten.

    Damit lässt sich eine Einrichtung fertigstellen, bevor jemand auf den Schalter
    drückt und einen Fehler bekommt.
    """
    grow = await _grow(session, grow_id)
    check = await ai_mode.preflight(session, grow)
    return PreflightOut(
        ok=check.ok,
        summary=check.describe(),
        problems=check.problems,
        warnings=check.warnings,
        phase=check.phase.name if check.phase is not None else None,
        roles_ok=check.roles.ok if check.roles is not None else False,
        missing_roles=(
            [role.value for role in check.roles.missing_required] if check.roles is not None else []
        ),
        missing_sensor_types=check.missing_sensor_types,
        safety_missing=check.safety_missing,
    )


@router.get("/{grow_id}/preview", response_model=ModeOut, summary="Regelsatz ohne Einschalten")
async def preview(grow_id: str, session: SessionDep, context: ContextDep) -> ModeOut:
    """Was der Modus **täte**, ohne etwas anzulegen.

    Der Unterschied zum Trockenlauf: dort liegen die Regeln in der Datenbank und sind
    nur abgeschaltet. Hier wird nichts gespeichert — die Vorschau ist folgenlos.
    """
    grow = await _grow(session, grow_id)
    result = await ai_mode.build(session, grow, context.clock.now())
    return ModeOut(
        enabled=grow.ai_mode_enabled,
        ok=True,
        dry_run=True,
        summary=result.describe(),
        rules=[rule.describe() for rule in result.rules],
        removed=0,
        notes=result.notes,
        skipped=[{"was": what, "grund": why} for what, why in result.skipped],
        problems=[],
        warnings=[],
    )


@router.put("/{grow_id}", response_model=ModeOut, summary="Modus ein- oder ausschalten")
async def set_mode(
    grow_id: str, payload: ModeIn, session: SessionDep, context: ContextDep
) -> ModeOut:
    """Einschalten prüft vorher und **verweigert mit Bericht**, statt loszulaufen.

    Ein Modus, der startet und erst hinterher merkt, dass es nichts zu regeln gab, ist
    schlimmer als einer, der nicht startet: er sieht aus, als täte er etwas.
    """
    grow = await _grow(session, grow_id)
    if payload.config is not None:
        grow.ai_mode_config = payload.config

    now = context.clock.now()
    if payload.enabled:
        report = await ai_mode.enable(session, grow, now)
    else:
        report = await ai_mode.disable(session, grow, now)

    if not report.ok:
        # Kein 4xx: der Bericht **ist** die Antwort, und er enthält mehr als ein
        # Fehlertext. Ein 409 mit einer Liste im `detail` zwingt die Oberfläche, den
        # Fehlerfall anders zu lesen als den Erfolgsfall — für dieselbe Auskunft.
        await session.rollback()
        return _to_out(report)

    await session.commit()
    return _to_out(report)


@router.post("/{grow_id}/rebuild", response_model=ModeOut, summary="Regelsatz neu bauen")
async def rebuild(grow_id: str, session: SessionDep, context: ContextDep) -> ModeOut:
    """Nach einer Änderung an Zielwerten, Geräten oder Rollen.

    Beim Phasenwechsel geschieht das von selbst (`POST /grows/{id}/phases/activate`).
    """
    grow = await _grow(session, grow_id)
    report = await ai_mode.rebuild(session, grow, context.clock.now())
    if not report.ok:
        await session.rollback()
        return _to_out(report)
    await session.commit()
    return _to_out(report)


class LeadingMetricIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    leading_metric: Literal[LEADING_METRICS]  # type: ignore[valid-type]


@router.put(
    "/{grow_id}/leading-metric",
    response_model=ModeOut,
    summary="Wonach die Feuchte geführt wird umstellen (VPD oder Temperatur+Feuchte)",
)
async def set_leading_metric(
    grow_id: str, payload: LeadingMetricIn, session: SessionDep, context: ContextDep
) -> ModeOut:
    """Eigener, schlanker Endpunkt statt `PUT /{grow_id}` (WP-471): jener verlangt

    `enabled` als Pflichtfeld und durchläuft immer den vollen Ein-/Ausschalt-Preflight —
    für eine einzelne Einstellung, die auch bei laufendem Modus geändert werden soll, ist
    das der falsche Weg.
    """
    grow = await _grow(session, grow_id)
    report = await ai_mode.set_leading_metric(
        session, grow, payload.leading_metric, context.clock.now()
    )
    if not report.ok:
        await session.rollback()
        return _to_out(report)
    await session.commit()
    return _to_out(report)


class PidTuningOut(BaseModel):
    """Die aktuell wirksamen Regler-Beiwerte (WP-479) — gesetzte Werte aus
    `Grow.ai_mode_config`, sonst die Vorgabe aus `SynthesisConfig`. Ein Formular soll
    immer etwas zum Anzeigen haben, auch wenn der Benutzer noch nie etwas geändert hat."""

    temperature_kp: float
    temperature_ki: float
    temperature_kd: float
    temperature_deadband: float
    temperature_tolerance: float
    humidity_kp: float
    humidity_ki: float
    humidity_kd: float
    humidity_deadband: float
    humidity_tolerance: float
    humidity_confirm_cycles: int


class PidTuningIn(BaseModel):
    """Nur die tatsächlich geänderten Felder mitschicken — alle optional, wie bei
    `DeviceUpdate` (Teiländerung)."""

    model_config = ConfigDict(extra="forbid")

    temperature_kp: float | None = Field(default=None, ge=0.0)
    temperature_ki: float | None = Field(default=None, ge=0.0)
    temperature_kd: float | None = Field(default=None, ge=0.0)
    temperature_deadband: float | None = Field(default=None, ge=0.0)
    temperature_tolerance: float | None = Field(default=None, ge=0.0)
    humidity_kp: float | None = Field(default=None, ge=0.0)
    humidity_ki: float | None = Field(default=None, ge=0.0)
    humidity_kd: float | None = Field(default=None, ge=0.0)
    humidity_deadband: float | None = Field(default=None, ge=0.0)
    humidity_tolerance: float | None = Field(default=None, ge=0.0)
    humidity_confirm_cycles: int | None = Field(default=None, ge=0)


_SYNTHESIS_DEFAULTS = {f.name: f.default for f in fields(SynthesisConfig)}


@router.get(
    "/{grow_id}/pid-tuning",
    response_model=PidTuningOut,
    summary="Aktuell wirksame Regler-Beiwerte (Temperatur und Feuchte)",
)
async def read_pid_tuning(grow_id: str, session: SessionDep) -> PidTuningOut:
    grow = await _grow(session, grow_id)
    config = dict(grow.ai_mode_config)
    return PidTuningOut(
        **{field: config.get(field, _SYNTHESIS_DEFAULTS[field]) for field in PID_TUNING_FIELDS}
    )


class SimulationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


class SimulationOut(BaseModel):
    """Zustand des Simulationsmodus (WP-474b)."""

    enabled: bool
    ran_until: datetime | None
    """Bis wohin gerechnet wurde. Beim Einschalten auf „jetzt" gesetzt — der Modus holt
    **keine** alte Historie nach, er läuft ab dem Einschalten vorwärts."""

    recorded: int
    """Wie viele simulierte Schaltungen bisher aufgezeichnet sind."""


@router.get(
    "/{grow_id}/simulation",
    response_model=SimulationOut,
    summary="Simulationsmodus: Zustand ansehen",
)
async def get_simulation(grow_id: str, session: SessionDep) -> SimulationOut:
    grow = await _grow(session, grow_id)
    recorded = await session.scalar(
        select(func.count()).select_from(SimulatedAction).where(SimulatedAction.grow_id == grow_id)
    )
    return SimulationOut(
        enabled=grow.simulation_enabled,
        ran_until=grow.simulation_ran_until,
        recorded=int(recorded or 0),
    )


@router.put(
    "/{grow_id}/pid-tuning",
    response_model=ModeOut,
    summary="Regler-Beiwerte ändern (Temperatur und/oder Feuchte)",
)
async def set_pid_tuning(
    grow_id: str, payload: PidTuningIn, session: SessionDep, context: ContextDep
) -> ModeOut:
    """Eigener, schlanker Endpunkt statt `PUT /{grow_id}` (WP-479) — derselbe Grund wie
    bei `leading-metric`: ein Feintuning-Wert soll auch bei laufendem Modus wirken,
    ohne den vollen Ein-/Ausschalt-Preflight zu durchlaufen."""
    grow = await _grow(session, grow_id)
    values = payload.model_dump(exclude_none=True)
    try:
        report = await ai_mode.set_pid_tuning(session, grow, values, context.clock.now())
    except ValueError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error
    if not report.ok:
        await session.rollback()
        return _to_out(report)
    await session.commit()
    return _to_out(report)


@router.put(
    "/{grow_id}/simulation",
    response_model=SimulationOut,
    summary="Simulationsmodus ein- oder ausschalten (rechnet mit, schaltet nichts)",
)
async def set_simulation(
    grow_id: str, payload: SimulationIn, session: SessionDep, context: ContextDep
) -> SimulationOut:
    """Mitrechnen, was die Klima-Automatik täte — ohne dass etwas geschaltet wird.

    **Unabhängig von `enabled` (dem AI-Modus) und von der Autonomiestufe**, und das ist
    der Zweck: der Betreiber fährt seine Anlage mit einem Referenzgerät und will den
    Vergleich sehen, ohne die Geräte abzugeben. Es gibt von der Simulation keinen Weg zur
    Hardware (`automation/simulation.py`), deshalb braucht dieser Schalter auch keine der
    Schranken, die das Ein- und Ausschalten des echten Modus hat.
    """
    grow = await _grow(session, grow_id)
    await simulation.set_enabled(grow, payload.enabled, context.clock.now())
    await session.commit()
    return await get_simulation(grow_id, session)
