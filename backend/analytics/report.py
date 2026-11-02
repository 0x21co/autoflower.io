"""Grow-Report (Spec §41, WP-030a).

Führt zusammen, was in den anderen Modulen schon gerechnet wird: Energie
(`analytics/energy.py`), Kosten und Wassermenge (`analytics/costs.py`), Messwerte
(`sensors/`) und Interventionen (Audit Log). Die Darstellung stammt aus §41:

    GROW #001
    Duration 104 days        Average temperature 24.7 °C
    Energy 93.8 kWh          Average RH 57.2 %
    Water 81.2 L             Climate stability 91 %
    Automation interventions 284   AI interventions 37   Manual interventions 19

**Zwei Entscheidungen prägen dieses Modul.**

*Der Report wird gerechnet, nicht eingefroren.* „Automatisch nach Abschluss" liesse sich als
Schnappschuss lesen — einmal erzeugt, danach unveränderlich. Das wäre falsch: Rechnungen
kommen verspätet, und ein Wasserposten von nächster Woche gehört noch in diesen Grow. Ein
eingefrorener Report wäre in genau dem Moment falsch, in dem jemand die letzte Zahl
nachträgt. Darum `computed_at` in der Antwort — und wer einen festen Stand braucht,
exportiert ihn (WP-036).

*Klimastabilität wird je Phase gerechnet.* `DerivedMetricsEngine.compute_stability` prüft
gegen die Ziele der **aktuellen** Phase; über einen ganzen Grow angewandt legte das ein
Blütenziel auf Sämlingsdaten. Der Report rechnet darum je Phase mit den Zielen dieser
Phase und fasst gewichtet zusammen — und gibt die Einzelwerte mit aus, damit die
Gesamtzahl erklärbar bleibt. Eine Bewertungszahl, die man nicht aufschlüsseln kann, ist
keine Bewertung.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from analytics.costs import as_money, totals
from analytics.energy import EnergyReport, day_bounds, energy_between
from automation.lighting import LightSchedule, schedule_from
from automation.models import ActorType, AuditEntry
from core.logging import get_logger
from grow.models import CostCategory, Grow, GrowPhase
from grow.phase_templates import merge_night_targets
from sensors.metrics import TargetRange, parse_targets, stability_percent
from sensors.models import Measurement

log = get_logger(__name__)

AVERAGED = ("temperature", "humidity", "vpd", "co2")
"""Messgrößen, deren Mittelwert in den Report gehört.

§41 nennt Temperatur und Luftfeuchte; VPD und CO2 stehen daneben, weil sie in §21 zu den
Kernkennzahlen gehören und ohne Zusatzaufwand mitkommen. Andere Größen (pH, EC,
Tankfüllstand) beschreiben nicht das Klima und würden den Report verwässern.
"""


@dataclass(frozen=True, slots=True)
class Average:
    quantity: str
    unit: str
    value: float
    samples: int


@dataclass(frozen=True, slots=True)
class PhaseStability:
    """Stabilität einer Phase, gegen **ihre** Zielbereiche gerechnet."""

    phase: str
    percent: float
    samples: int
    days: float


@dataclass(frozen=True, slots=True)
class Interventions:
    """Wer in den Grow eingegriffen hat (Spec §41, §56).

    Gezählt werden Audit-Einträge, und `repeat_count` zählt mit: ein anhaltender Zustand
    ist seit WP-042 **ein** Eintrag mit Wiederholungszähler. Ohne ihn wäre die Zahl je
    nach Entprellung verschieden gross, und zwei Grows wären nicht vergleichbar (§42).
    """

    automation: int = 0
    ai: int = 0
    manual: int = 0
    system: int = 0

    @property
    def total(self) -> int:
        return self.automation + self.ai + self.manual + self.system


@dataclass(frozen=True, slots=True)
class GrowReport:
    """Der Report aus Spec §41."""

    grow_id: str
    number: int
    name: str
    status: str
    started_at: date
    ended_at: date | None
    computed_at: datetime
    duration_days: int

    energy: EnergyReport
    electricity_cost: float | None
    """Stromkosten, **gerechnet**: `kWh × Preis`. Bleibt `float` — die kWh sind gemessen,
    und eine kaufmännische Genauigkeit darauf wäre eine Behauptung über den Zähler
    (Review P2-2)."""

    grow_cost_total: Decimal | None
    """Kosten dieses Grows, oder `None`, wenn **nichts erfasst** ist.

    `Decimal`: hier summieren sich viele erfasste Beträge, und das ist die eine Stelle, an
    der ein Gleitkommafehler sich ansammelt (Review P2-2).

    `0.00` und „nichts erfasst" sind verschiedene Aussagen: die erste behauptet, der Grow
    sei umsonst gewesen. Ohne einen Kostenposten und ohne Strompreis gibt es keine Zahl.
    """

    water_litres: float | None
    """Wassermenge, falls sie **vollständig** erfasst ist — sonst `None`.

    Sie kommt aus den Kostenposten der Kategorie `water` und nur, wenn jeder Posten eine
    Menge in derselben Einheit hat (`analytics/costs.py`). §41 zeigt „Water 81.2 L"; eine
    Teilmenge, die wie die ganze aussieht, wäre schlechter als eine Lücke.
    """

    energy_recorded: bool
    """Ob der Verbrauch überhaupt erfasst werden konnte.

    Falsch, wenn dem Grow kein Gerät zugeordnet ist. Dann ist `energy.total_kwh` zwar 0,
    aber das heisst „nicht erfasst" und nicht „nichts verbraucht" — und im Vergleich (§42)
    steht darum keine 0.
    """

    averages: list[Average] = field(default_factory=list)
    stability_percent: float | None = None
    stability_by_phase: list[PhaseStability] = field(default_factory=list)
    interventions: Interventions = field(default_factory=Interventions)
    missing: list[str] = field(default_factory=list)
    """Was nicht gerechnet werden konnte, und warum.

    Der wichtigste Teil des Reports. Ein Bericht mit „Water 0.0 L" behauptet, es sei nicht
    gegossen worden; „nicht erfasst" sagt die Wahrheit.
    """

    def describe(self) -> str:
        """Die Darstellung aus Spec §41 — für Terminal und Log."""
        by_quantity = {average.quantity: average for average in self.averages}
        temperature = by_quantity.get("temperature")
        humidity = by_quantity.get("humidity")
        lines = [
            f"GROW #{self.number}",
            f"Duration {self.duration_days} days"
            + (f"        Average temperature {temperature.value:.1f} °C" if temperature else ""),
            f"Energy {self.energy.total_kwh:.1f} kWh"
            + (f"          Average RH {humidity.value:.1f} %" if humidity else ""),
            (
                f"Water {self.water_litres:.1f} L"
                if self.water_litres is not None
                else "Water nicht erfasst"
            )
            + (
                f"             Climate stability {self.stability_percent:.0f} %"
                if self.stability_percent is not None
                else ""
            ),
            f"Automation interventions {self.interventions.automation}   "
            f"AI interventions {self.interventions.ai}   "
            f"Manual interventions {self.interventions.manual}",
        ]
        return "\n".join(lines)


async def build(session: AsyncSession, grow: Grow, *, now: datetime, zone: ZoneInfo) -> GrowReport:
    """Baut den Report eines Grows.

    Die Zeitzone kommt von aussen (`MOTHERPLANT_TIMEZONE`). Der Grow beginnt an einem
    **Kalendertag der Anlage**; in UTC gerechnet begänne er in Mitteleuropa um 02:00
    Ortszeit, und die erste Nacht fehlte in der Energiebilanz. Dieselbe Falle wie beim
    Lichtplan (WP-010), den Bildpfaden (WP-028a) und „Energie heute" (WP-029a).
    """
    since, _ = day_bounds(grow.started_at, zone)
    until = day_bounds(grow.ended_at, zone)[1] if grow.ended_at is not None else now

    energy = await energy_between(session, grow_id=grow.id, since=since, until=until)
    cost_rows = await totals(session, grow_id=grow.id)
    electricity_cost = energy.cost(grow.electricity_price_per_kwh)

    missing: list[str] = []
    if not energy.devices:
        missing.append(
            "Energie: dem Grow ist kein Gerät zugeordnet — 0 kWh heisst hier "
            "'nicht erfasst' und nicht 'nichts verbraucht'."
        )
    water = next((row for row in cost_rows if row.category == CostCategory.WATER.value), None)
    water_litres = water.quantity if water is not None and water.unit == "l" else None
    if water is None:
        missing.append(
            "Wasser: kein Kostenposten der Kategorie 'water' erfasst — die Menge aus §41 "
            "kommt von dort."
        )
    elif water_litres is None:
        missing.append(
            "Wasser: die Posten haben keine einheitliche Mengenangabe in Litern, darum "
            "keine Gesamtmenge."
        )
    if electricity_cost is None:
        missing.append("Stromkosten: am Grow ist kein Preis gesetzt (electricity_price_per_kwh).")
    if energy.estimated_kwh > 0.0:
        missing.append(
            f"Energie: {energy.estimated_kwh:.2f} von {energy.total_kwh:.2f} kWh sind aus "
            f"der Nennleistung geschätzt, nicht gemessen."
        )

    averages = await _averages(session, grow.id, since, until)
    if not averages:
        missing.append("Durchschnittswerte: für diesen Zeitraum liegen keine Messwerte vor.")

    phases = await _stability_by_phase(session, grow, since, until, zone)
    overall = _weighted(phases)
    if overall is None:
        missing.append(
            "Klimastabilität: dafür braucht eine Phase einen Startzeitpunkt, "
            "Zielbereiche und Messwerte in ihrem Zeitraum (Spec §12, §21)."
        )

    return GrowReport(
        grow_id=grow.id,
        number=grow.number,
        name=grow.name,
        status=grow.status.value,
        started_at=grow.started_at,
        ended_at=grow.ended_at,
        computed_at=now,
        duration_days=_duration_days(grow, now),
        energy=energy,
        electricity_cost=electricity_cost,
        grow_cost_total=(
            # `Decimal`: die erfassten Posten sind exakt, die gerechneten Stromkosten
            # werden vor der Addition auf Cent festgelegt (Review P2-2).
            sum((row.amount for row in cost_rows), Decimal("0.00")) + as_money(electricity_cost)
            if cost_rows or electricity_cost is not None
            else None
        ),
        energy_recorded=bool(energy.devices),
        water_litres=water_litres,
        averages=averages,
        stability_percent=overall,
        stability_by_phase=phases,
        interventions=await _interventions(session, grow.id),
        missing=missing,
    )


def _duration_days(grow: Grow, now: datetime) -> int:
    """Dauer in Tagen — bis zum Ende, sonst bis heute.

    Tag 1 ist der Starttag (wie in der Timeline, §25): ein Grow, der heute begonnen hat,
    dauert einen Tag und nicht null.
    """
    end = grow.ended_at or now.date()
    return max(1, (end - grow.started_at).days + 1)


async def _averages(
    session: AsyncSession, grow_id: str, since: datetime, until: datetime
) -> list[Average]:
    """Mittelwerte je Messgröße — **aus den Rohdaten**.

    Der erste Entwurf las `measurement_1h` und gewichtete mit `samples`. Das war schneller
    und in einem Fall falsch: eine Aggregation materialisiert bis zu einem Wasserzeichen,
    und **nachträglich eingefügte** Zeilen davor sind unsichtbar, bis der nächste Refresh
    läuft (dieselbe Falle wie bei der verworfenen Energie-Verdichtung, Migration 0008).
    Genau das ist in der Testreihe passiert: ein Test hat das Aggregat aktualisiert, und ein
    späterer fand seine eigenen Messwerte nicht mehr.

    Der Report liest historische Zeiträume und ist der feste Stand eines Grows (§41) — hier
    zählt Richtigkeit mehr als Geschwindigkeit. Gemessen: **145 ms für 518.000 Zeilen**,
    also gut eine halbe Sekunde für einen ganzen Grow. Das ist tragbar für einen Bericht,
    den jemand aufruft; die Verdichtung bleibt für die Charts, wo sie hingehört (§24,
    WP-045).

    Aus Rohdaten ist der Mittelwert ausserdem einfach der Mittelwert — keine Gewichtung
    nötig, und damit eine Fehlerquelle weniger.
    """
    from sqlalchemy import text

    rows = (
        await session.execute(
            text(
                """
                SELECT sensor_type_id, unit,
                       AVG(value) AS value,
                       COUNT(*)   AS samples
                  FROM measurement
                 WHERE grow_id = :grow_id
                   AND time >= :since
                   AND time < :until
                   AND quality > 0
                   AND sensor_type_id = ANY(:quantities)
                 GROUP BY sensor_type_id, unit
                """
            ),
            {
                "grow_id": grow_id,
                "since": since,
                "until": until,
                "quantities": list(AVERAGED),
            },
        )
    ).all()

    order = {quantity: index for index, quantity in enumerate(AVERAGED)}
    averages = [
        Average(
            quantity=row.sensor_type_id,
            unit=row.unit,
            value=float(row.value),
            samples=int(row.samples),
        )
        for row in rows
        if row.value is not None
    ]
    return sorted(averages, key=lambda average: order.get(average.quantity, 99))


async def _stability_by_phase(
    session: AsyncSession, grow: Grow, since: datetime, until: datetime, zone: ZoneInfo
) -> list[PhaseStability]:
    """Stabilität je Phase, gegen die Zielbereiche **dieser** Phase.

    Der Kern von WP-030a. Nicht vor kommt eine Phase, die

    * keine Zielbereiche hat — ein 0-%-Eintrag sähe wie ein schlechtes Ergebnis aus und
      bedeutete nur, dass nichts eingestellt war;
    * keine Messwerte in ihrem Zeitraum hat — dasselbe Argument;
    * **nie begonnen hat** (`started_at is None`). Eine geplante Phase ist kein Ergebnis.
    """
    phases = list(
        (
            await session.scalars(
                select(GrowPhase).where(GrowPhase.grow_id == grow.id).order_by(GrowPhase.ordinal)
            )
        ).all()
    )

    result: list[PhaseStability] = []
    for phase in phases:
        targets = parse_targets(phase.targets)
        if not targets:
            continue
        if phase.started_at is None:
            # **Eine Phase, die nie lief, hat keinen Zeitraum.** Der erste Entwurf setzte
            # ersatzweise den Grow-Start ein — am laufenden Stack bekamen dadurch zwei
            # Phasen dieselben 20 Messwerte und dieselben 91,7 %, und die „Blüte" wurde
            # bewertet, obwohl sie noch nicht begonnen hatte. Eine geplante Phase ist kein
            # Ergebnis.
            continue
        start = phase.started_at
        end = phase.ended_at or until
        if end <= start:
            continue

        rows = (
            await session.execute(
                select(Measurement.sensor_type_id, Measurement.value, Measurement.time).where(
                    Measurement.grow_id == grow.id,
                    Measurement.time >= start,
                    Measurement.time < end,
                    Measurement.quality > 0.0,
                )
            )
        ).all()

        # **Getrennt nach hell und dunkel** (WP-088). Nennt die Phase einen
        # Nacht-Zielbereich, wäre ein Score über alle Messwerte gegen den Tagbereich
        # eine Zahl über eine Regel, die nachts gar nicht galt — und in einer Phase mit
        # 12 Stunden Dunkelheit ist das die Hälfte der Werte.
        #
        # Der Lichtzustand kommt aus dem **Lichtplan der Phase**, nicht aus einem
        # Sensor: rückwirkend gibt es keinen aktuellen Messwert, und der Plan ist die
        # Angabe, die für den ganzen Zeitraum gilt.
        schedule = _phase_schedule(phase)
        by_type_day: dict[str, list[float]] = {}
        by_type_night: dict[str, list[float]] = {}
        for sensor_type_id, value, moment in rows:
            lit = schedule is None or schedule.output_at(moment.astimezone(zone)) > 0.0
            bucket = by_type_day if lit else by_type_night
            bucket.setdefault(sensor_type_id, []).append(value)

        by_type = {
            quantity: [*by_type_day.get(quantity, []), *by_type_night.get(quantity, [])]
            for quantity in {*by_type_day, *by_type_night}
        }
        scores = _phase_scores_by_light(targets, by_type_day, by_type_night)
        if not scores:
            continue
        samples = sum(len(by_type[quantity]) for quantity in scores)
        result.append(
            PhaseStability(
                phase=phase.name,
                percent=sum(scores.values()) / len(scores),
                samples=samples,
                days=(end - start).total_seconds() / 86400.0,
            )
        )
    return result


def _phase_schedule(phase: GrowPhase) -> LightSchedule | None:
    """Der Lichtplan der Phase, oder `None` bei fehlendem oder unlesbarem Plan.

    Ein unlesbarer Plan wird hier wie ein fehlender behandelt und **nicht** gemeldet:
    der Grow Report ist eine Rückschau, und ein Fehler in der Konfiguration gehört an
    die Stelle gemeldet, an der er entsteht — nicht Wochen später in einem Bericht.
    """
    try:
        return schedule_from(dict(phase.light_schedule))
    except (ValueError, TypeError):
        return None


def _phase_scores_by_light(
    targets: dict[str, TargetRange],
    by_type_day: dict[str, list[float]],
    by_type_night: dict[str, list[float]],
) -> dict[str, float]:
    """Anteil im Zielbereich je Messgrösse — Tag und Nacht gegen ihren **eigenen** Bereich.

    Zusammengefasst wird erst danach, gewichtet nach der Zahl der Messwerte. Ein
    einfacher Mittelwert aus zwei Anteilen würde eine Nacht mit fünf Messwerten so stark
    zählen wie einen Tag mit fünfhundert.
    """
    day_targets = merge_night_targets(_as_plain(targets), lights_on=True)
    night_targets = merge_night_targets(_as_plain(targets), lights_on=False)

    scores: dict[str, float] = {}
    for quantity in {*day_targets, *night_targets}:
        total = 0
        inside = 0.0
        for bands, values in (
            (day_targets, by_type_day.get(quantity)),
            (night_targets, by_type_night.get(quantity)),
        ):
            band = bands.get(quantity)
            if band is None or not values:
                continue
            percent = stability_percent(values, parse_targets({quantity: band})[quantity])
            if percent is None:
                continue
            inside += percent * len(values)
            total += len(values)
        if total:
            scores[quantity] = inside / total
    return scores


def _as_plain(targets: dict[str, TargetRange]) -> dict[str, dict[str, float]]:
    """`TargetRange` zurück in die Form, die `merge_night_targets` liest.

    Der Umweg ist der Preis dafür, dass die Tag/Nacht-Regel an **einer** Stelle steht
    (`grow.phase_templates.merge_night_targets`) statt hier ein zweites Mal.
    """
    plain: dict[str, dict[str, float]] = {}
    for quantity, band in targets.items():
        values = {
            key: value
            for key, value in (
                ("min", band.minimum),
                ("target", band.target),
                ("max", band.maximum),
            )
            if value is not None
        }
        plain[quantity] = values
    return plain


def _weighted(phases: list[PhaseStability]) -> float | None:
    """Gesamtstabilität, **gewichtet mit der Zahl der Messwerte**.

    Nicht mit der Dauer: eine Phase, in der der Sensor drei Tage ausgefallen war, soll
    nicht so zählen wie eine, in der durchgehend gemessen wurde. Und nicht ungewichtet:
    eine zweitägige Anfangsphase wäre sonst so schwer wie acht Wochen Blüte.
    """
    weighted = [(phase.percent, phase.samples) for phase in phases if phase.samples > 0]
    if not weighted:
        return None
    total = sum(weight for _, weight in weighted)
    return sum(value * weight for value, weight in weighted) / total


async def _interventions(session: AsyncSession, grow_id: str) -> Interventions:
    """Eingriffe je Akteur (§41).

    `repeat_count` zählt mit: ein anhaltender Zustand ist seit WP-042 **ein** Eintrag mit
    Zähler. Ohne ihn hänge die Zahl an der Entprellung, und zwei Grows wären nicht
    vergleichbar (§42).
    """
    rows = (
        await session.execute(
            select(AuditEntry.actor_type, func.sum(AuditEntry.repeat_count))
            .where(AuditEntry.grow_id == grow_id)
            .group_by(AuditEntry.actor_type)
        )
    ).all()
    counts = {actor: int(count or 0) for actor, count in rows}
    return Interventions(
        automation=counts.get(ActorType.AUTOMATION, 0),
        ai=counts.get(ActorType.AI, 0),
        manual=counts.get(ActorType.USER, 0),
        system=counts.get(ActorType.SYSTEM, 0),
    )
