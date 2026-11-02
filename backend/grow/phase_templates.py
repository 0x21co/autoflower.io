"""Phasen-Templates: lesen, prüfen, auf einen Grow anwenden (Spec §12, WP-082).

Ein Template beantwortet die Frage, die am Anfang jedes Grows steht: *„ich habe den Samen
eingesetzt — welche Werte gelten jetzt, und welche danach?"* Es hält die Phasenfolge mit
Zielbereichen, Lichtplänen und Verläufen. Der ganze Entwurf, aus dem dieses Modul stammt, steht in
`https://github.com/0x21co/autoflower.io/blob/main/docs/design/AI-MODUS-PHASEN.md`; die
Herkunft der Zahlen in dessen §9.

Vier Entscheidungen tragen dieses Modul:

**Phasen im Grow sind Kopien, keine Verweise.** Ein laufender Grow darf sich nicht
ändern, weil jemand ein Template bearbeitet oder eine neue Version einspielt. Deshalb ist
der Katalog versioniert, und `GrowPhase.template_key` ist reine Herkunft ohne
Fremdschlüssel.

**Jede Phase trägt ihren Lichtplan selbst.** Nicht „Blüte heisst 12/12": Automatiksorten
wechseln nach Alter, nicht nach Lichtlänge, und diese Ableitung würde ihnen den Ertrag
kosten. `cultivar_type` am Template ist beschreibend und steuert nichts.

**Eine Rampe verschiebt nur `target`.** `min`/`max` gehören der ganzen Phase. Würden sie
mitwandern, wanderte der Alert-Rand mit — und ein Ausreisser fiele nicht mehr auf.

**Ein Template darf Sicherheitsgrenzen nur enger setzen.** Templates sind importierbar
(§13). Ohne diese Prüfung wäre eine mitgebrachte Datei ein Weg, §35 auszuhebeln: man
könnte die Höchsttemperatur anheben, statt sie einzuhalten. Die Prüfung lehnt ab, sie
warnt nicht.
"""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from automation.lighting import schedule_from
from core.logging import get_logger
from grow.models import Grow, GrowPhase, PhaseTemplate
from grow.profiles import ApplyReport, Dumper

log = get_logger(__name__)

FORMAT_VERSION = 1
"""Version des Dateiformats, nicht des Templates."""

DOCUMENT_KIND = "phase_template"
"""`kind` im YAML-Kopf — trennt eine Template-Datei von einer Profil-Datei.

Beide sind YAML mit Phasen darin und landen sonst im falschen Importer, wo die eine
Hälfte still verloren ginge.
"""

KNOWN_MEDIA = ("soil", "coco", "hydro")
KNOWN_CULTIVAR_TYPES = ("photoperiod", "autoflower")
"""Bekannte Werte — als **Hinweis**, nicht als Schranke.

Ein unbekanntes Medium (Steinwolle, Living Soil) wird gemeldet und trotzdem übernommen:
Medium und Sortenart steuern keine Logik, sie beschreiben. Eine harte Liste hier hiesse,
für jedes neue Substrat eine Migration zu fahren.
"""


# ── YAML-Booleans in Lichtplan-Schlüsseln ───────────────────────────────────────


def normalize_light_schedule(raw: object) -> dict[str, Any]:
    """Macht aus den Schlüsseln, die YAML 1.1 verdreht hat, wieder `on` und `off`.

    **YAML 1.1 liest unquotiertes `on:` als `True` und `off:` als `False`** — als
    Schlüssel, nicht nur als Wert. Ein so gelesener Lichtplan käme als
    `{True: "06:00", False: "00:00"}` an, würde als JSONB zu `{"true": …}` und wäre
    damit endgültig kaputt: `LightSchedule` kennt die Boolean-Schlüssel und nimmt sie an,
    aber die Zeichenkette `"true"` nicht mehr.

    Dieselbe Falle steht dreimal im Projekt (`automation/lighting.py`,
    `simulation/scenario.py`, der Export in `grow/profiles.py`). Hier ist sie neu, weil
    hier zum ersten Mal **von Hand geschriebenes** YAML in die Datenbank geht.

    Die mitgelieferten Dateien quotieren ihre Schlüssel; diese Funktion ist für die
    Dateien, die jemand anderes schreibt.
    """
    if not isinstance(raw, dict) or not raw:
        return {}
    mapped: dict[str, Any] = {}
    for key, value in raw.items():
        if key is True:
            mapped["on"] = value
        elif key is False:
            mapped["off"] = value
        else:
            mapped[str(key)] = value
    return mapped


def normalize(data: dict[str, Any]) -> dict[str, Any]:
    """Räumt ein frisch gelesenes Template auf, bevor es geprüft oder gespeichert wird."""
    phases = data.get("phases")
    if not isinstance(phases, list):
        return data
    cleaned = dict(data)
    cleaned["phases"] = [
        {**phase, "light_schedule": normalize_light_schedule(phase.get("light_schedule"))}
        if isinstance(phase, dict)
        else phase
        for phase in phases
    ]
    return cleaned


# ── Mitgelieferte Templates ─────────────────────────────────────────────────────

BUNDLED_DIR = Path(__file__).parent / "templates"
"""Die mitgelieferten Templates liegen als **YAML-Dateien**, nicht als Python-Konstanten.

CLAUDE.md §6: Zielwerte gehören nie in den Code. Ausserdem sind sie so genau das, was
ein Benutzer exportiert und wieder einspielt — dieselbe Datei, derselbe Weg, dieselben
Prüfungen. Eine Konstante im Python wäre ein zweites Format, das nur der Seed kennt.
"""


def load_bundled() -> list[tuple[dict[str, Any], dict[str, Any], list[str]]]:
    """Liest alle mitgelieferten Templates. Probleme werden mitgeliefert, nicht geworfen.

    Der Aufrufer (der Seed) entscheidet, ob eine kaputte Datei den Start verhindert.
    """
    return [
        from_yaml(path.read_text(encoding="utf-8")) for path in sorted(BUNDLED_DIR.glob("*.yaml"))
    ]


# ── Sicherheitsgrenzen ──────────────────────────────────────────────────────────

NARROWING_DIRECTION: dict[str, str] = {
    "max_temperature": "lower",
    "min_temperature": "higher",
    "max_humidity": "lower",
    "max_device_output": "lower",
    "sensor_stale_timeout_s": "lower",
}
"""In welche Richtung ein Wert **enger** wird.

`min_temperature` ist der Sonderfall, an dem eine naive Prüfung („neu <= alt") scheitert:
eine höhere Mindesttemperatur ist die strengere. Deshalb steht die Richtung je Schlüssel
hier und wird nicht aus dem Namen geraten.

Die Schlüssel sind genau `grow.profiles.SHAREABLE_SAFETY_KEYS` — die geräteunabhängigen.
Alles andere nennt Geräte-IDs und gehört nicht in eine weitergegebene Datei.
"""


def narrowing_problems(safety: dict[str, Any], current: dict[str, Any]) -> list[str]:
    """Welche Grenze des Templates die des Grows **aufweichen** würde.

    Ist am Grow noch keine Grenze gesetzt, ist jeder Wert eine Verschärfung — von
    „unbegrenzt" aus geht es nur nach unten.
    """
    problems: list[str] = []
    for key, value in safety.items():
        direction = NARROWING_DIRECTION.get(key)
        if direction is None:
            problems.append(
                f"'{key}' gehört nicht in ein Template — Grenzen mit Geräte-IDs sind je "
                f"Anlage anders"
            )
            continue
        if not isinstance(value, int | float) or isinstance(value, bool):
            problems.append(f"'{key}' muss eine Zahl sein")
            continue
        existing = current.get(key)
        if not isinstance(existing, int | float) or isinstance(existing, bool):
            continue
        if direction == "lower" and value > existing:
            problems.append(
                f"'{key}': {value:g} ist weiter als die gesetzte Grenze {existing:g}. "
                f"Ein Template darf Sicherheitsgrenzen nur enger setzen (§35)"
            )
        if direction == "higher" and value < existing:
            problems.append(
                f"'{key}': {value:g} ist weiter als die gesetzte Grenze {existing:g}. "
                f"Ein Template darf Sicherheitsgrenzen nur enger setzen (§35)"
            )
    return problems


# ── Rampen ──────────────────────────────────────────────────────────────────────


def interpolate(points: list[dict[str, Any]], day: int) -> float | None:
    """Der Zielwert an einem Phasentag, linear zwischen den Stützstellen.

    Ausserhalb der Stützstellen wird **gehalten**, nicht extrapoliert: eine Phase, die
    länger dauert als geplant — und das ist der Normalfall, weil `confirm` den Wechsel
    dem Menschen überlässt — soll ihren letzten Zielwert behalten und nicht darüber
    hinauslaufen. Eine fortgesetzte Gerade führte in der späten Blüte nach zwei
    Zusatzwochen auf unter 18 °C.

    `None`, wenn die Stützstellen unbrauchbar sind. Der Aufrufer fällt dann auf `targets`
    zurück — `validate` hat das vorher gemeldet.
    """
    usable = sorted(
        (
            (int(point["day"]), float(point["target"]))
            for point in points
            if isinstance(point, dict)
            and isinstance(point.get("day"), int)
            and isinstance(point.get("target"), int | float)
            and not isinstance(point.get("target"), bool)
        ),
        key=lambda item: item[0],
    )
    if not usable:
        return None
    if day <= usable[0][0]:
        return usable[0][1]
    if day >= usable[-1][0]:
        return usable[-1][1]

    for (left_day, left), (right_day, right) in pairwise(usable):
        if left_day <= day <= right_day:
            if right_day == left_day:
                return right
            share = (day - left_day) / (right_day - left_day)
            return left + (right - left) * share
    return usable[-1][1]


def targets_for_day(
    targets: dict[str, Any], ramps: dict[str, Any], day: int
) -> dict[str, dict[str, float]]:
    """Die Zielbereiche einer Phase an einem bestimmten Phasentag.

    **Nur `target` wandert.** `min` und `max` bleiben, wie sie in der Phase stehen. Eine
    Rampe für eine Messgrösse ohne Zielbereich erzeugt trotzdem einen Eintrag: sie ist
    die Absicht, die jemand aufgeschrieben hat.

    Der interpolierte Wert wird ausserdem **in das Band eingepasst**. Eine Rampe, die
    unter `min` läuft, ist ein Fehler in der Datei — aber ein Sollwert ausserhalb des
    eigenen Zielbands wäre ein Regler, der den Alarm selbst auslöst. `validate` meldet
    den Fehler, hier wird er nicht auch noch ausgeführt.
    """
    result: dict[str, dict[str, float]] = {}
    for quantity, raw in targets.items():
        if isinstance(raw, dict):
            result[quantity] = {
                key: float(value)
                for key, value in raw.items()
                if isinstance(value, int | float) and not isinstance(value, bool)
            }

    for quantity, points in ramps.items():
        if not isinstance(points, list):
            continue
        value = interpolate(points, day)
        if value is None:
            continue
        band = result.setdefault(quantity, {})
        low, high = band.get("min"), band.get("max")
        if low is not None:
            value = max(value, low)
        if high is not None:
            value = min(value, high)
        band["target"] = value
    return result


# ── Tag und Nacht (WP-088) ──────────────────────────────────────────────────────

NIGHT_SUFFIX = "_night"
"""Endung, an der ein Zielbereich für die Dunkelphase erkennbar ist.

Eine Endung und kein eigenes Feld: die Menge der Messgrössen ist offen (§7), und ein
Template soll `humidity_night` nachtragen können, ohne dass hier etwas dazukommt.
"""


def merge_night_targets(
    targets: dict[str, dict[str, float]], *, lights_on: bool
) -> dict[str, dict[str, float]]:
    """Legt die Nacht-Zielbereiche über die Tageswerte — oder wirft sie weg.

    **Der Fehler, den diese Funktion behebt, war beides zugleich: Fehlalarm und
    verschwiegener Alarm.** Die Alarmprüfung vergleicht einen Messwert mit dem
    Zielbereich der Messgrösse, und die Messgrösse heisst `temperature`. Ein Eintrag
    `temperature_night` findet nie einen Messwert und wird stillschweigend übersprungen —
    während der **Tagbereich rund um die Uhr** geprüft wird.

    In der Blüte (Tag 22–27 °C, Nacht 19–23 °C) hiess das nachts:

    | gemessen | richtig | vorher |
    |---|---|---|
    | 20 °C | in Ordnung | Alarm „zu kalt" |
    | 21 °C — der Nacht-**Zielwert** | in Ordnung | Alarm |
    | 26 °C | Alarm, zu warm | kein Alarm |

    Der angestrebte Wert löste einen Alarm aus, und echte nächtliche Wärme blieb
    unbemerkt.

    **Die `_night`-Einträge verschwinden in jedem Fall aus dem Ergebnis.** Sie sind eine
    Schreibweise im Template, keine Messgrösse; wer sie stehenliesse, bekäme wieder einen
    Eintrag, zu dem es nie einen Messwert gibt.
    """
    merged: dict[str, dict[str, float]] = {}
    night: dict[str, dict[str, float]] = {}
    for quantity, band in targets.items():
        if quantity.endswith(NIGHT_SUFFIX):
            night[quantity[: -len(NIGHT_SUFFIX)]] = band
        else:
            merged[quantity] = band

    if lights_on:
        return merged

    for quantity, band in night.items():
        # Auch dann übernehmen, wenn es keinen Tagbereich gibt: ein Template, das nur
        # einen Nachtbereich nennt, meint ihn.
        merged[quantity] = band
    return merged


# ── Prüfung ─────────────────────────────────────────────────────────────────────


def validate(data: object) -> list[str]:
    """Alles, was an einem Template nicht stimmt — als Liste, nicht als erste Ausnahme.

    Wie bei den Profilen: ein Template kommt aus einer Datei, und wer eine Datei
    korrigiert, will alle Fehler auf einmal sehen statt fünfmal zu importieren.
    """
    problems: list[str] = []
    if not isinstance(data, dict):
        return ["erwartet ein Objekt"]

    phases = data.get("phases")
    if not isinstance(phases, list) or not phases:
        return ["'phases' fehlt oder ist leer — ein Template ohne Phasen sagt nichts"]

    keys: list[str] = []
    ordinals: list[int] = []
    for index, phase in enumerate(phases):
        if not isinstance(phase, dict):
            problems.append(f"Phase {index}: erwartet ein Objekt")
            continue
        label = str(phase.get("key") or phase.get("name") or index)
        if not phase.get("key"):
            problems.append(f"Phase {label}: 'key' fehlt")
        else:
            keys.append(str(phase["key"]))
        if not phase.get("name"):
            problems.append(f"Phase {label}: 'name' fehlt")

        ordinal = phase.get("ordinal", index)
        if not isinstance(ordinal, int) or isinstance(ordinal, bool):
            problems.append(f"Phase {label}: 'ordinal' muss eine Zahl sein")
        else:
            ordinals.append(ordinal)

        days = phase.get("planned_days")
        if days is not None and (not isinstance(days, int) or isinstance(days, bool) or days < 1):
            problems.append(f"Phase {label}: 'planned_days' muss mindestens 1 sein")

        if phase.get("light_schedule"):
            try:
                schedule_from(dict(phase["light_schedule"]))
            except (ValueError, TypeError) as error:
                problems.append(f"Phase {label}: Lichtplan {_reason(error)}")

        problems.extend(target_problems(label, phase.get("targets")))
        problems.extend(_ramp_problems(label, phase))

    if len(set(keys)) != len(keys):
        problems.append("zwei Phasen haben denselben 'key'")
    if len(set(ordinals)) != len(ordinals):
        # `grow_phase` hat einen Unique-Index darauf, und doppelte Positionen ergeben
        # eine Reihenfolge, die niemand vorhersagt.
        problems.append("zwei Phasen haben dieselbe 'ordinal'")

    priority = data.get("priority", {})
    if not isinstance(priority, dict):
        problems.append("'priority' muss ein Objekt sein")
    else:
        for scope, order in priority.items():
            if not isinstance(order, list) or not all(isinstance(item, str) for item in order):
                problems.append(f"'priority.{scope}' muss eine Liste von Messgrössen sein")

    safety = data.get("safety", {})
    if not isinstance(safety, dict):
        problems.append("'safety' muss ein Objekt sein")
    else:
        unknown = sorted(set(safety) - set(NARROWING_DIRECTION))
        if unknown:
            problems.append(
                f"'safety' enthält Angaben, die nicht in ein Template gehören: "
                f"{', '.join(unknown)} — sie nennen Geräte und sind je Anlage anders"
            )

    return problems


def target_problems(label: str, targets: object) -> list[str]:
    """Ein Zielbereich, dessen Grenzen sich widersprechen, ist unerfüllbar.

    **Öffentlich, weil dieselbe Prüfung zweimal gebraucht wird** (WP-140): einmal beim
    Import einer Vorlage, einmal beim Ändern einer Phase über die Oberfläche. Zwei
    Fassungen derselben Regel laufen auseinander, und die schwächere gewinnt dann immer
    dort, wo es wehtut — hier beim von Hand getippten Wert.
    """
    if targets is None:
        return []
    if not isinstance(targets, dict):
        return [f"Phase {label}: 'targets' muss ein Objekt sein"]

    problems: list[str] = []
    for quantity, raw in targets.items():
        if not isinstance(raw, dict):
            problems.append(f"Phase {label}, {quantity}: erwartet min/target/max")
            continue
        numbers: dict[str, float] = {}
        for key in ("min", "target", "max"):
            value = raw.get(key)
            if value is None:
                continue
            if not isinstance(value, int | float) or isinstance(value, bool):
                problems.append(f"Phase {label}, {quantity}: '{key}' muss eine Zahl sein")
                continue
            numbers[key] = float(value)

        low, high, mid = numbers.get("min"), numbers.get("max"), numbers.get("target")
        if low is not None and high is not None and low > high:
            problems.append(f"Phase {label}, {quantity}: min {low:g} liegt über max {high:g}")
        if mid is not None and low is not None and mid < low:
            problems.append(f"Phase {label}, {quantity}: target {mid:g} liegt unter min {low:g}")
        if mid is not None and high is not None and mid > high:
            problems.append(f"Phase {label}, {quantity}: target {mid:g} liegt über max {high:g}")
    return problems


def _ramp_problems(label: str, phase: dict[str, Any]) -> list[str]:
    """Eine Rampe, die aus ihrem eigenen Zielband läuft, ist ein Fehler in der Datei.

    Sie würde einen Sollwert erzeugen, auf den der Regler zusteuert und den der Alert
    gleichzeitig anmahnt — die Anlage würde ihren eigenen Alarm auslösen. `targets_for_day`
    fängt das im Betrieb ab; gemeldet wird es trotzdem, denn dort ist es nur noch
    Schadensbegrenzung.
    """
    ramps = phase.get("ramps")
    if ramps is None:
        return []
    if not isinstance(ramps, dict):
        return [f"Phase {label}: 'ramps' muss ein Objekt sein"]

    problems: list[str] = []
    raw_targets = phase.get("targets")
    targets: dict[str, Any] = raw_targets if isinstance(raw_targets, dict) else {}
    planned = phase.get("planned_days")

    for quantity, points in ramps.items():
        if not isinstance(points, list) or len(points) < 2:
            problems.append(f"Phase {label}, Rampe {quantity}: mindestens zwei Stützstellen")
            continue

        days: list[int] = []
        for point in points:
            if not isinstance(point, dict):
                problems.append(f"Phase {label}, Rampe {quantity}: erwartet day/target")
                continue
            day, value = point.get("day"), point.get("target")
            if not isinstance(day, int) or isinstance(day, bool) or day < 0:
                problems.append(f"Phase {label}, Rampe {quantity}: 'day' muss ab 0 zählen")
                continue
            if not isinstance(value, int | float) or isinstance(value, bool):
                problems.append(f"Phase {label}, Rampe {quantity}: 'target' muss eine Zahl sein")
                continue
            days.append(day)

            band = targets.get(quantity)
            if not isinstance(band, dict):
                band = {}
            low, high = band.get("min"), band.get("max")
            if isinstance(low, int | float) and value < low:
                problems.append(
                    f"Phase {label}, Rampe {quantity}: Tag {day} zielt auf {value:g} und "
                    f"liegt damit unter min {low:g}"
                )
            if isinstance(high, int | float) and value > high:
                problems.append(
                    f"Phase {label}, Rampe {quantity}: Tag {day} zielt auf {value:g} und "
                    f"liegt damit über max {high:g}"
                )

        if len(set(days)) != len(days):
            problems.append(f"Phase {label}, Rampe {quantity}: zwei Stützstellen am selben Tag")
        if isinstance(planned, int) and days and max(days) > planned:
            problems.append(
                f"Phase {label}, Rampe {quantity}: Stützstelle an Tag {max(days)}, die "
                f"Phase dauert aber nur {planned} Tage"
            )
    return problems


def _reason(error: Exception) -> str:
    """Die lesbare Ursache einer Prüfausnahme — wie in `grow/profiles.py`."""
    if isinstance(error, ValidationError):
        first = error.errors()[0]
        return str(first.get("msg", "")).removeprefix("Value error, ")
    return str(error)


# ── Anwenden ────────────────────────────────────────────────────────────────────


async def apply(
    session: AsyncSession,
    template: PhaseTemplate,
    grow: Grow,
    *,
    replace: bool = False,
) -> ApplyReport:
    """Legt die Phasen des Templates am Grow an — als **Kopien**.

    `replace=False` lehnt ab, wenn der Grow schon Phasen hat. Derselbe ehrliche Standard
    wie bei den Profilen: Zielbereiche mitten im Betrieb auszutauschen soll jemand
    ausdrücklich verlangen.

    Weicht das Template eine gesetzte Sicherheitsgrenze auf, wird **das ganze Anwenden
    abgelehnt** — nicht nur die eine Grenze übersprungen. Ein Template, dessen Zielwerte
    zu Grenzen gehören, die es nicht bekommt, ist als Rezept nicht mehr stimmig.
    """
    report = ApplyReport()
    data = dict(template.data)

    problems = validate(data)
    if problems:
        report.skipped.extend(("Template", problem) for problem in problems)
        return report

    safety = dict(data.get("safety") or {})
    widening = narrowing_problems(safety, dict(grow.safety_limits or {}))
    if widening:
        report.skipped.extend(("Sicherheitsgrenzen", problem) for problem in widening)
        return report

    existing = list(
        (await session.scalars(select(GrowPhase).where(GrowPhase.grow_id == grow.id))).all()
    )
    if existing and not replace:
        report.skipped.append(
            (
                "Phasen",
                f"der Grow hat schon {len(existing)} Phasen. Ein Template darauf zu legen "
                f"würde Zielbereiche im Betrieb austauschen — mit replace, wenn das "
                f"gewollt ist.",
            )
        )
        return report

    for phase in existing:
        await session.delete(phase)
    if existing:
        await session.flush()

    for index, entry in enumerate(data["phases"]):
        session.add(
            GrowPhase(
                grow_id=grow.id,
                name=str(entry["name"]),
                ordinal=int(entry.get("ordinal", index)),
                planned_days=entry.get("planned_days"),
                targets=dict(entry.get("targets") or {}),
                light_schedule=normalize_light_schedule(entry.get("light_schedule")),
                ramps=dict(entry.get("ramps") or {}),
                template_key=str(entry["key"]),
            )
        )
        report.phases.append(str(entry["name"]))

    if safety:
        # Zusammenführen statt ersetzen: die gerätebezogenen Grenzen dieser Anlage kennt
        # ein Template nicht und darf sie nicht wegnehmen.
        merged = dict(grow.safety_limits or {})
        merged.update(safety)
        grow.safety_limits = merged
        report.safety.extend(sorted(safety))

    # **Welches Template ein Grow benutzt, gehört an den Grow.** Die Herkunft der
    # einzelnen Phase steht zwar an ihr selbst (`GrowPhase.template_key`), aber die
    # Prioritätenliste („in der späten Blüte schlägt Feuchte die Temperatur") steht im
    # Template und wird über diesen Verweis gefunden. Ohne ihn greift sie nie — der
    # Fehler war still, weil ein Regelsatz auch ohne sie entsteht, nur mit falschen
    # Prioritäten.
    grow.phase_template_id = template.id
    await session.flush()
    log.info(
        "Phasen-Template angewandt",
        extra={"template": template.key, "grow": grow.id, "ergebnis": report.describe()},
    )
    return report


# ── YAML ────────────────────────────────────────────────────────────────────────


def to_yaml(template: PhaseTemplate) -> str:
    """Ein Template als YAML — zum Weitergeben und Versionieren."""
    document: dict[str, Any] = {
        "format_version": FORMAT_VERSION,
        "kind": DOCUMENT_KIND,
        "key": template.key,
        "version": template.version,
        "name": template.name,
        **({"description": template.description} if template.description else {}),
        **({"medium": template.medium} if template.medium else {}),
        **({"cultivar_type": template.cultivar_type} if template.cultivar_type else {}),
        **({"source": template.source} if template.source else {}),
        **dict(template.data),
    }
    return str(yaml.dump(document, Dumper=Dumper, allow_unicode=True, sort_keys=False))


HEADER_KEYS = (
    "format_version",
    "kind",
    "key",
    "version",
    "name",
    "description",
    "medium",
    "cultivar_type",
    "source",
)
"""Was zum Kopf gehört. Alles andere ist `data` — so bleibt eine Datei aus einer
späteren Version lesbar, auch wenn sie in `data` Felder mitbringt, die es hier noch
nicht gibt."""


def from_yaml(document: str) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    """Liest ein Template aus YAML. Gibt Kopfdaten, `data` und Probleme zurück.

    Die Probleme werden **nicht** geworfen: beim Import ist ein Bericht richtig, und der
    Aufrufer entscheidet.
    """
    try:
        parsed = yaml.safe_load(document)
    except yaml.YAMLError as error:
        return {}, {}, [f"kein lesbares YAML: {error}"]

    if not isinstance(parsed, dict):
        return {}, {}, ["erwartet ein YAML-Objekt"]

    kind = str(parsed.get("kind", ""))
    if kind != DOCUMENT_KIND:
        # Ohne diese Prüfung landet eine Profil-Datei im Template-Importer, und die
        # Hälfte, die dort keine Entsprechung hat, ginge still verloren.
        return {}, {}, [f"'kind' muss '{DOCUMENT_KIND}' sein, ist '{kind or 'leer'}'"]

    if not parsed.get("key"):
        return {}, {}, ["'key' fehlt"]
    if not parsed.get("name"):
        return {}, {}, ["'name' fehlt"]

    header = {key: parsed[key] for key in HEADER_KEYS if key in parsed}
    data = normalize({key: value for key, value in parsed.items() if key not in HEADER_KEYS})

    problems = validate(data)
    medium = header.get("medium")
    if medium and medium not in KNOWN_MEDIA:
        problems.append(f"unbekanntes Medium '{medium}' — bekannt: {', '.join(KNOWN_MEDIA)}")
    cultivar = header.get("cultivar_type")
    if cultivar and cultivar not in KNOWN_CULTIVAR_TYPES:
        problems.append(
            f"unbekannte Sortenart '{cultivar}' — bekannt: {', '.join(KNOWN_CULTIVAR_TYPES)}"
        )
    return header, data, problems
