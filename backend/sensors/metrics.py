"""Derived Metrics Engine (Spec §21, §22).

Aus Rohmesswerten werden Kennzahlen, mit denen sich überhaupt erst regeln und
beurteilen lässt: VPD, Blatt-VPD, Trends, Zonengradienten, Climate Stability Score.

Drei Entscheidungen, die den Rest erklären:

* **Trends per Ausgleichsgerade, nicht per Differenz zweier Punkte.** Der Simulator
  liefert absichtlich Rauschen, echte Sensoren erst recht. Ein Differenzenquotient
  über zwei Messwerte rauscht mit und würde eine Regel zum Flattern bringen. Die
  Steigung über ein Fenster ist stabil und wird als Änderung **pro 10 Minuten**
  ausgegeben — genau die Einheit, in der Spec §17 und §2 rechnen.

* **Der Stability Score misst Zeit im Zielbereich, nicht Abweichung vom Zielwert.**
  Ein Grow, der stabil bei 24 °C liegt, während das Ziel 25 °C ist, ist stabil — nur
  falsch eingestellt. Die beiden Aussagen zu vermischen macht die Zahl unbrauchbar.
  Zielbereiche kommen aus der Phase des Grows, nie aus dem Code (§12).

* **Jede Kennzahl trägt ihre Eingangswerte mit.** `inputs` im Datensatz nennt die
  Messwerte, aus denen sie entstand. Ohne das kann eine Automation später nicht
  begründen, warum sie gehandelt hat (§2).
"""

from __future__ import annotations

import enum
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import sqrt
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import Clock
from core.logging import get_logger
from core.psychrometrics import absolute_humidity, dew_point, leaf_vpd, vpd
from grow.models import GrowPhase, Zone

if TYPE_CHECKING:
    from automation.lighting import LightSchedule
from sensors.models import DerivedMetric, Measurement, Sensor

log = get_logger(__name__)

_UTC_ZONE = ZoneInfo("UTC")
"""Vorgabe fuer `DerivedMetricsEngine`, wenn ein Aufrufer keine Zeitzone uebergibt
(settings.zone, WP-310). `_zone_gradient`/`zone_id` weiter unten meinen eine
Messzone im Zelt, nicht diese Zeitzone — daher der eigene Name `tz`/`_tz`."""

TREND_WINDOW = timedelta(minutes=20)
"""Fenster für die Trendberechnung.

20 Minuten sind der Kompromiss: kurz genug, um einen Feuchtigkeitsanstieg nach
Lights-Off früh zu sehen (§31), lang genug, dass Sensorrauschen sich herausmittelt.
"""

TREND_PER = timedelta(minutes=10)
"""Bezugsdauer der Trendangabe — Spec §17 rechnet in „% / 10 min"."""

MIN_TREND_SAMPLES = 4
"""Unter vier Punkten ist eine Steigung geraten, nicht gerechnet."""


class Metric(enum.StrEnum):
    """Bezeichner der abgeleiteten Kennzahlen.

    Als Aufzählung, weil dies **berechnete** Größen sind — im Gegensatz zu
    Sensor-Typen, die Daten sind und per Plugin dazukommen (§7). Eine neue Kennzahl
    ist Code, kein Konfigurationseintrag.
    """

    VPD = "vpd"
    LEAF_VPD = "leaf_vpd"
    LEAF_AIR_DELTA = "leaf_air_delta"
    DEW_POINT = "dew_point"
    ABSOLUTE_HUMIDITY = "absolute_humidity"

    TEMPERATURE_TREND = "temperature_trend"
    HUMIDITY_TREND = "humidity_trend"
    CO2_TREND = "co2_trend"
    VPD_TREND = "vpd_trend"

    ZONE_TEMPERATURE_GRADIENT = "zone_temperature_gradient"

    STABILITY_TEMPERATURE = "stability_temperature"
    STABILITY_HUMIDITY = "stability_humidity"
    STABILITY_VPD = "stability_vpd"
    STABILITY_OVERALL = "stability_overall"

    # ── RGB-Kennzahlen aus dem Kamerabild (WP-237) ──────────────────────────────
    #
    # Räumlich (bzw. bei `growth_rate` aus zwei Zeitpunkten) abgeleitet aus
    # `media/canopy.py`, nicht aus einer Sensor-Messreihe — trotzdem im selben
    # `derived_metric`-Leseweg, ohne Sonderfall.
    CANOPY_COVER = "canopy_cover"
    GROWTH_RATE = "growth_rate"


UNITS: dict[Metric, str] = {
    Metric.VPD: "kpa",
    Metric.LEAF_VPD: "kpa",
    Metric.LEAF_AIR_DELTA: "kelvin",
    Metric.DEW_POINT: "celsius",
    Metric.ABSOLUTE_HUMIDITY: "g_m3",
    Metric.TEMPERATURE_TREND: "celsius_per_10min",
    Metric.HUMIDITY_TREND: "percent_per_10min",
    Metric.CO2_TREND: "ppm_per_10min",
    Metric.VPD_TREND: "kpa_per_10min",
    Metric.ZONE_TEMPERATURE_GRADIENT: "kelvin",
    Metric.STABILITY_TEMPERATURE: "percent",
    Metric.STABILITY_HUMIDITY: "percent",
    Metric.STABILITY_VPD: "percent",
    Metric.STABILITY_OVERALL: "percent",
    Metric.CANOPY_COVER: "percent",
    Metric.GROWTH_RATE: "percent_per_day",
}

TARGETABLE_METRICS: tuple[Metric, ...] = (
    Metric.VPD,
    Metric.LEAF_VPD,
    Metric.DEW_POINT,
    Metric.ABSOLUTE_HUMIDITY,
)
"""Abgeleitete Kennzahlen, für die ein **Zielbereich** einer Phase sinnvoll ist (WP-201).

**Warum es diese Liste braucht.** Ein Zielbereich ist bisher an einen Sensor-Typ gebunden:
die Auswahl in der Oberfläche kommt aus `GET /sensors/types`, und der Alarmpfad liest
`Sensor.last_value`. VPD ist aber kein Sensor, sondern eine Rechnung aus Temperatur und
Feuchte — es liess sich darum nirgends als Ziel setzen, **obwohl die Phasenvorlagen es seit
jeher tun** (`grow/templates/*.yaml`). Der Benutzer hat genau das gemeldet: „ich könnte doch
einen theoretischen Zielbereich vergeben, er misst ihn zwar nicht, aber er berechnet ja was."

**Warum nicht alle.** Trends (`*_trend`) und Stabilitätswerte (`stability_*`) sind
Aussagen **über** einen Verlauf, keine Grössen mit einem guten Bereich: „VPD-Trend zwischen
0,1 und 0,3 kPa je 10 min" beschreibt keinen Zustand, den man anstreben würde. Ein
Zielbereich darauf wäre ein Alarm, der bei jeder normalen Änderung anschlägt.

**Vier bleiben:** VPD und Blatt-VPD (der Kern der Klimaführung, §9), Taupunkt (Kondensation)
und absolute Feuchte (die Erhaltungsgrösse aus §31).
"""

TREND_FOR_TYPE: dict[str, Metric] = {
    "temperature": Metric.TEMPERATURE_TREND,
    "humidity": Metric.HUMIDITY_TREND,
    "co2": Metric.CO2_TREND,
}

STABILITY_WEIGHTS: dict[Metric, float] = {
    Metric.STABILITY_TEMPERATURE: 1.0,
    Metric.STABILITY_HUMIDITY: 1.0,
    Metric.STABILITY_VPD: 1.0,
}
"""Gewichtung im Gesamtwert. Gleich gewichtet, solange der Benutzer keine
Prioritäten gesetzt hat — das kommt mit der Optimization Engine (§53)."""


@dataclass(frozen=True, slots=True)
class MetricValue:
    """Eine berechnete Kennzahl."""

    metric: Metric
    value: float
    unit: str
    zone_id: str = ""
    inputs: dict[str, float | str] = field(default_factory=dict)
    """Woraus die Zahl entstand — macht sie nachvollziehbar (§2)."""


@dataclass(frozen=True, slots=True)
class TargetRange:
    """Zielbereich einer Messgröße (Spec §12)."""

    minimum: float | None = None
    target: float | None = None
    maximum: float | None = None

    def contains(self, value: float) -> bool:
        """Ob ein Wert im Zielbereich liegt.

        Eine fehlende Grenze bedeutet „nach oben bzw. unten offen" — nicht „verletzt".
        """
        if self.minimum is not None and value < self.minimum:
            return False
        return not (self.maximum is not None and value > self.maximum)

    @property
    def defined(self) -> bool:
        return self.minimum is not None or self.maximum is not None


def range_state(
    value: float | None, band: TargetRange | None, stale: bool
) -> tuple[str, float | None, float | None]:
    """Zustand, Abweichung und Lage im Zielbereich — die eine Urteilsfindung.

    **Das Vokabular gehoert hierher und nicht in eine Ansicht.** `/monitoring` und das
    Dashboard beantworten dieselbe Frage („stimmt dieser Wert?") aus verschiedenen
    Richtungen; wuerden sie sie getrennt beantworten, koennte dieselbe Zahl auf zwei
    Seiten verschieden aussehen.

    - `no_sensor` — ein Zielbereich, den niemand prueft. Der wichtigste Zustand: er sieht
      in einer Liste der Messwerte sonst aus wie einer, der eingehalten wird.
    - `measured` — gemessen, aber **ohne** Zielbereich (WP-161). Ausdruecklich nicht `ok`:
      „in Ordnung" waere ein Urteil, das niemand gefaellt hat. Ein Band ohne Grenzen
      (nur `target`) ist dagegen kein fehlendes Band, sondern ein nach beiden Seiten
      offenes — es bleibt `ok`.
    - `stale` — ein veralteter Wert ist keine Aussage ueber jetzt. Ihn als `ok` zu zeigen
      waere die gefaehrlichere Luege von beiden.
    """
    if value is None:
        return "no_sensor", None, None
    if stale:
        return "stale", None, None
    if band is None:
        return "measured", None, None

    low, high = band.minimum, band.maximum
    if high is not None and value > high:
        return "above", value - high, 1.0
    if low is not None and value < low:
        return "below", low - value, 0.0
    if low is not None and high is not None and high > low:
        return "ok", None, (value - low) / (high - low)
    return "ok", None, None


def parse_targets(targets: Mapping[str, object]) -> dict[str, TargetRange]:
    """Liest die Zielbereiche einer Phase (`GrowPhase.targets`, Spec §12).

    `Mapping`, nicht `dict`: `dict` ist im Wertetyp invariant, und der Aufrufer in der
    Engine reicht das Ergebnis von `targets_for_day` durch — ein `dict[str, dict[str,
    float]]`. Das ist derselbe Inhalt und trotzdem kein `dict[str, object]`.
    """
    parsed: dict[str, TargetRange] = {}
    for quantity, raw in targets.items():
        if not isinstance(raw, dict):
            continue
        parsed[quantity] = TargetRange(
            minimum=_as_float(raw.get("min")),
            target=_as_float(raw.get("target")),
            maximum=_as_float(raw.get("max")),
        )
    return parsed


def _as_float(value: object) -> float | None:
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    return None


# ── Trend ───────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class LinearFit:
    """Eine Ausgleichsgerade durch eine Messreihe, mit genug drin, um sie an einem
    beliebigen künftigen Zeitpunkt auszuwerten (WP-243, Prognosen).

    `trend_per_10min()` gibt von dieser Geraden nur die Steigung heraus — für eine
    Prognose reicht das nicht, die braucht auch, **wie weit** die Messwerte um die
    Gerade streuen (`residual_std`), sonst hätte ein Unsicherheitsband keine
    Grundlage.
    """

    base: datetime
    """Zeitpunkt, auf den sich `intercept` bezieht (der älteste Messpunkt)."""

    intercept: float
    """Wert der Geraden bei `base`."""

    slope_per_second: float
    residual_std: float
    """Streuung der Messwerte um die Gerade (gleiche Einheit wie die Werte). `0.0`
    bei einer perfekten Geraden durch alle Punkte."""

    sample_count: int

    @property
    def slope_per_10min(self) -> float:
        return self.slope_per_second * TREND_PER.total_seconds()

    def value_at(self, moment: datetime) -> float:
        """Die Gerade an einem beliebigen Zeitpunkt ausgewertet — Extrapolation, wenn
        `moment` nach dem letzten Messpunkt liegt."""
        return self.intercept + self.slope_per_second * (moment - self.base).total_seconds()


def fit_line(points: Sequence[tuple[datetime, float]]) -> LinearFit | None:
    """Ausgleichsgerade nach kleinsten Quadraten. `None`, wenn zu wenige Punkte

    vorliegen oder alle auf denselben Zeitpunkt fallen — eine erfundene Steigung wäre
    schlimmer als keine, weil eine Regel oder eine Prognose darauf handeln würde.
    """
    if len(points) < MIN_TREND_SAMPLES:
        return None

    base = points[0][0]
    xs = [(moment - base).total_seconds() for moment, _ in points]
    ys = [value for _, value in points]
    n = float(len(points))

    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    variance = sum((x - mean_x) ** 2 for x in xs)
    if variance <= 0.0:
        return None

    covariance = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True))
    slope_per_second = covariance / variance
    intercept = mean_y - slope_per_second * mean_x

    residuals = [y - (intercept + slope_per_second * x) for x, y in zip(xs, ys, strict=True)]
    degrees_of_freedom = max(1, len(points) - 2)
    residual_std = sqrt(sum(r * r for r in residuals) / degrees_of_freedom)

    return LinearFit(
        base=base,
        intercept=intercept,
        slope_per_second=slope_per_second,
        residual_std=residual_std,
        sample_count=len(points),
    )


def trend_per_10min(points: Sequence[tuple[datetime, float]]) -> float | None:
    """Steigung einer Messreihe, umgerechnet auf Änderung pro 10 Minuten. `None` unter

    denselben Bedingungen wie `fit_line()`, dessen Steigung dies ausliest."""
    fit = fit_line(points)
    return fit.slope_per_10min if fit is not None else None


def stability_percent(values: Sequence[float], target: TargetRange) -> float | None:
    """Anteil der Werte im Zielbereich, in Prozent (Spec §21).

    `None`, wenn kein Zielbereich gesetzt ist. Ohne Ziel gibt es keine Stabilität zu
    messen — 100 % zu melden wäre eine Falschaussage.
    """
    if not values or not target.defined:
        return None
    inside = sum(1 for value in values if target.contains(value))
    return inside / len(values) * 100.0


def _phase_light_schedule(phase: GrowPhase | None) -> LightSchedule | None:
    """Der Lichtplan einer Phase, oder `None` bei fehlendem oder unlesbarem Plan.

    Ein unlesbarer Plan wird wie ein fehlender behandelt und **nicht** gemeldet: er wird
    beim Anlegen und in der Regelauswertung gemeldet, und eine Kennzahl ist nicht der
    Ort, an dem man eine Konfigurationsmeldung sucht.
    """
    if phase is None:
        return None
    from automation.lighting import schedule_from

    try:
        return schedule_from(dict(phase.light_schedule))
    except (ValueError, TypeError):
        return None


def _bounds(target: TargetRange | None) -> str:
    """Ein Zielbereich als kurzer Text fürs Protokoll — `""`, wenn es keinen gibt."""
    if target is None or not target.defined:
        return ""
    low = f"{target.minimum:g}" if target.minimum is not None else "–"
    high = f"{target.maximum:g}" if target.maximum is not None else "–"
    return f"{low}–{high}"


def stability_percent_by_light(
    samples: Sequence[tuple[float, bool]],
    *,
    day: TargetRange | None,
    night: TargetRange | None,
) -> float | None:
    """Anteil im Zielbereich über einen Zeitraum — hell und dunkel je gegen ihren eigenen.

    **Warum das nicht mit einem einzigen Zielbereich geht.** Nennt eine Phase einen
    Nachtbereich, gilt tagsüber ein anderer als nachts. Ein Anteil über 24 Stunden,
    gerechnet mit dem Bereich, der gerade gilt, wäre eine Zahl über eine Regel, die für
    die Hälfte der Messwerte nie galt — und er spränge bei jedem Lichtwechsel.

    Zusammengefasst wird **gewichtet nach der Zahl der Messwerte**. Ein Mittelwert aus
    zwei Anteilen würde eine Nacht mit fünf Messwerten so stark zählen wie einen Tag mit
    fünfhundert.
    """
    inside = 0.0
    total = 0
    for band, lit in ((day, True), (night, False)):
        if band is None or not band.defined:
            continue
        werte = [value for value, is_lit in samples if is_lit is lit]
        if not werte:
            continue
        percent = stability_percent(werte, band)
        if percent is None:
            continue
        inside += percent * len(werte)
        total += len(werte)
    return inside / total if total else None


def weighted_overall(scores: dict[Metric, float]) -> float | None:
    """Gesamtwert des Stability Score."""
    weighted = [
        (scores[metric], STABILITY_WEIGHTS[metric])
        for metric in STABILITY_WEIGHTS
        if metric in scores
    ]
    if not weighted:
        return None
    total_weight = sum(weight for _, weight in weighted)
    return sum(value * weight for value, weight in weighted) / total_weight


# ── Engine ──────────────────────────────────────────────────────────────────────


STABILITY_TTL_S = 60.0
"""Wie lange ein einmal gerechneter Stability Score wiederverwendet wird.

**Der Score ist ein Anteil über 24 Stunden.** In 60 Sekunden kann er sich um höchstens
den Anteil bewegen, den 60 Sekunden an 24 Stunden haben — 0,07 %. Die Zahl neu zu rechnen
kostet dagegen den vollen Lauf über alle Rohmesswerte dieser 24 Stunden: bei zwei
Messreihen im Vorgabetakt der Firmware (`measurement_interval_ms = 10000`) rund 17.000
Zeilen, die zum Anwendungsprozess wandern und dort einzeln durchgegangen werden.

Ohne diese Frist läuft genau das an drei Stellen im Sekundentakt: `GET /dashboard`
(Startseite, Abfrage alle 3 s und zusätzlich bei jedem Live-Ereignis), `GET /monitoring`
und die Rule Engine (alle 10 s, dauerhaft, auch ohne offenen Browser).
"""


class StabilityCache:
    """Kurzlebiger Zwischenspeicher für den Climate Stability Score.

    **Am Anwendungskontext und nicht als Modulzustand** — aus demselben Grund wie
    `ingest_throttle` und `login_throttle`: ein Modul, das seinen Zustand selbst hält,
    teilt ihn zwischen allen Tests, und ein Test, der eine Kennzahl rechnet, machte den
    nächsten falsch.

    Die Invalidierungsregel ist die Zeit und sonst nichts (§1): ein Eintrag gilt
    `ttl_s` Sekunden, danach wird neu gerechnet. Eine ereignisgesteuerte Invalidierung
    gibt es bewusst nicht — jeder eingehende Messwert ändert den Score, und dann wäre
    der Speicher bei jedem Zugriff kalt.
    """

    def __init__(self, clock: Clock, ttl_s: float = STABILITY_TTL_S) -> None:
        self._clock = clock
        self._ttl_s = ttl_s
        self._eintraege: dict[str, tuple[datetime, list[MetricValue]]] = {}

    def get(self, key: str) -> list[MetricValue] | None:
        eintrag = self._eintraege.get(key)
        if eintrag is None:
            return None
        berechnet_um, werte = eintrag
        alter_s = (self._clock.now() - berechnet_um).total_seconds()
        # Auch ein **negatives** Alter ist ein Fehltreffer: die Simulationsuhr darf
        # zurückspringen, und ein Eintrag aus der Zukunft ist keine Aussage über jetzt.
        if not 0.0 <= alter_s < self._ttl_s:
            del self._eintraege[key]
            return None
        return werte

    def put(self, key: str, werte: list[MetricValue]) -> None:
        self._eintraege[key] = (self._clock.now(), werte)


class DerivedMetricsEngine:
    """Berechnet und speichert die Kennzahlen eines Grows."""

    def __init__(
        self,
        session: AsyncSession,
        clock: Clock,
        stability_cache: StabilityCache | None = None,
        tz: ZoneInfo = _UTC_ZONE,
    ) -> None:
        self._session = session
        self._clock = clock
        self._tz = tz
        """Ortszeit der Anlage (`Settings.zone`, WP-310) — massgeblich dafür, ob ein
        Messwert im Stability Score als Tag oder Nacht zählt."""
        # Ohne Zwischenspeicher rechnet die Engine jeden Aufruf voll durch. Das ist die
        # richtige Vorgabe fuer Tests und einmalige Auswertungen; die laufende Anwendung
        # reicht den Speicher aus dem Kontext herein.
        self._stability_cache = stability_cache

    def now(self) -> datetime:
        """Zeitquelle der Engine — im Simulationsmodus die beschleunigte Uhr."""
        return self._clock.now()

    @property
    def clock(self) -> Clock:
        """Die Uhr selbst, für Aufrufer, die sie weiterreichen müssen.

        `now()` genügt nicht überall: wer ein Zeitfenster über
        `MeasurementRepository.resolve_window` rechnet, muss dieselbe Uhr mitgeben,
        sonst rechnen zwei Teile derselben Antwort mit verschiedenen Zeiten.
        """
        return self._clock

    # ── Momentanwerte ──────────────────────────────────────────────────────────

    async def compute_now(self, grow_id: str) -> list[MetricValue]:
        """Berechnet alle Kennzahlen aus dem aktuellen Zustand.

        Arbeitet auf `Sensor.last_value`, nicht auf der Zeitreihe — das ist der
        schnelle Pfad für Dashboard und Rule Engine. Trends brauchen Historie und
        kommen aus `compute_trends`.
        """
        readings = await self._current_readings(grow_id)
        values: list[MetricValue] = []

        for zone_id, quantities in readings.items():
            values.extend(self._climate_metrics(zone_id, quantities))

        gradient = self._zone_gradient(readings)
        if gradient is not None:
            values.append(gradient)

        trends = await self.compute_trends(grow_id)
        values.extend(trends)

        stability = await self.compute_stability(grow_id)
        values.extend(stability)
        return values

    async def compute_climate_now(self, grow_id: str) -> list[MetricValue]:
        """Nur die Klimakennzahlen — VPD, absolute Feuchte, Taupunkt, Blatt-VPD.

        **Der schlanke Bruder von `compute_now`**, gedacht fuer den Ingest-Pfad: er
        laeuft bei jedem eingehenden Messwert, im Feld alle elf Sekunden. `compute_now`
        rechnet zusaetzlich Zonengradient, Trends und Stabilitaet — jedes davon liest
        Historie und ist um Groessenordnungen teurer. Sie gehoeren in einen eigenen,
        langsamen Takt, nicht an den Ingest.

        Was hier entsteht, haengt nur am jeweils aktuellen Messwertpaar und kostet
        keine zusaetzliche Abfrage ueber die Zeitreihe.
        """
        readings = await self._current_readings(grow_id)
        values: list[MetricValue] = []
        for zone_id, quantities in readings.items():
            values.extend(self._climate_metrics(zone_id, quantities))
        return values

    def _climate_metrics(self, zone_id: str, quantities: dict[str, float]) -> list[MetricValue]:
        """VPD, Blatt-VPD, Taupunkt aus Temperatur und Feuchte einer Zone."""
        temperature = quantities.get("temperature")
        humidity = quantities.get("humidity")
        if temperature is None or humidity is None:
            return []

        inputs: dict[str, float | str] = {
            "temperature": temperature,
            "humidity": humidity,
        }
        values = [
            MetricValue(
                metric=Metric.VPD,
                value=round(vpd(temperature, humidity), 4),
                unit=UNITS[Metric.VPD],
                zone_id=zone_id,
                inputs=inputs,
            ),
            MetricValue(
                # Die Erhaltungsgröße: bleibt sie flach, während die relative
                # Feuchte steigt, hat sich nur die Temperatur geändert (Spec §31).
                metric=Metric.ABSOLUTE_HUMIDITY,
                value=round(absolute_humidity(temperature, humidity), 3),
                unit=UNITS[Metric.ABSOLUTE_HUMIDITY],
                zone_id=zone_id,
                inputs=inputs,
            ),
            MetricValue(
                metric=Metric.DEW_POINT,
                value=round(dew_point(temperature, humidity), 3),
                unit=UNITS[Metric.DEW_POINT],
                zone_id=zone_id,
                inputs=inputs,
            ),
        ]

        leaf = quantities.get("leaf_temperature")
        if leaf is not None:
            leaf_inputs = {**inputs, "leaf_temperature": leaf}
            values.append(
                MetricValue(
                    metric=Metric.LEAF_VPD,
                    value=round(leaf_vpd(temperature, humidity, leaf), 4),
                    unit=UNITS[Metric.LEAF_VPD],
                    zone_id=zone_id,
                    inputs=leaf_inputs,
                )
            )
            values.append(
                MetricValue(
                    # Vorzeichenbehaftet, anders als der Betrag bei
                    # `ZONE_TEMPERATURE_GRADIENT`: positiv heisst Blatt wärmer als Luft
                    # (unter Licht der Normalfall), negativ wäre ein Hinweis auf
                    # Verdunstungskühlung über dem Umgebungswert — beides eine andere
                    # Aussage als eine reine Spanne (KI_VISION_HARDWAREPLAN.md §19,
                    # Schritt J).
                    metric=Metric.LEAF_AIR_DELTA,
                    value=round(leaf - temperature, 2),
                    unit=UNITS[Metric.LEAF_AIR_DELTA],
                    zone_id=zone_id,
                    inputs=leaf_inputs,
                )
            )
        return values

    def _zone_gradient(self, readings: dict[str, dict[str, float]]) -> MetricValue | None:
        """Spanne der Lufttemperatur über alle Zonen (Spec §22).

        Die Zahl aus dem Beispiel in §22: Room 21,4 · Canopy 25,2 · Exhaust 25,8 —
        eine Spanne von 4,4 K. Ein wachsender Gradient bedeutet schlechte
        Durchmischung, lange bevor ein Grenzwert reißt.
        """
        temperatures = {
            zone: quantities["temperature"]
            for zone, quantities in readings.items()
            if "temperature" in quantities
        }
        if len(temperatures) < 2:
            return None
        warmest = max(temperatures, key=lambda zone: temperatures[zone])
        coolest = min(temperatures, key=lambda zone: temperatures[zone])
        return MetricValue(
            metric=Metric.ZONE_TEMPERATURE_GRADIENT,
            value=round(temperatures[warmest] - temperatures[coolest], 3),
            unit=UNITS[Metric.ZONE_TEMPERATURE_GRADIENT],
            inputs={
                "warmest_zone": warmest,
                "warmest": temperatures[warmest],
                "coolest_zone": coolest,
                "coolest": temperatures[coolest],
            },
        )

    # ── Trends ─────────────────────────────────────────────────────────────────

    async def compute_trends(
        self, grow_id: str, window: timedelta = TREND_WINDOW
    ) -> list[MetricValue]:
        """Trends je Messgröße und Zone (Spec §21).

        Ausgabe als Änderung pro 10 Minuten — die Einheit, in der Regeln formuliert
        werden (§17: `humidity_trend > +1 % / 10min`).
        """
        end = self._clock.now()
        start = end - window
        rows = (
            await self._session.execute(
                select(
                    Measurement.time,
                    Measurement.sensor_type_id,
                    Measurement.zone_id,
                    Measurement.value,
                )
                .where(
                    Measurement.grow_id == grow_id,
                    Measurement.time >= start,
                    Measurement.time <= end,
                    Measurement.quality > 0.0,
                    Measurement.sensor_type_id.in_(tuple(TREND_FOR_TYPE)),
                )
                .order_by(Measurement.time)
            )
        ).all()

        series: dict[tuple[str, str], list[tuple[datetime, float]]] = {}
        for moment, sensor_type_id, zone_id, value in rows:
            series.setdefault((sensor_type_id, zone_id or ""), []).append((moment, value))

        values: list[MetricValue] = []
        for (sensor_type_id, zone_id), points in series.items():
            slope = trend_per_10min(points)
            if slope is None:
                continue
            values.append(
                MetricValue(
                    metric=TREND_FOR_TYPE[sensor_type_id],
                    value=round(slope, 4),
                    unit=UNITS[TREND_FOR_TYPE[sensor_type_id]],
                    zone_id=zone_id,
                    inputs={
                        "samples": len(points),
                        "window_minutes": window.total_seconds() / 60.0,
                        "first": points[0][1],
                        "last": points[-1][1],
                    },
                )
            )
        return values

    # ── Stabilität ─────────────────────────────────────────────────────────────

    async def compute_stability(
        self, grow_id: str, window: timedelta = timedelta(hours=24)
    ) -> list[MetricValue]:
        """Climate Stability Score (Spec §21).

        Gemessen wird der **Anteil der Zeit im Zielbereich** der aktuellen Phase, nicht
        die Abweichung vom Zielwert: ein Grow, der stabil bei 24 °C liegt, während 25 °C
        das Ziel ist, ist stabil — nur falsch eingestellt.

        **Teuer und darum mit Frist** (WP-230): der Anteil wird über alle Rohmesswerte
        des Fensters gerechnet. Liegt ein Ergebnis vor, das jünger als `STABILITY_TTL_S`
        ist, wird es wiederverwendet — die Begründung steht dort.
        """
        from grow.queries import active_targets

        # Das Fenster gehört in den Schlüssel: `compute_trends`-artige Aufrufer mit
        # eigenem Fenster dürfen nicht die Antwort für 24 Stunden bekommen.
        cache_key = f"{grow_id}|{window.total_seconds():g}"
        if self._stability_cache is not None:
            gespeichert = self._stability_cache.get(cache_key)
            if gespeichert is not None:
                return gespeichert

        end = self._clock.now()
        active = await active_targets(self._session, grow_id, end, self._tz)
        if not active.day_ranges and not active.night_ranges:
            if self._stability_cache is not None:
                self._stability_cache.put(cache_key, [])
            return []

        start = end - window
        rows = (
            await self._session.execute(
                select(Measurement.sensor_type_id, Measurement.value, Measurement.time).where(
                    Measurement.grow_id == grow_id,
                    Measurement.time >= start,
                    Measurement.time <= end,
                    Measurement.quality > 0.0,
                )
            )
        ).all()

        # **Getrennt nach hell und dunkel** (WP-088). Der Lichtzustand kommt aus dem
        # Lichtplan der Phase und nicht aus einem Sensor: rückwirkend gibt es keinen
        # aktuellen Messwert, und der Plan gilt für den ganzen Zeitraum.
        schedule = _phase_light_schedule(active.phase)
        by_type: dict[str, list[tuple[float, bool]]] = {}
        for sensor_type_id, value, moment in rows:
            lit = schedule is None or schedule.output_at(moment.astimezone(self._tz)) > 0.0
            by_type.setdefault(sensor_type_id, []).append((value, lit))

        metric_for_type = {
            "temperature": Metric.STABILITY_TEMPERATURE,
            "humidity": Metric.STABILITY_HUMIDITY,
            "vpd": Metric.STABILITY_VPD,
        }

        values: list[MetricValue] = []
        scores: dict[Metric, float] = {}
        for quantity, metric in metric_for_type.items():
            samples = by_type.get(quantity)
            if not samples:
                continue
            score = stability_percent_by_light(
                samples,
                day=active.day_ranges.get(quantity),
                night=active.night_ranges.get(quantity),
            )
            if score is None:
                continue
            scores[metric] = score
            values.append(
                MetricValue(
                    metric=metric,
                    value=round(score, 2),
                    unit=UNITS[metric],
                    inputs={
                        "samples": len(samples),
                        "samples_lit": sum(1 for _, lit in samples if lit),
                        "window_hours": window.total_seconds() / 3600.0,
                        # **Beide Bereiche**, nicht der gerade geltende: der Wert ist
                        # gegen beide gerechnet, und wer ihn nachvollziehen will,
                        # braucht beide (§2).
                        "day": _bounds(active.day_ranges.get(quantity)),
                        "night": _bounds(active.night_ranges.get(quantity)),
                    },
                )
            )

        overall = weighted_overall(scores)
        if overall is not None:
            values.append(
                MetricValue(
                    metric=Metric.STABILITY_OVERALL,
                    value=round(overall, 2),
                    unit=UNITS[Metric.STABILITY_OVERALL],
                    inputs={metric.value: value for metric, value in scores.items()},
                )
            )

        if self._stability_cache is not None:
            self._stability_cache.put(cache_key, values)
        return values

    # ── Persistenz ─────────────────────────────────────────────────────────────

    async def store(
        self, grow_id: str, values: Sequence[MetricValue], at: datetime | None = None
    ) -> int:
        """Speichert Kennzahlen in der Zeitreihe.

        Upsert: ein erneutes Berechnen desselben Zeitpunkts überschreibt, statt zu
        scheitern. Abgeleitete Werte dürfen neu berechnet werden — ein Rohmesswert nie
        (siehe `sensors.models.DerivedMetric`).
        """
        if not values:
            return 0
        moment = at or self._clock.now()
        rows = [
            {
                "time": moment,
                "grow_id": grow_id,
                "zone_id": value.zone_id,
                "metric": value.metric.value,
                "value": value.value,
                "unit": value.unit,
                "inputs": value.inputs,
            }
            for value in values
        ]
        statement = pg_insert(DerivedMetric).values(rows)
        await self._session.execute(
            statement.on_conflict_do_update(
                index_elements=["time", "grow_id", "metric", "zone_id"],
                set_={
                    "value": statement.excluded.value,
                    "unit": statement.excluded.unit,
                    "inputs": statement.excluded.inputs,
                },
            )
        )
        return len(rows)

    async def refresh_aggregates(self, start: datetime, end: datetime) -> None:
        """Frischt die Verdichtungsstufen für ein vergangenes Fenster auf (WP-114).

        **Nur nach dem Nachrechnen nötig, nie im laufenden Betrieb.** Timescale rechnet
        mit `materialized_only = false` alles rechts vom Wasserzeichen aus den Rohdaten
        dazu — dort kommen laufende Messwerte an, und deshalb erscheint ein frischer VPD
        sofort in der Kurve.

        **Nachgerechnete Werte fallen links davon**, in einen bereits materialisierten
        Bereich, und bleiben unsichtbar, bis dieser Bereich neu gerechnet wird. Genau
        diese Ausnahme benennt Migration 0010. Gemessen am laufenden Stack: 888
        nachgerechnete Werte, und die 24-Stunden-Ansicht zeigte **einen** Punkt — den
        einzigen rechts vom Wasserzeichen. Nach dem Auffrischen 63.

        Zwei Eigenheiten des Aufrufs: `refresh_continuous_aggregate` darf nicht in einer
        Transaktion laufen (deshalb `commit` davor und danach), und seine Zeitparameter
        sind `ANYELEMENT` — ohne ausdrückliches `CAST(... AS timestamptz)` kann PostgreSQL
        ihren Typ nicht bestimmen und lehnt den Aufruf ab. `::timestamptz` geht hier
        nicht: das Doppelkolon kollidiert mit SQLAlchemys Parametersyntax.
        """
        from sensors.repository import DERIVED_AGGREGATES

        await self._session.commit()
        # AUTOCOMMIT: ein blosses `commit()` genuegt nicht, weil SQLAlchemy fuer die
        # naechste Anweisung sofort wieder eine Transaktion oeffnet — und genau darin
        # laeuft der Aufruf nicht.
        connection = await self._session.connection(
            execution_options={"isolation_level": "AUTOCOMMIT"}
        )
        for source in DERIVED_AGGREGATES:
            # **Das Fenster nach aussen auf ganze Buckets aufziehen.** Ein Nachrechnen
            # von 16:14 bis 21:15 schneidet den 16-Uhr- und den 21-Uhr-Bucket des
            # Stundenaggregats an; refresht man nur das genaue Fenster, bleiben genau
            # diese beiden ungerechnet — und in der 30-Tage-Ansicht fehlen dann Punkte
            # am Anfang und am Ende, ohne dass irgendwo ein Fehler erscheint. Gemessen:
            # zwei Punkte statt vier.
            luft = timedelta(seconds=source.bucket_seconds)
            await connection.execute(
                text(
                    f"CALL refresh_continuous_aggregate('{source.name}', "
                    "CAST(:start AS timestamptz), CAST(:end AS timestamptz))"
                ),
                {"start": start - luft, "end": end + luft},
            )
        await self._session.commit()

    async def compute_and_store(self, grow_id: str) -> list[MetricValue]:
        values = await self.compute_now(grow_id)
        await self.store(grow_id, values)
        return values

    async def recompute_history(
        self, grow_id: str, start: datetime, end: datetime, step: timedelta
    ) -> int:
        """Rechnet die Kennzahlen über einen vergangenen Zeitraum nachträglich.

        Für einen Grow, der schon Daten hat, oder nach einer Korrektur an einer Formel.
        Bewusst schrittweise statt in einem Zug: ein 104-Tage-Grow im Zehn-Sekunden-Takt
        würde alles andere aus dem Speicher drängen.
        """
        written = 0
        moment = start
        while moment <= end:
            readings = await self._readings_at(grow_id, moment)
            values: list[MetricValue] = []
            for zone_id, quantities in readings.items():
                values.extend(self._climate_metrics(zone_id, quantities))
            gradient = self._zone_gradient(readings)
            if gradient is not None:
                values.append(gradient)
            written += await self.store(grow_id, values, at=moment)
            moment += step
        log.info(
            "Kennzahlen nachgerechnet",
            extra={"grow": grow_id, "written": written, "step_s": step.total_seconds()},
        )
        return written

    # ── Datenzugriff ───────────────────────────────────────────────────────────

    async def _current_readings(self, grow_id: str) -> dict[str, dict[str, float]]:
        """Letzte Werte je Zone und Messgröße, aus `Sensor.last_value`.

        Veraltete Werte werden ausgelassen: eine Kennzahl aus einem zehn Minuten alten
        Feuchtewert wäre eine Behauptung, keine Messung (§35).
        """
        now = self._clock.now()
        sensors = (
            await self._session.scalars(
                select(Sensor).where(
                    Sensor.grow_id == grow_id,
                    Sensor.enabled.is_(True),
                    Sensor.last_value.is_not(None),
                )
            )
        ).all()

        readings: dict[str, dict[str, float]] = {}
        for sensor in sensors:
            if sensor.last_seen_at is None:
                continue
            if (now - sensor.last_seen_at).total_seconds() > sensor.stale_after_s:
                continue
            if sensor.last_value is None:
                continue
            zone = sensor.zone_id or ""
            readings.setdefault(zone, {})[sensor.sensor_type_id] = sensor.last_value
        return readings

    async def _readings_at(
        self, grow_id: str, moment: datetime, tolerance: timedelta = timedelta(minutes=5)
    ) -> dict[str, dict[str, float]]:
        """Werte je Zone zu einem vergangenen Zeitpunkt, für das Nachrechnen."""
        rows = (
            await self._session.execute(
                select(
                    Measurement.zone_id,
                    Measurement.sensor_type_id,
                    Measurement.value,
                    Measurement.time,
                )
                .where(
                    Measurement.grow_id == grow_id,
                    Measurement.time >= moment - tolerance,
                    Measurement.time <= moment,
                    Measurement.quality > 0.0,
                )
                .order_by(Measurement.time)
            )
        ).all()
        readings: dict[str, dict[str, float]] = {}
        for zone_id, sensor_type_id, value, _ in rows:
            readings.setdefault(zone_id or "", {})[sensor_type_id] = value
        return readings

    async def zone_names(self, grow_id: str) -> dict[str, str]:
        """Zuordnung Zonen-ID → Schlüssel, für die Anzeige."""
        zones = (await self._session.scalars(select(Zone).where(Zone.grow_id == grow_id))).all()
        return {zone.id: zone.key for zone in zones}
