"""Experiment-Framework (Spec §43, WP-030c).

Der Block aus §43:

    Question: Does predictive ventilation reduce RH spikes?
    Baseline: Grow #001
    Experiment: Grow #002
    Primary metric: RH peaks after lights-off

Die vier Felder liegen seit WP-003 im Modell (`is_experiment`, `experiment_question`,
`experiment_primary_metric`, `baseline_grow_id`) und waren bis hierher nur speicherbar. Was
fehlte, ist die **Auswertung**.

**Die tragende Entscheidung: eine Primary Metric muss messbar sein, sonst ist sie
Beschriftung.** `experiment_primary_metric` ist freier Text, und „RH peaks after lights-off"
kann die Plattform nicht von selbst rechnen. Also:

* Ist der Wert ein **bekannter Schlüssel** (`PRIMARY_METRICS`), wird er ausgewertet: Wert
  der Baseline, Wert des Experiments, Unterschied, und eine Einordnung.
* Ist er freier Text, sagt die Antwort das — und zeigt stattdessen den vollständigen
  Vergleich (§42). Freier Text bleibt erlaubt: eine Frage aufzuschreiben, die die Plattform
  nicht messen kann, ist besser als sie nicht aufzuschreiben.

**Und die zweite: ein Lauf je Bedingung ist kein Beweis.** Zwei Grows unterscheiden sich in
Genetik, Jahreszeit und Aufmerksamkeit. Das Ergebnis heisst darum „Hinweis" und nie
„nachgewiesen", und die Einschränkungen aus dem Vergleich (WP-030b) stehen dabei. Ein
Framework, das aus n=1 ein Resultat macht, wäre die gefährlichste Funktion des ganzen
Projekts — es würde Entscheidungen tragen, die es nicht tragen kann.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from analytics.comparison import Comparison, Direction, compare
from core.logging import get_logger
from grow.models import Grow

log = get_logger(__name__)

RELEVANT_PERCENT = 5.0
"""Ab welchem relativen Unterschied von „besser" oder „schlechter" gesprochen wird.

Fünf Prozent, und die Zahl ist eine Festlegung und keine Messung — darum steht sie hier
mit Begründung und nicht im Code verstreut. Darunter ist der Unterschied kleiner als die
Unsicherheit der Eingangsdaten: geschätzte Energie (Nennleistung statt Messung, WP-029a),
Sensorabdeckung und Wetter bewegen die Zahlen um mehr als das. Eine Auswertung, die 2 %
als Erfolg meldet, meldet Rauschen.
"""


@dataclass(frozen=True, slots=True)
class MetricSpec:
    """Eine auswertbare Primary Metric."""

    key: str
    row: str
    """Zeilenname im Vergleich (`analytics/comparison.py`) — eine Wahrheit, zwei Ansichten."""

    label: str


PRIMARY_METRICS: tuple[MetricSpec, ...] = (
    MetricSpec("energy_per_day", "Energie je Tag", "Energie je Tag (kWh)"),
    MetricSpec("energy_total", "Energie", "Energie gesamt (kWh)"),
    MetricSpec("water_per_day", "Wasser je Tag", "Wasser je Tag (l)"),
    MetricSpec("water_total", "Wasser", "Wasser gesamt (l)"),
    MetricSpec("cost_total", "Kosten", "Kosten des Grows"),
    MetricSpec("stability", "Klimastabilität", "Klimastabilität (%)"),
    MetricSpec("avg_temperature", "Ø Temperatur", "Durchschnittstemperatur (°C)"),
    MetricSpec("avg_humidity", "Ø Luftfeuchtigkeit", "Durchschnittliche Luftfeuchte (%)"),
    MetricSpec("manual_interventions", "Eingriffe manuell", "Manuelle Eingriffe"),
    MetricSpec("automation_interventions", "Eingriffe Automation", "Eingriffe der Automation"),
)
"""Was sich auswerten lässt.

Bewusst kurz und aus dem Vergleich abgeleitet: jede Kennzahl hier ist eine Zeile in
`analytics/comparison.py`, mit derselben Rechnung und derselben Richtung. Zwei Wege zu
derselben Zahl wären zwei Wahrheiten.

Was **nicht** drin ist, ist genauso wichtig. „RH peaks after lights-off" aus dem Beispiel in
§43 braucht den Lichtplan und eine Spitzenerkennung; das ist eine eigene Kennzahl und kein
Nebenprodukt. Bis sie existiert, ist der Text erlaubt und die Antwort sagt, dass sie nicht
gerechnet werden kann.
"""

BY_KEY = {spec.key: spec for spec in PRIMARY_METRICS}


@dataclass(frozen=True, slots=True)
class Outcome:
    """Was der Vergleich der Primary Metric ergibt."""

    metric_key: str
    metric_label: str
    direction: str
    unit: str | None
    baseline: float | None
    experiment: float | None
    difference: float | None
    percent: float | None
    verdict: str
    """Einordnung in einem Satz — nie mehr als die Daten tragen."""


@dataclass(frozen=True, slots=True)
class ExperimentReport:
    """Der Block aus §43, plus Auswertung."""

    grow_id: str
    number: int
    question: str | None
    primary_metric: str | None
    baseline_number: int | None
    baseline_name: str | None
    experiment_name: str
    ready: bool
    """Ob sich das Experiment auswerten lässt.

    Falsch, solange Frage, Baseline oder Primary Metric fehlen — dann steht in `missing`,
    was fehlt. Kein Fehler: eine halb aufgeschriebene Frage ist ein normaler Zwischenstand.
    """

    outcome: Outcome | None = None
    comparison: Comparison | None = None
    missing: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)


def _value(comparison: Comparison, row_name: str, index: int) -> float | None:
    row = next((item for item in comparison.rows if item.metric == row_name), None)
    return None if row is None else row.values[index]


def _direction(comparison: Comparison, row_name: str) -> str:
    row = next((item for item in comparison.rows if item.metric == row_name), None)
    return Direction.NONE if row is None else row.direction


def _unit(comparison: Comparison, row_name: str) -> str | None:
    row = next((item for item in comparison.rows if item.metric == row_name), None)
    return None if row is None else row.unit


def judge(spec: MetricSpec, comparison: Comparison, *, restricted: bool) -> Outcome:
    """Ordnet den Unterschied ein — vorsichtig.

    Reihenfolge der Fälle, und jeder hat einen eigenen Satz:

    1. Ein Wert fehlt → keine Aussage. „Nicht erfasst" ist kein Ergebnis.
    2. Die Kennzahl hat **keine Richtung** (Ø-Werte, Eingriffe) → nur der Unterschied.
       Eine Durchschnittstemperatur ist nicht „besser", wenn sie höher ist.
    3. Der Unterschied ist kleiner als `RELEVANT_PERCENT` → kein nennenswerter Unterschied.
    4. Sonst: besser oder schlechter — als **Hinweis**, denn ein Lauf je Bedingung ist kein
       Beweis. Und wenn der Vergleich Einschränkungen hat (`restricted`), steht das im
       Satz.
    """
    baseline = _value(comparison, spec.row, 0)
    experiment = _value(comparison, spec.row, 1)
    direction = _direction(comparison, spec.row)

    if baseline is None or experiment is None:
        fehlt = "der Baseline" if baseline is None else "des Experiments"
        return Outcome(
            metric_key=spec.key,
            metric_label=spec.label,
            direction=direction,
            unit=_unit(comparison, spec.row),
            baseline=baseline,
            experiment=experiment,
            difference=None,
            percent=None,
            verdict=(
                f"Keine Aussage: der Wert {fehlt} ist nicht erfasst. "
                f"Ohne beide Zahlen gibt es keinen Unterschied zu messen."
            ),
        )

    difference = experiment - baseline
    percent = (difference / baseline * 100.0) if baseline != 0.0 else None
    hint = (
        " Ein Lauf je Bedingung ist ein Hinweis, kein Beweis."
        if not restricted
        else " Ein Lauf je Bedingung ist ein Hinweis, kein Beweis — und der Vergleich hat "
        "Einschränkungen (siehe unten)."
    )

    if direction == Direction.NONE:
        verdict = (
            f"Unterschied {difference:+.2f}"
            + (f" ({percent:+.1f} %)" if percent is not None else "")
            + f". Für {spec.label} gibt es keine Richtung — höher ist nicht besser."
        )
    elif percent is not None and abs(percent) < RELEVANT_PERCENT:
        verdict = (
            f"Kein nennenswerter Unterschied ({percent:+.1f} %, Schwelle "
            f"{RELEVANT_PERCENT:.0f} %). Kleinere Abweichungen liegen unter der "
            f"Unsicherheit der Eingangsdaten."
        )
    else:
        better = difference < 0 if direction == Direction.LOWER else difference > 0
        wording = "besser" if better else "schlechter"
        verdict = (
            f"Das Experiment ist {wording}: {difference:+.2f}"
            + (f" ({percent:+.1f} %)" if percent is not None else "")
            + f" gegenüber der Baseline.{hint}"
        )

    return Outcome(
        metric_key=spec.key,
        metric_label=spec.label,
        direction=direction,
        unit=_unit(comparison, spec.row),
        baseline=baseline,
        experiment=experiment,
        difference=difference,
        percent=percent,
        verdict=verdict,
    )


async def build(
    session: AsyncSession, grow: Grow, *, now: datetime, zone: ZoneInfo
) -> ExperimentReport:
    """Baut den Experiment-Block eines Grows (Spec §43)."""
    missing: list[str] = []
    if not grow.experiment_question:
        missing.append(
            "Die Frage fehlt (`experiment_question`). Ohne sie ist das Experiment ein "
            "Zahlenvergleich ohne Gegenstand."
        )
    if grow.baseline_grow_id is None:
        missing.append(
            "Es ist kein Baseline-Grow gesetzt (`baseline_grow_id`). Ohne Baseline gibt es "
            "nichts zu vergleichen."
        )
    if not grow.experiment_primary_metric:
        missing.append(
            "Die Primary Metric fehlt (`experiment_primary_metric`). Ohne sie entscheidet "
            "beim Ansehen, welche Zahl gerade passt — und das ist keine Auswertung."
        )

    baseline = (
        await session.get(Grow, grow.baseline_grow_id)
        if grow.baseline_grow_id is not None
        else None
    )
    if grow.baseline_grow_id is not None and baseline is None:
        missing.append("Der Baseline-Grow existiert nicht mehr.")
    if baseline is not None and baseline.id == grow.id:
        missing.append("Der Grow ist seine eigene Baseline — das vergleicht nichts.")
        baseline = None

    comparison: Comparison | None = None
    outcome: Outcome | None = None
    caveats: list[str] = []
    if baseline is not None:
        comparison = await compare(session, [baseline, grow], now=now, zone=zone)
        caveats = comparison.caveats
        spec = BY_KEY.get((grow.experiment_primary_metric or "").strip())
        if spec is not None:
            # `len(caveats) > 1`: der letzte Punkt („ein Unterschied ist keine Ursache")
            # steht immer da und ist keine Einschränkung dieses Vergleichs.
            outcome = judge(spec, comparison, restricted=len(caveats) > 1)
        elif grow.experiment_primary_metric:
            missing.append(
                f"Die Primary Metric '{grow.experiment_primary_metric}' ist keine "
                f"Kennzahl, die die Plattform selbst messen kann. Auswertbar sind: "
                f"{', '.join(spec.key for spec in PRIMARY_METRICS)}. Die Frage bleibt "
                f"stehen — der Vergleich unten zeigt alle Kennzahlen."
            )

    return ExperimentReport(
        grow_id=grow.id,
        number=grow.number,
        question=grow.experiment_question,
        primary_metric=grow.experiment_primary_metric,
        baseline_number=baseline.number if baseline is not None else None,
        baseline_name=baseline.name if baseline is not None else None,
        experiment_name=grow.name,
        ready=outcome is not None,
        outcome=outcome,
        comparison=comparison,
        missing=missing,
        caveats=caveats,
    )
