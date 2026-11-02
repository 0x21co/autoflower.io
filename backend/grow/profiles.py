"""Grow-Profile: erfassen, anwenden, exportieren, importieren (Spec §12, §13).

Ein Profil ist ein **Rezept**, keine Anlagenbeschreibung. Spec §13 nennt als Beispiel
„Indoor Soil, 60x60, 200 W LED" — das beschreibt, wie man einen Grow fahren will, nicht
welche Geräte in dieser Box hängen.

Diese Unterscheidung ist die zentrale Entscheidung dieses Moduls, denn sie legt fest, was
mitgeht:

**Im Profil:**

* Zonen (nach ihrem Schlüssel, nicht nach ihrer ID — IDs sind je Installation anders)
* Phasen mit Zielbereichen und Lichtplan (§12: Zielwerte gehören nie in den Code, und
  ein Profil ist ihr Zuhause)
* die **geräteunabhängigen** Sicherheitsgrenzen: Höchst- und Tiefsttemperatur,
  Höchstfeuchte, maximaler Geräteausgang, Sensor-Timeout

**Nicht im Profil, und warum:**

* **Geräte.** Sie haben Installations-IDs (`exhaust-main`), und für sie gibt es einen
  eigenen Weg (`GET/POST /devices/export|import`, WP-008). Ein Profil, das Geräte
  mitbringt, wäre kein Rezept mehr, sondern eine halbe Anlage.
* **Die gerätebezogenen Sicherheitsgrenzen** (`device_ranges`,
  `emergency.hold_at_least`) — sie nennen Geräte-IDs. Ein Profil, das sie mitbrächte,
  würde beim Anwenden Grenzen für Geräte setzen, die es hier nicht gibt, oder
  schlimmer: für gleichnamige, die etwas anderes tun.
* **Automationen.** Sie nennen ebenfalls Geräte. Sobald ein Profil sie mitbringen soll,
  braucht es eine Zuordnung „Rolle im Rezept" → „Gerät in dieser Box". Das ist ein
  eigenes Paket, kein Nebenprodukt.

Was fehlt, fällt beim Anwenden auf: der Bericht sagt, was gesetzt wurde und was nicht.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from automation.lighting import schedule_from
from core.logging import get_logger
from grow.models import Grow, GrowPhase, GrowProfile, ProfileKind, Zone

log = get_logger(__name__)

FORMAT_VERSION = 1
"""Version des Dateiformats, nicht des Profils.

Sie steht in jedem Export. Ohne sie müsste ein späterer Leser raten, ob ein Feld
fehlt oder nie existiert hat — und `GrowProfile.data` ist bewusst JSON, damit alte
Profile lesbar bleiben.
"""

SHAREABLE_SAFETY_KEYS = (
    "max_temperature",
    "min_temperature",
    "max_humidity",
    "max_device_output",
    "sensor_stale_timeout_s",
)
"""Sicherheitsgrenzen, die kein Gerät nennen — nur die gehen ins Profil.

`device_ranges` und `emergency.hold_at_least` fehlen absichtlich: sie enthalten
Geräte-IDs. Ein Profil, das sie mitbringt, setzt beim Anwenden Grenzen für Geräte,
die es hier nicht gibt — oder für gleichnamige, die etwas anderes tun.
"""


@dataclass
class ApplyReport:
    """Was das Anwenden getan hat — und was nicht.

    Wie `ImportReport` bei den Geräten: eine Auslassung wird gemeldet, nicht
    verschwiegen. Ein Profil, das stillschweigend halb greift, ist schlimmer als eines,
    das abgelehnt wird.
    """

    zones: list[str] = field(default_factory=list)
    phases: list[str] = field(default_factory=list)
    safety: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.skipped

    def describe(self) -> str:
        parts = []
        if self.zones:
            parts.append(f"{len(self.zones)} Zonen")
        if self.phases:
            parts.append(f"{len(self.phases)} Phasen")
        if self.safety:
            parts.append(f"{len(self.safety)} Sicherheitsgrenzen")
        return ", ".join(parts) if parts else "nichts"


def capture(grow: Grow, zones: list[Zone], phases: list[GrowPhase]) -> dict[str, Any]:
    """Macht aus einem Grow die `data` eines Profils.

    Der wichtigste Weg, wie ein Profil entsteht: „der lief gut, mach mir daraus ein
    Rezept". Von Hand ein Profil zu tippen ist die Ausnahme, nicht die Regel.

    Zonen gehen mit ihrem **Schlüssel** mit, nicht mit ihrer ID: die ist je Installation
    anders, und ein Profil mit fremden IDs wäre beim Anwenden entweder wirkungslos oder
    falsch.
    """
    limits = dict(grow.safety_limits or {})
    return {
        "format": FORMAT_VERSION,
        "zones": [{"key": zone.key, "name": zone.name} for zone in zones],
        "phases": [
            {
                "name": phase.name,
                "ordinal": phase.ordinal,
                **({"planned_days": phase.planned_days} if phase.planned_days else {}),
                **({"targets": dict(phase.targets)} if phase.targets else {}),
                **({"light_schedule": dict(phase.light_schedule)} if phase.light_schedule else {}),
            }
            for phase in sorted(phases, key=lambda item: item.ordinal)
        ],
        "safety": {
            key: limits[key] for key in SHAREABLE_SAFETY_KEYS if limits.get(key) is not None
        },
    }


def validate(data: object) -> list[str]:
    """Alles, was an einem Profil nicht stimmt — als Liste, nicht als erste Ausnahme.

    Als Liste, weil ein Profil aus einer Datei kommt: wer eine Datei korrigiert, will
    alle Fehler auf einmal sehen und nicht fünfmal importieren.
    """
    problems: list[str] = []
    if not isinstance(data, dict):
        return ["erwartet ein Objekt"]

    zones = data.get("zones", [])
    if not isinstance(zones, list):
        problems.append("'zones' muss eine Liste sein")
    else:
        for index, zone in enumerate(zones):
            if not isinstance(zone, dict) or not zone.get("key"):
                problems.append(f"Zone {index}: 'key' fehlt")

    phases = data.get("phases", [])
    if not isinstance(phases, list):
        problems.append("'phases' muss eine Liste sein")
    else:
        ordinals: list[int] = []
        for index, phase in enumerate(phases):
            if not isinstance(phase, dict) or not phase.get("name"):
                problems.append(f"Phase {index}: 'name' fehlt")
                continue
            ordinal = phase.get("ordinal", index)
            if not isinstance(ordinal, int):
                problems.append(f"Phase '{phase['name']}': 'ordinal' muss eine Zahl sein")
            else:
                ordinals.append(ordinal)
            if phase.get("light_schedule"):
                try:
                    schedule_from(dict(phase["light_schedule"]))
                except (ValueError, TypeError) as error:
                    problems.append(f"Phase '{phase['name']}': Lichtplan {_reason(error)}")
        if len(set(ordinals)) != len(ordinals):
            # Doppelte Positionen ergeben eine Reihenfolge, die niemand vorhersagt —
            # und `grow_phase` hat einen Unique-Index darauf.
            problems.append("zwei Phasen haben dieselbe 'ordinal'")

    safety = data.get("safety", {})
    if not isinstance(safety, dict):
        problems.append("'safety' muss ein Objekt sein")
    else:
        unknown = sorted(set(safety) - set(SHAREABLE_SAFETY_KEYS))
        if unknown:
            # Nicht still ignorieren: wer `device_ranges` in ein Profil schreibt, glaubt
            # sonst, es würde angewandt.
            problems.append(
                f"'safety' enthält Angaben, die nicht in ein Profil gehören: "
                f"{', '.join(unknown)} — sie nennen Geräte und sind je Anlage anders"
            )

    return problems


def _reason(error: Exception) -> str:
    """Die lesbare Ursache einer Prüfausnahme.

    `str(ValidationError)` von Pydantic bringt „1 validation error for LightSchedule",
    den eingegebenen Wert und einen Link zur Doku mit. Für eine Meldung, die ein Mensch
    in einer Oberfläche liest, ist das Rauschen um den einen Satz, der zählt.
    """
    if isinstance(error, ValidationError):
        first = error.errors()[0]
        message = str(first.get("msg", ""))
        return message.removeprefix("Value error, ")
    return str(error)


async def apply(
    session: AsyncSession, profile: GrowProfile, grow: Grow, *, replace: bool = False
) -> ApplyReport:
    """Wendet ein Profil auf einen Grow an.

    `replace=False` lehnt ab, wenn der Grow schon Phasen hat. Das ist der ehrliche
    Standard: ein Profil auf einen laufenden Grow zu legen würde Zielbereiche mitten im
    Betrieb austauschen, und wer das will, soll es sagen. Zonen werden nie ersetzt —
    Sensoren und Geräte hängen daran.
    """
    report = ApplyReport()
    data = dict(profile.data)

    problems = validate(data)
    if problems:
        report.skipped.extend(("Profil", problem) for problem in problems)
        return report

    existing_phases = list(
        (await session.scalars(select(GrowPhase).where(GrowPhase.grow_id == grow.id))).all()
    )
    if existing_phases and not replace:
        report.skipped.append(
            (
                "Phasen",
                f"der Grow hat schon {len(existing_phases)} Phasen. Ein Profil darauf zu "
                f"legen würde Zielbereiche im Betrieb austauschen — mit replace, wenn das "
                f"gewollt ist.",
            )
        )
        return report

    if existing_phases:
        for phase in existing_phases:
            await session.delete(phase)
        await session.flush()

    # ── Zonen ────────────────────────────────────────────────────────────────
    known = {
        zone.key
        for zone in (await session.scalars(select(Zone).where(Zone.grow_id == grow.id))).all()
    }
    for zone in data.get("zones", []):
        key = str(zone["key"])
        if key in known:
            # Nicht ersetzen: Sensoren und Geräte hängen an der Zonen-ID.
            continue
        session.add(Zone(grow_id=grow.id, key=key, name=str(zone.get("name") or key.title())))
        report.zones.append(key)

    # ── Phasen ───────────────────────────────────────────────────────────────
    # `entry`, nicht `phase`: weiter oben heisst `phase` eine ORM-Zeile, und derselbe
    # Name für zwei Typen in einer Funktion ist eine Falle beim Lesen (mypy hat es
    # gemeldet, bevor es eine wurde).
    for index, entry in enumerate(data.get("phases", [])):
        session.add(
            GrowPhase(
                grow_id=grow.id,
                name=str(entry["name"]),
                ordinal=int(entry.get("ordinal", index)),
                planned_days=entry.get("planned_days"),
                targets=dict(entry.get("targets") or {}),
                light_schedule=dict(entry.get("light_schedule") or {}),
            )
        )
        report.phases.append(str(entry["name"]))

    # ── Sicherheitsgrenzen ───────────────────────────────────────────────────
    safety = data.get("safety") or {}
    if safety:
        # Zusammenführen statt ersetzen: die gerätebezogenen Grenzen dieser Anlage
        # bleiben stehen — ein Profil kennt sie nicht und darf sie nicht wegnehmen.
        merged = dict(grow.safety_limits or {})
        merged.update(safety)
        grow.safety_limits = merged
        report.safety.extend(sorted(safety))

    await session.flush()
    log.info(
        "Profil angewandt",
        extra={"profil": profile.name, "grow": grow.id, "ergebnis": report.describe()},
    )
    return report


class _Dumper(yaml.SafeDumper):
    """YAML-Schreiber, der Texte quotiert, die YAML 1.1 als etwas anderes lesen würde.

    **Der Anlass war ein echter Datenverlust im Export.** `yaml.safe_dump` schreibt den
    Wert `18:00` unquotiert, und YAML 1.1 liest das als Sexagesimalzahl: beim Einlesen
    kommt **1080** zurück. Betroffen ist jede Uhrzeit ab 10:00 — also gerade die
    Standard-Lichtpläne („18/6"). Bei `06:00` passiert es nicht, weil das Muster eine
    führende Ziffer 1–9 verlangt; ein Round-Trip-Test mit `06:00` besteht also aus
    Glück.

    Dieselbe Falle hat das Projekt schon zweimal getroffen — bei den Schlüsseln
    `on:`/`off:` in `simulation/scenario.py` und in `automation/lighting.py`. Dort ging es
    um Schlüssel, hier um Werte.
    """


def _represent_str(dumper: yaml.SafeDumper, data: str) -> yaml.ScalarNode:
    """Quotiert genau dann, wenn es nötig ist — und die Prüfung ist die Frage selbst.

    „Lädt sich dieser Text unquotiert wieder als derselbe Text?" ist genau die
    Bedingung, die erfüllt sein muss. Eine Liste gefährlicher Muster (`yes`, `no`,
    `on`, Uhrzeiten, Zahlen …) wäre immer unvollständig; diese Prüfung ist es nicht.

    Der Preis ist ein `safe_load` je Text beim Export. Ein Profil hat Dutzende Texte,
    nicht Millionen.
    """
    style = ""
    try:
        if yaml.safe_load(data) != data:
            style = "'"
    except yaml.YAMLError:
        style = "'"
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _represent_str)

Dumper = _Dumper
"""Öffentlicher Name für andere Module, die YAML in diesem Projekt schreiben.

Der Schreiber ist die Antwort auf einen Datenverlust (siehe `_Dumper`), und dieselbe
Falle hat das Projekt inzwischen dreimal getroffen. Eine Kopie wäre die vierte — deshalb
gibt es einen Namen zum Importieren statt eines Vorbilds zum Abschreiben.
"""


def to_yaml(profile: GrowProfile) -> str:
    """Ein Profil als YAML — zum Weitergeben (Spec §13)."""
    document = {
        "profile": {
            "name": profile.name,
            "version": profile.version,
            "kind": profile.kind.value,
            **({"description": profile.description} if profile.description else {}),
        },
        **dict(profile.data),
    }
    return str(yaml.dump(document, Dumper=_Dumper, allow_unicode=True, sort_keys=False))


def from_yaml(document: str) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Liest ein Profil aus YAML. Gibt Kopfdaten, `data` und Probleme zurück.

    Die Probleme werden **nicht** geworfen: der Aufrufer entscheidet, ob er sie als
    Bericht zurückgibt oder als Fehler. Bei einem Import ist ein Bericht richtig.
    """
    try:
        parsed = yaml.safe_load(document)
    except yaml.YAMLError as error:
        return {}, {}, [f"kein lesbares YAML: {error}"]

    if not isinstance(parsed, dict):
        return {}, {}, ["erwartet ein YAML-Objekt"]

    header = parsed.pop("profile", None)
    if not isinstance(header, dict) or not header.get("name"):
        return {}, {}, ["'profile' mit 'name' fehlt"]

    kind = str(header.get("kind", ProfileKind.COMPLETE.value))
    if kind not in {item.value for item in ProfileKind}:
        return {}, {}, [f"unbekannte Profilart '{kind}'"]

    return header, parsed, validate(parsed)
