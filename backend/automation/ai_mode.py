"""Der AI-Modus als Betriebsart (WP-085, Spec §3, §12, §16, §49, §56).

Hier wird zusammengesetzt, was WP-082 bis WP-084 gebaut haben: aus der laufenden Phase
(Zielwerte, Rampen, Lichtplan), den Geräterollen und der Synthese entsteht ein Regelsatz,
und der wird als ganz gewöhnliche `Automation`-Zeilen abgelegt. Ab da läuft alles über
den Weg, den es schon gibt — Rule Engine, Safety Policy, Actuation Gateway, Audit.

**Es entsteht kein zweiter Pfad zur Hardware.** Dieses Modul schaltet nichts.

## Vier Eigenschaften, auf die man sich verlassen können muss

* **Der Modus startet nicht blind.** `preflight` prüft Phase, Rollen, Sensoren und
  Sicherheitsgrenzen und **verweigert mit Bericht**, statt loszulaufen und später
  festzustellen, dass es nichts zu regeln gab.
* **Von Hand angelegte Regeln bleiben unangetastet.** Ersetzt werden nur die eigenen,
  erkennbar am Namenspräfix `ai:` und am Vermerk in `Automation.extra`.
* **Beim Phasenwechsel wird neu gebaut und der Reglerzustand verworfen.** Ein
  Integralanteil, der noch den alten Sollwert trägt, schiebt den neuen minutenlang
  daneben.
* **Ausfall beendet den Modus nicht.** Er meldet. Ein Modus, der sich bei einem
  Sensorfehler stillschweigend beendet, hinterlässt eine Anlage ohne Regelung *und* ohne
  Meldung — schlechter als beides.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from automation import consistency
from automation.models import Automation
from automation.models import Priority as RowPriority
from automation.rules import Rule, rule_from_row, rule_to_columns
from automation.safety import SafetyPolicy
from automation.synthesis import (
    LEADING_METRICS,
    PID_TUNING_FIELDS,
    RULE_PREFIX,
    SynthesisConfig,
    SynthesisResult,
    synthesize,
)
from core.logging import get_logger
from devices.roles import RoleReport, devices_for, report_for
from grow.models import EventSource, Grow, GrowEvent, GrowPhase
from grow.queries import active_targets, current_phase, phase_day
from sensors.models import Sensor

log = get_logger(__name__)

UTC_ZONE = ZoneInfo("UTC")
"""Vorgabe, wenn ein Aufrufer keine Zeitzone übergibt (settings.zone, WP-310)."""

MARKER = "ai_mode"
"""Schlüssel in `Automation.extra`, an dem eine synthetisierte Regel erkennbar ist.

Zwei Merkmale statt einem — der Namenspräfix `ai:` **und** dieser Vermerk. Der Name ist
für Menschen da (in jeder Liste sofort sichtbar), der Vermerk fürs Löschen: an einem
Namen zu erkennen, was gelöscht werden darf, ist eine Konvention; an einem Feld ist es
eine Angabe.
"""

DRY_RUN_BELOW_LEVEL = 3
"""Unterhalb dieses Autonomie-Levels erzeugt der Modus Regeln, die **nichts schalten**.

Der Trockenlauf ist kein Sonderfall, sondern der vorgesehene Weg hinein: man will sehen,
was die Anlage täte, bevor man ihr die Geräte gibt (§3, Progressive Autonomy).
"""

REQUIRED_SENSOR_TYPES = ("temperature", "humidity")
"""Ohne diese beiden ist Klimaregelung Raten.

CO2, PPFD und Blatttemperatur sind willkommen, aber nicht Pflicht — ihr Fehlen kostet
Genauigkeit, nicht die Regelbarkeit.
"""


# ── Prüfung vor dem Start ───────────────────────────────────────────────────────


@dataclass
class Preflight:
    """Was dem Start im Weg steht — vollständig, nicht das erste Hindernis.

    Wer eine Anlage einrichtet, will alle offenen Punkte auf einmal sehen und nicht
    fünfmal auf „Einschalten" drücken.
    """

    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    roles: RoleReport | None = None
    phase: GrowPhase | None = None
    missing_sensor_types: list[str] = field(default_factory=list)
    """Dieselbe Liste, aus der `problems` seine "Kein Sensor für ..."-Sätze baut — hier
    zusätzlich strukturiert, damit eine Oberfläche gezielt dorthin verlinken kann, wo
    ein Sensor angelegt wird, statt den Satz nur vorzulesen (WP-311)."""
    safety_missing: bool = False
    """Ob `grow.safety_limits` fehlt — dieselbe Bedingung, aus der `problems` seinen
    Satz "Keine Sicherheitsgrenzen hinterlegt" baut (WP-311)."""

    @property
    def ok(self) -> bool:
        return not self.problems

    def describe(self) -> str:
        if self.ok:
            return "bereit" + (f", {len(self.warnings)} Hinweise" if self.warnings else "")
        return "; ".join(self.problems)


ROLLE_KLARTEXT: dict[str, str] = {
    "exhaust": "Abluft",
    "intake": "Zuluft",
    "circulation": "Umluft",
    "heater": "Heizung",
    "cooler": "Kühlung",
    "humidifier": "Befeuchter",
    "dehumidifier": "Entfeuchter",
    "light": "Licht",
    "pump": "Pumpe",
}
"""Rollennamen, wie sie in einer Meldung an den Benutzer stehen duerfen (WP-110).

Der Code fuehrt sie englisch (`exhaust`), weil sie Teil des Datenmodells sind. In einer
Meldung, die jemand liest, der die Anlage nur benutzt, hat "keine Rolle 'exhaust'
besetzt" nichts verloren — genauso wenig wie ein Paragraf aus der Spezifikation oder ein
API-Pfad.
"""


def _rolle(wert: str) -> str:
    return ROLLE_KLARTEXT.get(wert, wert)


async def preflight(session: AsyncSession, grow: Grow) -> Preflight:
    """Kann der Modus starten, und wenn nein, warum nicht.

    **Warnungen verhindern den Start nicht.** Ein Zelt ohne Heizung ist kein Fehler — es
    regelt eben nur in eine Richtung. Ein Zelt ohne Abluft ist einer.
    """
    result = Preflight()

    phase = await current_phase(session, grow.id)
    result.phase = phase
    if phase is None:
        result.problems.append(
            "Es läuft gerade kein Wachstumsstadium. Der Modus hält die Zielwerte des "
            "aktuellen Stadiums — ohne eines gibt es nichts zu halten. Unter Einstellungen "
            "das passende Stadium starten."
        )
    elif not phase.targets:
        result.problems.append(
            f"Das Stadium '{phase.name}' hat keine Zielwerte. Eine Vorlage bringt welche mit."
        )

    roles = await report_for(session, grow.id)
    result.roles = roles
    for role in roles.missing_required:
        result.problems.append(f"Kein eingeschaltetes Gerät für {_rolle(role.value)} vorhanden.")
    if roles.missing_optional:
        result.warnings.append(
            "Ohne "
            + ", ".join(_rolle(role.value) for role in roles.missing_optional)
            + " kann der Modus nur in eine Richtung gegensteuern."
        )
    if roles.unassigned_devices:
        result.warnings.append(
            f"{len(roles.unassigned_devices)} Gerät(e) ohne zugewiesene Aufgabe werden vom "
            f"Modus nicht verwendet: {', '.join(roles.unassigned_devices)}"
        )

    missing = await _missing_sensor_types(session, grow.id)
    result.missing_sensor_types = missing
    for sensor_type in missing:
        result.problems.append(f"Kein Sensor für {sensor_type}, der Messwerte liefert.")

    if not grow.safety_limits:
        result.safety_missing = True
        result.problems.append(
            "Keine Sicherheitsgrenzen hinterlegt. Sie begrenzen, wie weit Geräte geregelt "
            "werden dürfen — unter Einstellungen → Sicherheit festlegen."
        )

    result.warnings.append("Bewässerung bleibt in Ihrer Hand: der Modus schaltet keine Pumpe.")
    if grow.autonomy_level < DRY_RUN_BELOW_LEVEL:
        result.warnings.append(
            "Testbetrieb: die Regeln werden erzeugt und angezeigt, geschaltet wird nichts. "
            "Umstellbar unter Einstellungen → Sicherheit."
        )
    return result


async def _missing_sensor_types(session: AsyncSession, grow_id: str) -> list[str]:
    """Welche Pflichtgrösse kein Sensor liefert.

    Geprüft wird nicht nur, **ob** ein Sensor angelegt ist, sondern ob er je einen Wert
    geliefert hat (`last_seen_at`). Ein eingetragener, nie verbundener Sensor ist der
    Fall, den man sonst erst bemerkt, wenn nichts geregelt wird.
    """
    missing: list[str] = []
    for sensor_type in REQUIRED_SENSOR_TYPES:
        seen = await session.scalar(
            select(Sensor.id)
            .where(
                Sensor.grow_id == grow_id,
                Sensor.sensor_type_id == sensor_type,
                Sensor.enabled.is_(True),
                Sensor.last_seen_at.is_not(None),
            )
            .limit(1)
        )
        if seen is None:
            missing.append(sensor_type)
    return missing


# ── Regelsatz bauen und ablegen ─────────────────────────────────────────────────


def config_from(raw: dict[str, Any]) -> SynthesisConfig:
    """Liest `Grow.ai_mode_config`. Unbekannte Felder werden ignoriert, nicht geworfen.

    Eine Konfiguration aus einer älteren Fassung soll den Modus nicht blockieren — sie
    ist eine Einstellung, keine Sicherheitsangabe.
    """
    known = set(SynthesisConfig.__dataclass_fields__)
    return SynthesisConfig(**{key: value for key, value in raw.items() if key in known})


async def build(session: AsyncSession, grow: Grow, now: datetime) -> SynthesisResult:
    """Den Regelsatz für den jetzigen Stand erzeugen — ohne ihn zu speichern."""
    phase = await current_phase(session, grow.id)
    if phase is None:
        result = SynthesisResult()
        result.notes.append("keine laufende Phase")
        return result

    template_priority = await _priority_order(session, grow, phase)
    return synthesize(
        phase_name=phase.name,
        targets=dict(phase.targets),
        ramps=dict(phase.ramps),
        light_schedule=dict(phase.light_schedule),
        day=phase_day(phase, now),
        devices=await devices_for(session, grow.id),
        config=config_from(dict(grow.ai_mode_config)),
        priority_order=template_priority,
    )


async def _priority_order(session: AsyncSession, grow: Grow, phase: GrowPhase) -> list[str] | None:
    """Die Rangfolge der Zielgrössen aus dem Template — je Phase, sonst der Standard.

    Sie steht im Template und nicht am Grow, weil sie zum Rezept gehört: dass in der
    späten Blüte die Feuchte vor der Temperatur kommt, ist eine fachliche Aussage über
    diese Phase, keine Einstellung dieser Box.
    """
    if grow.phase_template_id is None:
        return None
    from grow.models import PhaseTemplate

    template = await session.get(PhaseTemplate, grow.phase_template_id)
    if template is None:
        return None
    priority = dict(template.data).get("priority")
    if not isinstance(priority, dict):
        return None
    key = phase.template_key or ""
    order = priority.get(key) or priority.get("default")
    return [str(item) for item in order] if isinstance(order, list) else None


async def _drop_synthesized(session: AsyncSession, grow_id: str) -> int:
    """Löscht **nur** die eigenen Regeln.

    Von Hand angelegte bleiben stehen. Wer sich die Mühe gemacht hat, eine Regel zu
    schreiben, soll sie nicht dadurch verlieren, dass jemand einen Modus einschaltet.
    """
    rows = (await session.scalars(select(Automation).where(Automation.grow_id == grow_id))).all()
    removed = 0
    for row in rows:
        if dict(row.extra).get(MARKER):
            await session.delete(row)
            removed += 1
    if removed:
        await session.flush()
    return removed


async def _store(
    session: AsyncSession, grow: Grow, rules: list[Rule], phase: GrowPhase | None
) -> list[str]:
    """Legt den Regelsatz als `Automation`-Zeilen ab.

    Neu angelegt, nicht aktualisiert — damit ist der **Reglerzustand weg**, und das ist
    der Zweck: ein Integralanteil, der noch den Sollwert der alten Phase trägt, schiebt
    den neuen minutenlang daneben.

    Unterhalb von Level 3 werden die Regeln **abgeschaltet** gespeichert (Trockenlauf).
    Sie sind vollständig sichtbar und ändern nichts — genau das, was man vor der Übergabe
    der Geräte sehen will.
    """
    dry_run = grow.autonomy_level < DRY_RUN_BELOW_LEVEL
    stored: list[str] = []
    for rule in rules:
        columns = rule_to_columns(rule)
        columns["enabled"] = rule.enabled and not dry_run
        session.add(
            Automation(
                grow_id=grow.id,
                priority=RowPriority(rule.priority.value),
                extra={
                    MARKER: True,
                    "phase": phase.name if phase is not None else None,
                    "phase_id": phase.id if phase is not None else None,
                    "dry_run": dry_run,
                },
                **columns,
            )
        )
        stored.append(rule.name)
    await session.flush()
    return stored


async def _same_device_warnings(
    session: AsyncSession, grow: Grow, stored_names: list[str]
) -> list[str]:
    """Warnt, wenn ein gerade gebauter `ai:`-Regelsatz ein Gerät mit einer
    stehengelassenen, von Hand oder vom Automatisierungs-Assistenten angelegten
    Regel teilt (WP-391).

    **Der Anlass:** `_drop_synthesized` löscht bewusst nur die eigenen, erkennbar am
    `MARKER` — „von Hand angelegte Regeln bleiben unangetastet" gilt zu Recht auch für
    `vorschlag:`-Regeln aus dem Assistenten. Übernimmt die Klima-Automatik danach ein
    Gerät, das vorher schon eine solche Regel hatte (z. B. weil ihm gerade erst eine
    Rolle zugewiesen wurde), bleiben beide gleichzeitig aktiv — dasselbe Muster wie der
    Vorfall aus WP-364, nur ohne dessen Warnung, weil `automation_wizard.py` genau
    diese Prüfung schon beim Annehmen eines Vorschlags macht, der Rebuild-Weg hier
    aber nie geprüft hat. Live auf `site-001` gefunden: `ai:ventidimmer:grundlast` kam
    dazu, `vorschlag:ventidimmer:grundlast` blieb unbemerkt liegen, beide mit
    identischem Ausgang — harmlos im Moment, aber ein Konflikt, sobald nur eine der
    beiden künftig geändert wird.

    **Bewusst nur eine Warnung, keine Löschung.** Dieselbe Begründung wie oben: die
    stehengelassene Regel könnte absichtlich anders sein als das, was die
    Klima-Automatik synthetisiert hätte — das entscheidet der Benutzer, nicht dieser
    Rebuild.
    """
    rows = (await session.scalars(select(Automation).where(Automation.grow_id == grow.id))).all()
    combined = [(row.name, rule_from_row(row)) for row in rows]
    safety = SafetyPolicy.from_json(dict(grow.safety_limits)).limits
    stored = set(stored_names)
    return [
        finding.message
        for finding in consistency.check_rules(combined, safety)
        if finding.code == "same_device_multiple_rules" and stored.intersection(finding.rule_names)
    ]


# ── Ein- und Ausschalten ────────────────────────────────────────────────────────


@dataclass
class ModeReport:
    """Was das Ein-, Aus- oder Neubauen getan hat."""

    enabled: bool
    ok: bool
    dry_run: bool = False
    rules: list[str] = field(default_factory=list)
    removed: int = 0
    notes: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def describe(self) -> str:
        if not self.ok:
            return "; ".join(self.problems)
        what = "Trockenlauf" if self.dry_run else "aktiv"
        return f"{len(self.rules)} Regeln, {what}"


async def enable(session: AsyncSession, grow: Grow, now: datetime) -> ModeReport:
    """Schaltet den Modus ein — oder verweigert mit Bericht."""
    check = await preflight(session, grow)
    if not check.ok:
        return ModeReport(
            enabled=grow.ai_mode_enabled,
            ok=False,
            problems=check.problems,
            warnings=check.warnings,
        )

    result = await build(session, grow, now)
    removed = await _drop_synthesized(session, grow.id)
    stored = await _store(session, grow, result.rules, check.phase)
    same_device_warnings = await _same_device_warnings(session, grow, stored)

    grow.ai_mode_enabled = True
    dry_run = grow.autonomy_level < DRY_RUN_BELOW_LEVEL
    await _event(
        session,
        grow,
        now,
        "ai_mode_enabled",
        f"AI-Modus eingeschaltet ({'Trockenlauf' if dry_run else 'aktiv'})",
        {
            "phase": check.phase.name if check.phase else None,
            "rules": stored,
            "dry_run": dry_run,
            "notes": result.notes,
            "autonomy_level": grow.autonomy_level,
        },
    )
    log.info(
        "AI-Modus eingeschaltet",
        extra={"grow": grow.id, "regeln": len(stored), "trockenlauf": dry_run},
    )
    return ModeReport(
        enabled=True,
        ok=True,
        dry_run=dry_run,
        rules=stored,
        removed=removed,
        notes=result.notes,
        skipped=result.skipped,
        warnings=[*check.warnings, *same_device_warnings],
    )


async def disable(session: AsyncSession, grow: Grow, now: datetime) -> ModeReport:
    """Schaltet den Modus aus und räumt seine Regeln weg.

    **Die Geräte bleiben, wie sie sind.** Sie auf einen Ruhewert zu fahren wäre ein
    Schaltvorgang, den niemand angeordnet hat — und ausgerechnet einer, der in dem
    Moment kommt, in dem der Benutzer die Kontrolle zurücknimmt.
    """
    removed = await _drop_synthesized(session, grow.id)
    grow.ai_mode_enabled = False
    await _event(
        session,
        grow,
        now,
        "ai_mode_disabled",
        "AI-Modus ausgeschaltet",
        {"removed_rules": removed},
    )
    return ModeReport(
        enabled=False,
        ok=True,
        removed=removed,
        notes=[
            "Die Geräte bleiben auf ihrem letzten Stand — der Modus fährt beim "
            "Ausschalten nichts zurück."
        ],
    )


async def rebuild(session: AsyncSession, grow: Grow, now: datetime) -> ModeReport:
    """Baut den Regelsatz neu — nach einem Phasenwechsel oder einer Rampenstufe.

    Ist der Modus aus, geschieht nichts. Ein Phasenwechsel soll ihn nicht einschalten.
    """
    if not grow.ai_mode_enabled:
        return ModeReport(enabled=False, ok=True)
    return await enable(session, grow, now)


async def set_leading_metric(
    session: AsyncSession, grow: Grow, value: str, now: datetime
) -> ModeReport:
    """Stellt um, wonach die Feuchte geführt wird (WP-471) — VPD oder das eingetragene
    Feuchteband direkt (`temperature+humidity`, wie bei einem Referenzgerät ohne
    VPD-Rückrechnung, z. B. AC Infinity).

    Nur die eine Einstellung, kein allgemeiner Config-Patch: `PUT /{grow_id}` verlangt
    `enabled` als Pflichtfeld und durchläuft immer den vollen Ein-/Ausschalt-Preflight —
    für eine einzelne Einstellung, die auch bei laufendem Modus geändert werden soll,
    ist das der falsche Weg (WP-471, Recherche vor dem Bauen).

    Läuft der Modus, wird sofort neu gebaut, sonst nur gespeichert — dieselbe Regel wie
    bei `rebuild`."""
    if value not in LEADING_METRICS:
        raise ValueError(f"leading_metric muss einer von {LEADING_METRICS} sein, nicht {value!r}")
    grow.ai_mode_config = {**grow.ai_mode_config, "leading_metric": value}
    return await rebuild(session, grow, now)


async def set_pid_tuning(
    session: AsyncSession, grow: Grow, values: dict[str, float], now: datetime
) -> ModeReport:
    """Ändert einzelne Regler-Beiwerte für Temperatur und/oder Feuchte (WP-479).

    Derselbe schlanke Weg wie `set_leading_metric`: ein Feintuning-Wert soll sich auch
    bei laufendem Modus ändern lassen, ohne `PUT /{grow_id}` mit seinem vollen
    Ein-/Ausschalt-Preflight zu durchlaufen. Nur die übergebenen Felder ändern sich,
    alles andere in `ai_mode_config` bleibt unangetastet (auch nicht genannte
    Beiwerte).

    **Geprüft wird hier dieselbe Regel wie in `automation.pid.PidConfig`:** `kp`, `ki`
    und `kd` derselben Messgrösse dürfen nicht alle drei null sein — sonst würde der
    Regler den Ausgang nie ändern. Ohne diese Prüfung an dieser Stelle bekäme ein
    Benutzer den Fehler erst beim nächsten Regelzyklus als kryptischen Absturz, statt
    sofort dort, wo er die Änderung vorgenommen hat.
    """
    unknown = set(values) - set(PID_TUNING_FIELDS)
    if unknown:
        raise ValueError(f"unbekannte Regler-Beiwerte: {sorted(unknown)}")
    merged = {**grow.ai_mode_config, **values}
    defaults = {f.name: f.default for f in fields(SynthesisConfig)}
    for prefix in ("temperature", "humidity"):
        kp, ki, kd = (
            merged.get(f"{prefix}_{teil}", defaults[f"{prefix}_{teil}"])
            for teil in ("kp", "ki", "kd")
        )
        if kp == 0.0 and ki == 0.0 and kd == 0.0:
            raise ValueError(
                f"{prefix}_kp, {prefix}_ki und {prefix}_kd sind alle 0 — der Regler würde "
                "den Ausgang nie ändern"
            )
    grow.ai_mode_config = merged
    return await rebuild(session, grow, now)


def crosses_dry_run_boundary(previous_level: int, new_level: int) -> bool:
    """Wechselt ein Stufenwechsel zwischen Trockenlauf und aktivem Betrieb?"""
    return (previous_level < DRY_RUN_BELOW_LEVEL) != (new_level < DRY_RUN_BELOW_LEVEL)


async def sync_level(session: AsyncSession, grow: Grow, now: datetime) -> None:
    """Gleicht die gespeicherten Regeln nach einem Stufenwechsel an (WP-374b).

    `_store` legt die Regeln unterhalb von Level 3 abgeschaltet ab. Ohne diesen Abgleich
    zeigt die aus dem Level abgeleitete Anzeige „Trockenlauf“, während die Regeln noch
    schalten (Stufe 4 → 2), oder „aktiv“, während sie noch abgeschaltet sind (2 → 4).
    Der Regelsatz wird neu gebaut — dabei geht der Reglerzustand verloren, wie bei einem
    Phasenwechsel, und das ist an dieser Grenze gewollt.

    Kann er nicht gebaut werden (Sensor fehlt, Sicherheitsgrenzen weg), gilt die sichere
    Richtung: beim Wechsel in den Trockenlauf werden die vorhandenen Regeln trotzdem
    abgeschaltet; beim Wechsel in den aktiven Betrieb bleiben sie abgeschaltet.
    """
    if not grow.ai_mode_enabled:
        return
    report = await rebuild(session, grow, now)
    if report.ok:
        return
    if grow.autonomy_level < DRY_RUN_BELOW_LEVEL:
        rows = (
            await session.scalars(select(Automation).where(Automation.grow_id == grow.id))
        ).all()
        for row in rows:
            if row.extra.get(MARKER):
                row.enabled = False
                row.extra = {**row.extra, "dry_run": True}
    log.warning(
        "AI-Modus nach Stufenwechsel nicht neu gebaut",
        extra={"grow": grow.id, "probleme": report.problems},
    )


async def _event(
    session: AsyncSession,
    grow: Grow,
    now: datetime,
    event_type: str,
    title: str,
    payload: dict[str, Any],
) -> None:
    """Jede Änderung am Modus steht in der Timeline (§16, §56).

    Der **ganze Regelsatz** geht ins `payload`. Das ist bewusst viel: „was hat die Anlage
    am 14. Juli eigentlich getan" lässt sich sonst nicht mehr beantworten, wenn die
    Regeln inzwischen dreimal neu gebaut wurden.
    """
    session.add(
        GrowEvent(
            grow_id=grow.id,
            occurred_at=now,
            type=event_type,
            source=EventSource.AI,
            title=title,
            payload=payload,
        )
    )
    await session.flush()


# ── Was der Modus gerade tut ────────────────────────────────────────────────────


@dataclass
class ModeState:
    """Die Antwort auf „was tut der Modus gerade"."""

    enabled: bool
    dry_run: bool
    autonomy_level: int
    phase: str | None
    phase_day: int | None
    planned_days: int | None
    targets: dict[str, dict[str, float]]
    rules: list[dict[str, Any]]
    notes: list[str]
    advance_due: bool
    advance_hint: str | None
    leading_metric: str


async def state(
    session: AsyncSession, grow: Grow, now: datetime, zone: ZoneInfo = UTC_ZONE
) -> ModeState:
    """Der jetzige Stand, so wie ihn die Oberfläche zeigt.

    Die Zielwerte sind die **für heute interpolierten**, nicht die rohen aus der Phase.
    Genau danach wird geregelt, und etwas anderes anzuzeigen als das, was gilt, wäre eine
    Oberfläche, die beim Nachrechnen im Weg steht. `zone` ist die Ortszeit der Anlage
    (`Settings.zone`) — massgeblich dafür, ob gerade Tag- oder Nacht-Zielwerte gelten
    (WP-310).
    """
    active = await active_targets(session, grow.id, now, zone)
    phase, day = active.phase, active.day
    # Dieselbe Rechnung wie bei Alarmen und Dashboard (WP-088) — sonst zeigt die
    # Ansicht einen Zielbereich an, gegen den niemand prüft.
    targets = {
        quantity: {
            key: value
            for key, value in (
                ("min", band.minimum),
                ("target", band.target),
                ("max", band.maximum),
            )
            if value is not None
        }
        for quantity, band in active.ranges.items()
    }

    rows = (
        await session.scalars(
            select(Automation).where(Automation.grow_id == grow.id).order_by(Automation.name)
        )
    ).all()
    rules = [
        {
            "name": row.name,
            "description": row.description,
            "enabled": row.enabled,
            "priority": row.priority.value,
            "last_triggered_at": row.last_triggered_at,
        }
        for row in rows
        if row.name.startswith(f"{RULE_PREFIX}:")
    ]

    due, hint = _advance(phase, day)
    return ModeState(
        enabled=grow.ai_mode_enabled,
        dry_run=grow.autonomy_level < DRY_RUN_BELOW_LEVEL,
        autonomy_level=grow.autonomy_level,
        phase=phase.name if phase is not None else None,
        phase_day=(day + 1) if day is not None else None,
        planned_days=phase.planned_days if phase is not None else None,
        targets=targets,
        rules=rules,
        notes=(await build(session, grow, now)).notes if grow.ai_mode_enabled else [],
        advance_due=due,
        advance_hint=hint,
        leading_metric=grow.ai_mode_config.get("leading_metric", SynthesisConfig().leading_metric),
    )


def _advance(phase: GrowPhase | None, day: int | None) -> tuple[bool, str | None]:
    """Ob der geplante Phasenwechsel ansteht — als **Vorschlag**, nie als Tatsache.

    **Eine Pflanze ist kein Kalender.** Der Wechsel in die Blüte hängt an ihrer Grösse,
    das Ende der Blüte an den Trichomen. Ein Kalendertag ist ein Anlass nachzusehen,
    kein Befund. Deshalb steht der Fortschritt vorgegeben auf `confirm`, und dieser Text
    sagt, worauf zu achten ist.
    """
    if phase is None or day is None or not phase.planned_days:
        return False, None
    if day + 1 < phase.planned_days:
        return False, None
    return True, (
        f"Tag {day + 1} von {phase.planned_days} in '{phase.name}'. Der geplante Tag ist "
        f"erreicht — ob die Phase wirklich zu Ende ist, sagt die Pflanze, nicht der "
        f"Kalender."
    )
