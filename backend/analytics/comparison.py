"""Grow-Vergleich (Spec §42, WP-030b).

Die Darstellung aus §42:

                    GROW 1    GROW 2
    Energy          94 kWh    83 kWh
    Water           81 L      74 L
    Climate Score   87 %      94 %
    Manual Actions  42        17

Und darunter steht die Frage, die §42 stellt: „Welche Änderung hat tatsächlich etwas
gebracht?"

**Dieses Modul beantwortet sie nicht, und das ist Absicht.** Zwei Grows unterscheiden sich
in allem: Dauer, Genetik, Jahreszeit, Sensorabdeckung, Aufmerksamkeit des Betreibers. Aus
„83 kWh gegen 94 kWh" folgt keine Ursache — und wenn die Grows verschieden lang liefen,
nicht einmal eine Verbesserung. Ein Vergleich, der einen Sieger kürt, wäre eine
Behauptung mit Stichprobengröße eins.

Was das Modul stattdessen tut:

1. **Absolut und je Tag.** Ein Grow, der 60 Tage lief, verbraucht weniger als einer mit 104
   Tagen, ohne sparsamer zu sein. Die Zahl je Tag ist die vergleichbare.
2. **Einschränkungen benennen** (`caveats`). Verschiedene Dauer, fehlende Wassermenge,
   geschätzte Energie, verschiedene Phasenzahl, fehlende Messwerte — alles, was den
   Vergleich schief macht, steht dabei. Dieselbe Haltung wie `missing` im Report.
3. **Richtung nur, wo sie eindeutig ist.** Weniger Energie ist besser, mehr Stabilität ist
   besser. Bei manuellen Eingriffen gibt es **keine** Richtung: wenige können eine gut
   eingestellte Anlage bedeuten oder einen Grow, um den sich niemand gekümmert hat.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from analytics.report import GrowReport, build
from core.logging import get_logger
from grow.models import Grow

log = get_logger(__name__)


class Direction:
    """Ob ein größerer Wert besser, schlechter oder keins von beidem ist."""

    LOWER = "niedriger ist besser"
    HIGHER = "höher ist besser"
    NONE = "keine Richtung"


@dataclass(frozen=True, slots=True)
class Row:
    """Eine Zeile des Vergleichs — eine Kennzahl über alle Grows."""

    metric: str
    unit: str | None
    direction: str
    values: list[float | None]
    """Je Grow ein Wert, in derselben Reihenfolge wie die Spalten. `None` heisst **nicht
    erfasst** und ist ausdrücklich nicht 0."""

    per_day: bool = False
    """Ob die Zeile je Tag normalisiert ist. Die vergleichbare Zahl bei Grows
    unterschiedlicher Länge."""


@dataclass(frozen=True, slots=True)
class Comparison:
    """Der Vergleich (Spec §42)."""

    grows: list[GrowReport]
    rows: list[Row] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    @property
    def columns(self) -> list[str]:
        return [f"#{report.number} {report.name}" for report in self.grows]


def _average(report: GrowReport, quantity: str) -> float | None:
    return next((item.value for item in report.averages if item.quantity == quantity), None)


def _energy(report: GrowReport) -> float | None:
    """Energie — oder `None`, wenn dem Grow kein Gerät zugeordnet ist.

    Am laufenden Stack aufgefallen: ein Grow ohne Geräte stand mit 0.0 kWh neben einem mit
    3,67 kWh und sah damit aus wie der sparsamere. `None` sagt „nicht erfasst".
    """
    return report.energy.total_kwh if report.energy_recorded else None


def _per_day(value: float | None, days: int) -> float | None:
    if value is None or days <= 0:
        return None
    return value / days


async def compare(
    session: AsyncSession, grows: list[Grow], *, now: datetime, zone: ZoneInfo
) -> Comparison:
    """Stellt mehrere Grows nebeneinander.

    Gerechnet wird je Grow der vollständige Report (`analytics/report.py`) — der Vergleich
    ist eine **Ansicht** darauf und keine zweite Rechnung. Zwei Wege zu denselben Zahlen
    wären zwei Wahrheiten, und die eine würde irgendwann angepasst und die andere nicht.
    """
    reports = [await build(session, grow, now=now, zone=zone) for grow in grows]

    rows = [
        Row(
            metric="Dauer",
            unit="Tage",
            direction=Direction.NONE,
            values=[float(report.duration_days) for report in reports],
        ),
        Row(
            metric="Energie",
            unit="kWh",
            direction=Direction.LOWER,
            values=[_energy(report) for report in reports],
        ),
        Row(
            metric="Energie je Tag",
            unit="kWh",
            direction=Direction.LOWER,
            per_day=True,
            values=[_per_day(_energy(report), report.duration_days) for report in reports],
        ),
        Row(
            metric="Wasser",
            unit="l",
            direction=Direction.LOWER,
            values=[report.water_litres for report in reports],
        ),
        Row(
            metric="Wasser je Tag",
            unit="l",
            direction=Direction.LOWER,
            per_day=True,
            values=[_per_day(report.water_litres, report.duration_days) for report in reports],
        ),
        Row(
            metric="Kosten",
            unit=None,
            direction=Direction.LOWER,
            # **Hier zurück zu `float`, und das ist richtig so.** Die Vergleichstabelle
            # stellt Größenordnungen nebeneinander und rundet ohnehin auf zwei Stellen;
            # sie rechnet nicht. Exakt sein muss der Betrag dort, wo er entsteht und
            # summiert wird (Review P2-2).
            values=[
                None if report.grow_cost_total is None else float(report.grow_cost_total)
                for report in reports
            ],
        ),
        Row(
            metric="Klimastabilität",
            unit="%",
            direction=Direction.HIGHER,
            values=[report.stability_percent for report in reports],
        ),
        Row(
            metric="Ø Temperatur",
            unit="°C",
            direction=Direction.NONE,
            values=[_average(report, "temperature") for report in reports],
        ),
        Row(
            metric="Ø Luftfeuchtigkeit",
            unit="%",
            direction=Direction.NONE,
            values=[_average(report, "humidity") for report in reports],
        ),
        Row(
            metric="Eingriffe Automation",
            unit=None,
            direction=Direction.NONE,
            values=[float(report.interventions.automation) for report in reports],
        ),
        Row(
            metric="Eingriffe manuell",
            unit=None,
            direction=Direction.NONE,
            values=[float(report.interventions.manual) for report in reports],
        ),
    ]

    return Comparison(grows=reports, rows=rows, caveats=_caveats(reports))


def _caveats(reports: list[GrowReport]) -> list[str]:
    """Was den Vergleich schief macht.

    **Der wichtigste Teil.** Ohne diese Liste liest jemand aus „83 kWh gegen 94 kWh" eine
    Verbesserung, die nur eine kürzere Laufzeit ist.
    """
    caveats: list[str] = []

    durations = [report.duration_days for report in reports]
    if max(durations) - min(durations) > 2:
        caveats.append(
            f"Die Grows liefen unterschiedlich lang ({min(durations)}–{max(durations)} "
            f"Tage). Absolute Summen sind darum nicht vergleichbar — die Zeilen „je Tag“ "
            f"sind es."
        )

    running = [report for report in reports if report.ended_at is None]
    if running:
        names = ", ".join(f"#{report.number}" for report in running)
        caveats.append(
            f"Noch nicht abgeschlossen: {names}. Ein laufender Grow hat weniger von allem, "
            f"nicht weniger je Tag."
        )

    without_water = [report for report in reports if report.water_litres is None]
    if without_water and len(without_water) != len(reports):
        names = ", ".join(f"#{report.number}" for report in without_water)
        caveats.append(
            f"Keine Wassermenge erfasst für {names} — die Zeile vergleicht dort nichts. "
            f"Eine 0 zu zeigen würde behaupten, es sei nicht gegossen worden."
        )

    estimated = [
        report
        for report in reports
        if report.energy.total_kwh > 0.0 and report.energy.estimated_kwh > 0.0
    ]
    if estimated:
        names = ", ".join(f"#{report.number}" for report in estimated)
        caveats.append(
            f"Energie teilweise aus der Nennleistung geschätzt ({names}). Zwei Grows mit "
            f"verschieden vielen messenden Geräten vergleichen unterschiedlich genaue "
            f"Zahlen."
        )

    phase_counts = {len(report.stability_by_phase) for report in reports}
    if len(phase_counts) > 1:
        caveats.append(
            "Die Grows haben unterschiedlich viele bewertete Phasen. Die Klimastabilität "
            "ist je Phase gegen deren Zielbereiche gerechnet — bei verschiedenen Zielen "
            "vergleicht die Zahl zwei verschiedene Fragen."
        )

    without_stability = [report for report in reports if report.stability_percent is None]
    if without_stability and len(without_stability) != len(reports):
        names = ", ".join(f"#{report.number}" for report in without_stability)
        caveats.append(
            f"Keine Klimastabilität für {names} — dafür braucht eine Phase Zielbereiche, "
            f"einen Startzeitpunkt und Messwerte."
        )

    caveats.append(
        "Ein Unterschied ist keine Ursache. Zwei Grows unterscheiden sich in Dauer, "
        "Genetik, Jahreszeit und Aufmerksamkeit; die Frage aus §42 (welche Änderung hat "
        "etwas gebracht?) beantwortet ein Vergleich von zwei Läufen nicht. Dafür gibt es "
        "das Experiment mit Baseline und Primary Metric (§43)."
    )
    return caveats
