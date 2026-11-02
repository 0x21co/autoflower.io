"""Endpunkte des Automatisierungs-Wizards (WP-299, Spec §3, §12).

Geführte Ersteinrichtung der Automation, **nachdem** Grow, Sensoren und Geräte schon
stehen (anders als der abgelehnte allgemeine Setup-Wizard WP-047) — hier geht es
ausschliesslich um Regeln, nicht um die Erstinbetriebnahme insgesamt). Die Vorschläge
kommen aus derselben Rechnung wie der AI-Modus (`automation.wizard.suggest`, siehe
dessen Modulkopf), werden aber **nicht** gespeichert — das entscheidet der Benutzer
mit `POST .../apply`, Regel für Regel wie im gewohnten Editor.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.deps import ContextDep, SessionDep
from automation import ai_mode, consistency, wizard
from automation.models import Automation
from automation.models import Priority as PriorityColumn
from automation.rules import Rule, rule_from_row, rule_to_columns
from automation.safety import SafetyPolicy
from devices.models import Device
from grow.models import Grow

router = APIRouter(prefix="/automation-wizard", tags=["automation-wizard"])


async def _grow(session: SessionDep, grow_id: str) -> Grow:
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"kein Grow '{grow_id}'")
    return grow


async def _device_conflict_warnings(
    session: SessionDep, grow: Grow, suggested: list[Rule]
) -> list[str]:
    """Warnt, wenn ein vorgeschlagener Regelsatz ein Gerät beansprucht, das schon
    von einer anderen aktiven Automation gesteuert wird (WP-364).

    **Warum das hier steht, nicht erst im Regel-Editor.** Der Wizard ist genau die
    Stelle, an der jemand einen Vorschlag annimmt, weil er dem Vorschlag vertraut —
    „das System hat das empfohlen, also verbessert es etwas" (Vorfall auf `site-001`,
    2026-09-15). Zwei fachlich unabhängige Regeln auf demselben Gerät kämpfen zur
    Laufzeit gegeneinander (siehe `automation.consistency._check_same_device_conflicts`);
    das erst beim manuellen Aufruf von `/automations/consistency-check` zu zeigen wäre
    zu spät — den ruft niemand an, der gerade zwei Empfehlungen hintereinander
    annimmt. Reine Prüfung, blockiert nichts (siehe `automation.consistency`-Modulkopf)
    — der Benutzer entscheidet weiterhin selbst, welche Vorschläge er anlegt.
    """
    existing_rows = (
        await session.scalars(
            select(Automation).where(
                (Automation.grow_id == grow.id) | (Automation.grow_id.is_(None))
            )
        )
    ).all()
    combined = [(row.name, rule_from_row(row)) for row in existing_rows] + [
        (rule.name, rule) for rule in suggested
    ]
    safety = SafetyPolicy.from_json(dict(grow.safety_limits)).limits
    suggested_names = {rule.name for rule in suggested}
    devices_by_role: dict[str, list[str]] = {}
    device_rows = (
        await session.scalars(
            select(Device).where(
                Device.grow_id == grow.id, Device.enabled.is_(True), Device.role.is_not(None)
            )
        )
    ).all()
    for device in device_rows:
        if device.role is not None:
            devices_by_role.setdefault(device.role.value, []).append(device.id)
    return [
        finding.message
        for finding in consistency.check_rules(combined, safety, devices_by_role=devices_by_role)
        if finding.code == "same_device_multiple_rules"
        and suggested_names.intersection(finding.rule_names)
    ]


class RuleSuggestionOut(BaseModel):
    """Ein vorgeschlagener Regelsatz-Eintrag, wie er im Editor vorausgefüllt wird."""

    rule: Rule
    description_line: str


class WizardSuggestionsOut(BaseModel):
    """Was der Wizard vorschlägt, und was seiner Vollständigkeit im Weg steht.

    `ok=False` blockiert nichts — die Rollen, die besetzt sind, bekommen trotzdem
    einen Vorschlag (`rules`); `problems` sagt nur, welche Rollen dafür noch fehlen."""

    ok: bool
    phase_name: str | None
    problems: list[str]
    warnings: list[str]
    rules: list[RuleSuggestionOut]
    notes: list[str]


@router.get(
    "/{grow_id}/suggestions",
    response_model=WizardSuggestionsOut,
    summary="Regelvorschläge aus Phase, Zielwerten und vorhandenen Geräten",
)
async def suggestions(
    grow_id: str, session: SessionDep, context: ContextDep
) -> WizardSuggestionsOut:
    grow = await _grow(session, grow_id)
    check = await ai_mode.preflight(session, grow)
    result = await wizard.suggest(session, grow, context.clock.now())
    device_conflicts = await _device_conflict_warnings(session, grow, result.rules)
    return WizardSuggestionsOut(
        ok=check.ok,
        phase_name=check.phase.name if check.phase is not None else None,
        problems=check.problems,
        warnings=[*check.warnings, *device_conflicts],
        rules=[
            RuleSuggestionOut(rule=rule, description_line=rule.describe()) for rule in result.rules
        ],
        notes=result.notes,
    )


class ApplyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: Annotated[list[Rule], Field(min_length=1)]
    """Die vom Benutzer ausgewählten und ggf. angepassten Vorschläge — jede wird zu
    einer eigenständigen Automation, genau wie eine von Hand angelegte."""


class CreatedRuleOut(BaseModel):
    id: str
    name: str
    description_line: str


@router.post(
    "/{grow_id}/apply",
    response_model=list[CreatedRuleOut],
    status_code=status.HTTP_201_CREATED,
    summary="Ausgewählte Vorschläge als Regeln anlegen",
)
async def apply(grow_id: str, payload: ApplyIn, session: SessionDep) -> list[CreatedRuleOut]:
    """Legt die ausgewählten Vorschläge als Regeln an — **serverseitig idempotent**
    (WP-376a, WORKPLAN-Punkt 9, Konzept Abschnitt 9: „eine Knopfsperre allein reicht
    nicht").

    **Idempotenzschlüssel: `(grow_id, rule.name)`.** Nicht der volle Regelinhalt, aus
    zwei Gründen: Erstens ist der Name laut `automation.wizard` (`WIZARD_PREFIX`) bereits
    die vom Benutzer sichtbare, stabile Kennung eines Vorschlags — `vorschlag:<label>` —
    bis er ihn ausdrücklich umbenennt; ein zweiter Aufruf mit demselben Zustand liefert
    denselben Namen für dieselbe Regel. Zweitens ist der Name schon heute eindeutig pro
    Grow (`Automation` hat keine weitere natürliche eindeutige Kennung für „dieselbe
    Regel wie vorhin", und der Name ist genau das Feld, an dem ein Benutzer eine
    tatsächlich gewollte Änderung sichtbar macht, indem er ihn ändert). Ändert sich der
    Inhalt einer Regel bei gleichem Namen (z. B. eine Schwelle im Editor angepasst, bevor
    „Übernehmen" ein zweites Mal gedrückt wird), wird das als **derselbe** Vorschlag
    behandelt und nicht dupliziert — wer den Inhalt ändern will, ohne einen zweiten
    Regelsatz zu bekommen, kann das über `PATCH /automations/{id}` im gewohnten Editor
    tun, sobald die Regel angelegt ist.

    Ein zweiter Aufruf mit gleichem `grow_id` und gleichen Regelnamen legt daher **keine**
    zweite Zeile an — er liefert dieselbe (unverändert gelassene) Zeile zurück, als wäre
    sie gerade erst angelegt worden.
    """
    grow = await _grow(session, grow_id)
    existing_by_name = {
        row.name: row
        for row in (
            await session.scalars(select(Automation).where(Automation.grow_id == grow.id))
        ).all()
    }

    created: list[Automation] = []
    for rule in payload.rules:
        row = existing_by_name.get(rule.name)
        if row is None:
            row = Automation(grow_id=grow.id, name=rule.name)
            for key, value in rule_to_columns(rule).items():
                setattr(row, key, value)
            row.priority = PriorityColumn(rule.priority.value)
            session.add(row)
            existing_by_name[rule.name] = row
        created.append(row)
    await session.commit()
    return [
        CreatedRuleOut(id=row.id, name=row.name, description_line=rule_from_row(row).describe())
        for row in created
    ]
