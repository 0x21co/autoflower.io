"""Logikprüfung über den Regelsatz eines Grows (WP-298, Spec §17-19, §35).

Die Automationsengine (`engine.py`) prüft Regeln gegen den **aktuellen Messwert** —
„greift die Regel gerade". Dieses Modul prüft etwas anderes: ob der Regelsatz als
Ganzes, zusammen mit den Sicherheitsgrenzen des Grows und den Lichtplänen seiner
Phasen, überhaupt **in sich Sinn ergibt** — unabhängig davon, was gerade gemessen wird.
Beide Prüfungen sind reine Funktionen ohne Hardwarezugriff (§49): hier reicht die
Objektanalyse, denn keine der Fragen braucht einen Sensor.

**Woher die Prüfungen kommen.** Jede hier verankerte Prüfung hat einen Anlass im
Code oder in `docs/STATUS.md`, keine erfundene Regel:

* Zwei schaltende Regeln auf demselben Gerät — der Vorfall aus WP-297 (siehe
  `SecondaryCondition`-Docstring in `rules.py` und die „Fallen"-Notiz in
  `docs/STATUS.md`), und eine Schwellwertregel neben einem PID-Regler auf demselben
  Gerät — der Vorfall auf `site-001` vom 2026-09-15 (WP-364), der diesen Check erst
  auf jede Kombination von Regeln mit `Action.device` erweitert hat.
* Zielwert jenseits einer Sicherheitsgrenze — die Aktion würde von der Safety Policy
  ohnehin blockiert oder gekappt (`safety.py`), nur eben erst zur Laufzeit sichtbar.
* Ein knapper Hysterese-Abstand oder ein sehr kurzer Cooldown — technisch gültig
  (Spec §19 verlangt nur `MIN_HYSTERESIS_GAP`), aber ein Gerät, das trotzdem noch
  auffällig oft schaltet.
* Ein Zielwert weit ausserhalb des **eigenen** Phasen-Zielbands — verglichen wird
  gegen die vom Benutzer gesetzte Phase, nie gegen eine erfundene Pflanzenbiologie
  (Spec §6: Zielwerte kommen aus der Konfiguration, nicht aus dem Code).

**Rollen-Regeln (`Action.role`, WP-267) in der Geräte-Konflikt-Prüfung.** Eine
Rollen-Regel wirkt auf jedes Gerät ihrer Rolle — ohne eine Gerätetabelle liesse sich das
nicht auflösen, darum ist `devices_by_role` ein **optionaler** Parameter von
`check_rules()`: ohne ihn (etwa in `ai_mode.py`, das keinen Gerätezugriff hat) bleibt die
Prüfung auf `Action.device` beschränkt wie bisher. Der Anlass, ihn hinzuzufügen: derselbe
Fehler wie WP-364 (Schwellwertregel + PID auf einem Gerät), nur eine Ebene weiter — eine
Rollen-Regel ("Abluft" schaltet alle Abluft-Geräte) und eine zusätzliche, direkt
adressierte Regel auf **einem** dieser Geräte konkurrieren um denselben Ausgang, ohne dass
`_check_same_device_conflicts` das je gesehen hätte, weil es nur `Action.device` kannte.

**Was weiterhin bewusst nicht geprüft wird.** Trend- und Kennzahlbedingungen
(`Conditions.trend`/`metric`) haben keine feste Einheit und werden nicht gegen
Sicherheitsgrenzen geprüft.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import Any

from automation.rules import MIN_HYSTERESIS_GAP, Rule, Source
from automation.safety import SafetyLimits

SHORT_COOLDOWN_S = 60
"""Unterhalb dieser Marke gilt der Cooldown einer schaltenden Regel als auffällig kurz
— deutlich unter dem Vorgabewert `cooldown_s = 300` (`rules.py`)."""

NARROW_GAP_FACTOR = 2.0
"""Ein Hysterese-Abstand unter dem `NARROW_GAP_FACTOR`-fachen von
`MIN_HYSTERESIS_GAP` gilt als knapp — technisch zulässig, aber am Rand dessen, was
Spec §19 gerade noch als „kein Flattern" durchgehen lässt."""

SAFETY_LIMIT_FIELDS: dict[str, tuple[str, str]] = {
    "temperature": ("max_temperature", "min_temperature"),
    "humidity": ("max_humidity", "min_humidity"),
}
"""Welches Sicherheitsgrenzen-Feldpaar (`SafetyLimits`) zu welcher Messgrösse gehört.

Nur die beiden Umgebungsgrössen, für die es überhaupt eine Grenze gibt (§35) — für
alles andere (`vpd`, `co2`, …) hat `SafetyLimits` kein Gegenstück, und ohne
Gegenstück gibt es nichts, das dieser Check prüfen könnte."""


class Severity(enum.StrEnum):
    """Gewicht eines Befunds — für die Oberfläche, nicht fürs Blockieren.

    Diese Prüfung verändert nichts und verhindert nichts; sie meldet nur. Ob eine
    Regel trotz `ERROR` gespeichert bleibt, entscheidet weiterhin der Benutzer."""

    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class Finding:
    """Ein einzelner Befund der Logikprüfung."""

    severity: Severity
    code: str
    message: str
    rule_names: tuple[str, ...] = field(default_factory=tuple)


def _hysteresis_values(rule: Rule) -> list[float]:
    """Alle Schwellenwerte der Hysterese einer Regel, Haupt- und Sekundärbedingung."""
    values: list[float] = []
    for hysteresis in (
        rule.trigger.hysteresis,
        rule.trigger.secondary.hysteresis if rule.trigger.secondary else None,
    ):
        if hysteresis is None:
            continue
        values.extend(
            value
            for value in (
                hysteresis.on_below,
                hysteresis.off_above,
                hysteresis.on_above,
                hysteresis.off_below,
            )
            if value is not None
        )
    return values


def _hysteresis_gap(hysteresis: Any) -> float:
    if hysteresis.switches_on_when_low:
        assert hysteresis.on_below is not None and hysteresis.off_above is not None
        return float(hysteresis.off_above - hysteresis.on_below)
    assert hysteresis.on_above is not None and hysteresis.off_below is not None
    return float(hysteresis.on_above - hysteresis.off_below)


def _is_arbitrated(names: list[str], rules_by_name: dict[str, Rule]) -> bool:
    """Genau ein PID-Regler, alle anderen Regeln sind Schwellwertregeln mit `release` (WP-433).

    Nur dieser Fall ist durch das Halten wirklich abgesichert; alles andere bleibt eine
    Warnung, weil sich dort die Regeln weiterhin gegenseitig überschreiben können."""
    group = [rules_by_name[name] for name in names]
    pid_rules = [rule for rule in group if rule.action.pid is not None]
    others = [rule for rule in group if rule.action.pid is None]
    return (
        len(pid_rules) == 1
        and len(others) >= 1
        and all(
            rule.trigger.threshold is not None and rule.trigger.threshold.release is not None
            for rule in others
        )
    )


def _devices_for_rule(rule: Rule, devices_by_role: dict[str, list[str]] | None) -> list[str]:
    """Welche Geräte-IDs eine Regel tatsächlich trifft.

    Für `Action.device` immer genau eines. Für `Action.role` nur dann etwas, wenn der
    Aufrufer die Zuordnung mitgibt (`devices_by_role`) — ohne Gerätetabelle lässt sich
    eine Rolle nicht auflösen, und `check_rules()` läuft auch ohne sie weiter (WP-298),
    nur eben ohne diesen einen Befund.
    """
    if rule.action.device is not None:
        return [rule.action.device]
    if rule.action.role is not None and devices_by_role is not None:
        return devices_by_role.get(rule.action.role.value, [])
    return []


def _check_same_device_conflicts(
    rules: list[tuple[str, Rule]], devices_by_role: dict[str, list[str]] | None = None
) -> list[Finding]:
    """Mehrere Regeln auf demselben Gerät (WP-296/WP-297-Falle, WP-364).

    Zwei Unterfälle, eine Ursache: ein Gerät hat nur einen Ausgang, aber zwei Regeln
    beanspruchen ihn unabhängig voneinander.

    **Zwei schaltende Regeln** (`action.power` + `trigger.hysteresis`) melden sich
    nur in dem Zyklus, in dem sich ihr gewünschter Zustand ändert (`engine.py`,
    `Skip.NO_CHANGE`) und kombinieren sich deshalb nicht zuverlässig zu UND/ODER —
    das wurde live beobachtet und steht in `docs/STATUS.md` unter „Fallen". Wer zwei
    Bedingungen kombinieren will, gehört in `Trigger.secondary` **einer** Regel, nicht
    in zwei Regeln.

    **Eine schwellwertgesteuerte Regel neben einem PID-Regler auf demselben Gerät**
    ist der schwerwiegendere Fall (live auf `site-001` beobachtet, WP-364): die
    Laufzeit-Konfliktauflösung in `engine.py::_resolve_conflicts` wählt pro Zyklus
    nur zwischen Regeln, die in **demselben** Zyklus tatsächlich etwas vorschlagen.
    Ein PID-Regler schlägt kontinuierlich in jedem Zyklus etwas vor, eine
    Schwellwertregel nur, solange ihre Bedingung gilt und ihr Cooldown um ist — in
    der übrigen Zeit ist der PID-Regler die einzige Kandidatin und setzt seinen
    eigenen, unter Umständen stark abweichenden Ausgang unwidersprochen durch. Der
    Ausgang pendelt dann zwischen beiden Regeln, ohne dass ein Konflikt im selben
    Zyklus je sichtbar würde — nur der Regelsatz als Ganzes verrät das.

    Ursprünglich prüfte dieser Check ausschliesslich das erste Muster (verlangte
    `action.power is not None and trigger.hysteresis is not None`) und war damit
    strukturell blind für jede Kombination mit einem PID-Regler (`action.pid`) oder
    einer reinen Ausgangs-/Delta-Regel — genau die Lücke, die den Vorfall auf
    `site-001` nicht verhindert hat, obwohl beide Regeln dasselbe Gerät nannten.

    **Seit WP-456a auch für Rollen-Regeln** (`Action.role`, mit `devices_by_role`):
    dieselbe Lücke eine Ebene weiter — eine Rollen-Regel und eine Geräte-Regel auf einem
    Gerät dieser Rolle konkurrieren genauso um einen Ausgang wie zwei Geräte-Regeln, nur
    dass sich das ohne die Geräte-Zuordnung nicht sehen liess.
    """
    by_device: dict[str, list[str]] = {}
    rules_by_name = dict(rules)
    for name, rule in rules:
        for device in _devices_for_rule(rule, devices_by_role):
            names = by_device.setdefault(device, [])
            if name not in names:
                names.append(name)

    findings: list[Finding] = []
    for device, names in sorted(by_device.items()):
        if len(names) > 1 and _is_arbitrated(names, rules_by_name):
            findings.append(
                Finding(
                    Severity.INFO,
                    "same_device_arbitrated",
                    f"Gerät '{device}' wird von {len(names)} Regeln gesteuert "
                    f"({', '.join(names)}). Das ist abgesichert: die Schwellwertregel hält "
                    "ihren Ausgang, bis der Wert ihre Freigabeschwelle erreicht (`release`), "
                    "und der Regler kann ihn in dieser Zeit nicht zurückdrehen.",
                    tuple(names),
                )
            )
        elif len(names) > 1:
            findings.append(
                Finding(
                    Severity.WARNING,
                    "same_device_multiple_rules",
                    f"Gerät '{device}' wird von {len(names)} Regeln gesteuert "
                    f"({', '.join(names)}). Ein Gerät hat nur einen Ausgang — mehrere Regeln "
                    "darauf können sich gegenseitig überschreiben, insbesondere wenn eine davon "
                    "ein kontinuierlicher Regler (PID) ist: der läuft in jedem Zyklus neu an und "
                    "macht den Vorschlag einer selteneren Regel beim nächsten Durchlauf "
                    "unbemerkt wieder rückgängig. Für ein Gerät nur eine Regel verwenden, oder "
                    "beide Ziele in einer Regel (Trigger.secondary) kombinieren — mit einem "
                    "PID-Regler geht das nicht; dort der Schwellwertregel stattdessen eine "
                    "Freigabeschwelle (`release`) geben, dann hält sie ihren Ausgang.",
                    tuple(names),
                )
            )
    return findings


def _check_safety_limits(rules: list[tuple[str, Rule]], safety: SafetyLimits) -> list[Finding]:
    """Regeln, deren Zielwert eine Sicherheitsgrenze über- oder unterschreitet.

    Die Safety Policy würde die Aktion ohnehin blockieren oder kappen (`safety.py`)
    — dieser Befund macht das sichtbar, bevor jemand sich fragt, warum eine
    scheinbar korrekte Regel nie greift."""
    findings: list[Finding] = []
    for name, rule in rules:
        key = rule.trigger.key
        if (
            rule.trigger.source not in (Source.SENSOR, Source.METRIC)
            or key not in SAFETY_LIMIT_FIELDS
        ):
            continue
        max_attr, min_attr = SAFETY_LIMIT_FIELDS[key]
        limit_max = getattr(safety, max_attr)
        limit_min = getattr(safety, min_attr)
        for value in _hysteresis_values(rule):
            if limit_max is not None and value > limit_max:
                findings.append(
                    Finding(
                        Severity.ERROR,
                        "target_exceeds_safety_limit",
                        f"Regel '{name}' verlangt {key} bis {value:g}, das überschreitet die "
                        f"Sicherheitsgrenze {limit_max:g} — die Aktion wird von der Safety "
                        "Policy blockiert.",
                        (name,),
                    )
                )
            if limit_min is not None and value < limit_min:
                findings.append(
                    Finding(
                        Severity.ERROR,
                        "target_below_safety_limit",
                        f"Regel '{name}' verlangt {key} bis {value:g}, das unterschreitet die "
                        f"Sicherheitsgrenze {limit_min:g} — die Aktion wird von der Safety "
                        "Policy blockiert.",
                        (name,),
                    )
                )
    return findings


def _check_device_output_range(
    rules: list[tuple[str, Rule]], safety: SafetyLimits
) -> list[Finding]:
    """Ausgänge, die ausserhalb des für das Gerät erlaubten Bereichs liegen (§3, Level 4)."""
    findings: list[Finding] = []
    for name, rule in rules:
        if rule.action.device is None:
            continue
        allowed = safety.range_for(rule.action.device)
        for value in (rule.action.output, rule.constraints.min_output, rule.constraints.max_output):
            if value is not None and (value < allowed.minimum or value > allowed.maximum):
                findings.append(
                    Finding(
                        Severity.ERROR,
                        "action_outside_device_range",
                        f"Regel '{name}' setzt einen Ausgang von {value:g} % für Gerät "
                        f"'{rule.action.device}', erlaubt ist "
                        f"[{allowed.minimum:g}, {allowed.maximum:g}] % — wird von der Safety "
                        "Policy gekappt.",
                        (name,),
                    )
                )
    return findings


def _check_narrow_hysteresis(rules: list[tuple[str, Rule]]) -> list[Finding]:
    """Hysterese-Abstände knapp über dem erlaubten Minimum (Spec §19)."""
    findings: list[Finding] = []
    for name, rule in rules:
        for hysteresis in (
            rule.trigger.hysteresis,
            rule.trigger.secondary.hysteresis if rule.trigger.secondary else None,
        ):
            if hysteresis is None:
                continue
            gap = _hysteresis_gap(hysteresis)
            if gap < MIN_HYSTERESIS_GAP * NARROW_GAP_FACTOR:
                findings.append(
                    Finding(
                        Severity.INFO,
                        "narrow_hysteresis_gap",
                        f"Regel '{name}' hat einen Hysterese-Abstand von nur {gap:g} — das "
                        "Gerät kann trotzdem noch vergleichsweise häufig schalten. Ein "
                        "größerer Abstand ist meist ruhiger.",
                        (name,),
                    )
                )
    return findings


def _check_short_cooldown(rules: list[tuple[str, Rule]]) -> list[Finding]:
    """Sehr kurze Cooldowns bei schaltenden Regeln (Vorgabewert ist 300 s)."""
    findings: list[Finding] = []
    for name, rule in rules:
        if rule.action.power is not None and 0 < rule.cooldown_s < SHORT_COOLDOWN_S:
            findings.append(
                Finding(
                    Severity.INFO,
                    "short_cooldown",
                    f"Regel '{name}' hat einen Cooldown von nur {rule.cooldown_s}s, deutlich "
                    "unter dem üblichen Richtwert von 300s — das Gerät kann sehr häufig "
                    "schalten.",
                    (name,),
                )
            )
    return findings


def _check_phase_band(
    rules: list[tuple[str, Rule]],
    phase_targets: dict[str, dict[str, float]],
    phase_name: str | None,
) -> list[Finding]:
    """Zielwerte, die weit ausserhalb des vom Benutzer konfigurierten Phasen-Zielbands
    liegen. Verglichen wird ausschliesslich gegen die eigene Konfiguration des Grows,
    nie gegen einen erfundenen Standardwert (Spec §6)."""
    findings: list[Finding] = []
    for name, rule in rules:
        key = rule.trigger.key
        if key is None:
            continue
        band = phase_targets.get(key)
        if not band:
            continue
        lo, hi = band.get("min"), band.get("max")
        if lo is None or hi is None:
            continue
        values = _hysteresis_values(rule)
        if not values:
            continue
        margin = max(hi - lo, 1.0)
        if all(value < lo - margin or value > hi + margin for value in values):
            where = f" der Phase '{phase_name}'" if phase_name else ""
            findings.append(
                Finding(
                    Severity.WARNING,
                    "target_far_from_phase_band",
                    f"Regel '{name}' regelt {key} weit ausserhalb des Zielbands{where} "
                    f"([{lo:g}, {hi:g}]).",
                    (name,),
                )
            )
    return findings


def _check_duplicate_names(rules: list[tuple[str, Rule]]) -> list[Finding]:
    """Mehrfach vergebene Regelnamen — im Protokoll nicht mehr unterscheidbar."""
    counts: dict[str, int] = {}
    for name, _ in rules:
        counts[name] = counts.get(name, 0) + 1
    return [
        Finding(
            Severity.INFO,
            "duplicate_rule_name",
            f"Der Name '{name}' wird von {count} Regeln verwendet — im Protokoll nicht mehr "
            "unterscheidbar.",
            (name,),
        )
        for name, count in sorted(counts.items())
        if count > 1
    ]


def _check_light_rules_without_schedule(
    rules: list[tuple[str, Rule]], phases_with_schedule: set[str]
) -> list[Finding]:
    """Eine Lichtplan-Regel, deren referenzierte Phase keinen Lichtplan hinterlegt hat."""
    findings: list[Finding] = []
    for name, rule in rules:
        phase = rule.conditions.phase
        if rule.action.light is None or phase is None:
            continue
        if phase not in phases_with_schedule:
            findings.append(
                Finding(
                    Severity.WARNING,
                    "light_rule_without_schedule",
                    f"Regel '{name}' folgt dem Lichtplan der Phase '{phase}', aber diese "
                    "Phase hat keinen Lichtplan hinterlegt.",
                    (name,),
                )
            )
    return findings


def check_rules(
    rules: list[tuple[str, Rule]],
    safety: SafetyLimits,
    *,
    phase_targets: dict[str, dict[str, float]] | None = None,
    phase_name: str | None = None,
    phases_with_light_schedule: set[str] | None = None,
    devices_by_role: dict[str, list[str]] | None = None,
) -> list[Finding]:
    """Prüft einen Regelsatz auf innere Widersprüche und auffällige Werte.

    `rules` sind `(Name, Rule)`-Paare — der Name steht separat, weil auch eine
    ungespeicherte Regel (Vorschau) geprüft werden können soll, bevor sie eine ID
    hat. Deaktivierte Regeln fliessen nicht in die Prüfung ein: eine abgeschaltete
    Regel kann nichts bewirken und keinen Konflikt haben.

    `devices_by_role` (Rollenname → Geräte-IDs) ist optional: ohne sie bleibt die
    Geräte-Konflikt-Prüfung auf `Action.device` beschränkt wie vor WP-456a — ein
    Aufrufer ohne Gerätezugriff (`ai_mode.py`) bekommt weiterhin ein gültiges Ergebnis,
    nur ohne diesen einen Befund.
    """
    enabled = [(name, rule) for name, rule in rules if rule.enabled]

    findings: list[Finding] = []
    findings.extend(_check_same_device_conflicts(enabled, devices_by_role))
    findings.extend(_check_safety_limits(enabled, safety))
    findings.extend(_check_device_output_range(enabled, safety))
    findings.extend(_check_narrow_hysteresis(enabled))
    findings.extend(_check_short_cooldown(enabled))
    if phase_targets:
        findings.extend(_check_phase_band(enabled, phase_targets, phase_name))
    if phases_with_light_schedule is not None:
        findings.extend(_check_light_rules_without_schedule(enabled, phases_with_light_schedule))
    findings.extend(_check_duplicate_names(rules))  # auch deaktivierte Namen zählen mit
    return findings
