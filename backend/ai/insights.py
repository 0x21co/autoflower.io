"""Insights: Beobachtungen, keine Aktionen (Spec §28, §29, §55, WP-020a).

§29 nennt vier Muster, die eine Anlage bemerken soll, und alle vier stehen hier:

* **„RH steigt schneller als normal"** — die Änderungsrate gegen die Vorgeschichte dieses
  Grows (WP-020a).
* **„Sensor A weicht ungewöhnlich stark von Sensor B ab"** — zwei Sensoren derselben
  Messgröße, die auseinanderlaufen (WP-020a).
* **„Temperatur reagiert trotz höherer Lüfterleistung nicht"** — die Wirkungsmessung am
  Audit Log (§51, WP-020b).
* **„Energieverbrauch der Abluft seit drei Tagen erhöht"** — Tagesdurchschnitt gegen die
  Wochen davor (§39, WP-020b).

**Ein Insight handelt nicht.** Er ist eine Beobachtung auf Autonomie-Level 1 (§3): „das ist
mir aufgefallen". Der Weg zur Aktion führt über Empfehlungen (§31) und die Autonomie-Level
— nie direkt von hier. Wer diesem Modul eine Schaltfunktion gibt, umgeht die Safety Policy
(ADR-0004) und das Audit Log.

**Was „normal" ist, ist die Vorgeschichte dieses Grows** — kein fester Schwellwert. Ein
Grow im Zelt mit 200 W hat andere Raten als eines im Keller, und ein Schwellwert, der für
beide passt, passt für keinen.

**Median und MAD statt Mittelwert und Standardabweichung.** Die Standardabweichung wird von
genau den Spitzen aufgebläht, die gesucht werden: eine einzige Stunde mit +5 %/10 min hebt
die Schwelle so weit, dass die nächste nicht mehr auffällt. Der Median interessiert sich
nicht dafür, und die mittlere absolute Abweichung vom Median (MAD) auch nicht.
"""

from __future__ import annotations

import enum
import statistics
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import DateTime, Enum, ForeignKey, Index, Integer, String, Text, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.logging import get_logger
from core.models import HasMetadata, JsonDict, Timestamped, UUIDPrimaryKey
from sensors.models import DerivedMetric, Measurement, Sensor

log = get_logger(__name__)

ENGINE_VERSION = "insights_v1"
"""Kennung der Erkennungslogik, die einen Insight zuletzt bestätigt hat (WP-244).

Kein Sprachmodell ist beteiligt — die Version identifiziert trotzdem die Rechnung, die
zu einem Fund führte, damit Feedback („hilfreich"/„nicht hilfreich") später mit der
Version verglichen werden kann, die es ausgelöst hat (Produktkonzept PI-07, Akzeptanz 4:
„Feedback wird mit Kontext und Modell-/Softwareversion gespeichert")."""

MAD_TO_SIGMA = 1.4826
"""Umrechnung MAD → Standardabweichung für normalverteilte Daten.

Damit ist „drei Sigma" hier dasselbe wie sonst, nur robust gerechnet. Die Zahl ist eine
mathematische Konstante und keine Einstellung — deshalb steht sie hier und nicht in der
Konfiguration.
"""

DEVIATION_SIGMA = 4.0
"""Ab wie vielen (robusten) Sigma eine Rate als ungewöhnlich gilt.

Vier, nicht drei: bei einer Messreihe im 10-Sekunden-Takt sind auch drei Sigma noch oft
erreicht, und ein Insight, der jeden Tag anschlägt, wird weggelesen. Die Zahl ist eine
Festlegung und keine Messung — darum steht sie hier mit Begründung.
"""

FLAT_HISTORY_FACTOR = 3.0
"""Faktor für den Fall, dass die Vorgeschichte **keine** Streuung zeigt.

Dann gibt es keine Sigma-Aussage, und ein kleiner Boden auf die Streuung wäre zu scharf:
bei einem Sensor mit grober Auflösung sind alle Änderungen gleich gross, und jede zweite
Bewegung wäre ein Insight. Drei ist eine Festlegung — sie steht hier mit Begründung und
nicht im Code verstreut.
"""

MIN_BASELINE_SAMPLES = 30
"""Wie viele Vergleichswerte die Vorgeschichte mindestens haben muss.

Unter dreissig ist „normal" geraten. Dann gibt es keinen Insight, sondern nichts — und das
ist die richtige Antwort, nicht die vorsichtige.
"""


class InsightKind(enum.StrEnum):
    """Welches Muster aus §29 erkannt wurde."""

    RATE = "rate"
    """Eine Messgröße ändert sich schneller als in diesem Grow üblich."""

    SENSOR_DISAGREEMENT = "sensor_disagreement"
    """Zwei Sensoren derselben Messgröße laufen auseinander."""

    NO_EFFECT = "no_effect"
    """Eine Aktion zeigt keine Wirkung (WP-020b)."""

    ENERGY_DRIFT = "energy_drift"
    """Der Verbrauch eines Geräts ist dauerhaft gestiegen (WP-020b)."""

    GROWTH_DECLINE = "growth_decline"
    """Die Wachstumsrate liegt deutlich unter dem für diesen Grow üblichen Wert (WP-242)."""

    JOINT_FINDING = "joint_finding"
    """Mehrere unabhängige Beobachtungen aus verschiedenen Bereichen (Klima, Blatt, Wasser,
    Bild) treten im selben Lauf gleichzeitig auf (WP-242, PI-05). Ersetzt die einzelnen
    Beobachtungen, aus denen er entstanden ist — kein zusätzlicher Alarm, ein
    zusammengefasster."""


class Insight(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Eine Beobachtung (Spec §29).

    **Ein anhaltender Zustand ist ein Insight**, nicht einer je Zyklus: bei einem offenen
    wird `last_seen_at` und `occurrences` fortgeschrieben. Die Lehre aus WP-042 — dort waren
    es 7.800 gleiche Audit-Zeilen an einem Tag —, diesmal von Anfang an.
    """

    __tablename__ = "insight"
    __table_args__ = (
        Index("ix_insight_grow_time", "grow_id", "first_seen_at"),
        Index("ix_insight_open", "grow_id", "kind", "subject", "resolved_at"),
    )

    grow_id: Mapped[str] = mapped_column(ForeignKey("grow.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[InsightKind] = mapped_column(
        Enum(InsightKind, name="insight_kind"), nullable=False
    )

    subject: Mapped[str] = mapped_column(String(120), nullable=False)
    """Worauf sich die Beobachtung bezieht — Messgröße, Sensorpaar, Gerät.

    Teil der Identität: „RH steigt schnell" und „CO2 steigt schnell" sind zwei
    Beobachtungen, nicht eine.
    """

    message: Mapped[str] = mapped_column(Text, nullable=False)
    """Ein Satz in der Sprache des Benutzers."""

    evidence: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Die Zahlen, auf denen die Beobachtung beruht (§55).

    „RH steigt ungewöhnlich schnell" ohne Zahlen ist eine Behauptung. Mit „+4,2 %/10 min,
    üblich sind 0,8 ± 0,5" kann jemand widersprechen — und genau das soll er können.
    """

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    occurrences: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    """Wann der Zustand vorbei war.

    Ein Insight wird **nicht gelöscht**: dass etwas aufgefallen ist, bleibt Teil der
    Geschichte des Grows (§41).
    """

    engine_version: Mapped[str] = mapped_column(String(32), default=ENGINE_VERSION, nullable=False)
    """Welche Fassung der Erkennung diesen Insight zuletzt bestätigt hat (WP-244) — bei
    jedem `record()`-Aufruf neu gesetzt, auch für einen schon offenen Insight, damit sie
    immer die Version trägt, die ihn **zuletzt** ausgelöst hat."""

    feedback_helpful: Mapped[bool | None] = mapped_column(default=None)
    """`True`/`False` — „hilfreich" oder „nicht hilfreich" (WP-244). `None`: kein
    Feedback. Das ist ein Urteil über den Hinweis selbst, kein Zustand der Anlage —
    es ändert nichts an `resolved_at`."""

    feedback_comment: Mapped[str | None] = mapped_column(Text, default=None)
    feedback_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)


# ── Robuste Statistik ──────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Baseline:
    """Was in diesem Grow üblich ist."""

    median: float
    mad: float
    samples: int

    @property
    def sigma(self) -> float:
        """Robuste Streuung, oder 0, wenn die Vorgeschichte keine zeigt."""
        return self.mad * MAD_TO_SIGMA

    def is_unusual(self, value: float) -> bool:
        """Ob `value` für diese Vorgeschichte ungewöhnlich ist.

        Drei Fälle, und der dritte ist der wichtigste:

        1. **Es gibt eine Streuung** → die Sigma-Regel: mehr als `DEVIATION_SIGMA` robuste
           Sigma über dem Median.
        2. **Keine Streuung, aber ein Median > 0** → keine Sigma-Aussage möglich, also eine
           Faktor-Regel: mindestens dreimal so gross wie üblich. Der Fall entsteht bei
           Sensoren mit grober Auflösung, deren Änderungen immer gleich gross sind — mit
           einem kleinen Sigma-Boden wäre dort jede zweite Bewegung ein Insight. (Genau das
           ist beim Schreiben der Tests passiert: eine künstlich ruhige Reihe hat einen
           Insight ausgelöst.)
        3. **Keine Streuung und Median 0** → **keine Aussage**. Eine Vorgeschichte ohne jede
           Bewegung sagt nicht, was eine ungewöhnliche Bewegung wäre; „ein Sensor stand
           still" und „die Umgebung war stabil" sind von hier nicht zu unterscheiden. Aus
           einer solchen Reihe eine Auffälligkeit zu schliessen wäre geraten.
        """
        magnitude = abs(value)
        if self.mad > 0.0:
            return magnitude - self.median > DEVIATION_SIGMA * self.sigma
        if self.median > 0.0:
            return magnitude >= FLAT_HISTORY_FACTOR * self.median
        return False


def baseline_of(values: Sequence[float], *, minimum: int = MIN_BASELINE_SAMPLES) -> Baseline | None:
    """Median und MAD einer Reihe, oder `None` bei zu wenigen Werten.

    `None` heisst „ich weiss nicht, was normal ist" — und das ist die richtige Antwort, nicht
    die vorsichtige. Ein geratenes „normal" erzeugt Insights, die nichts bedeuten, und danach
    liest niemand mehr einen.

    **`minimum` ist ausdrücklich ein Parameter geworden**, weil die Untergrenze von der
    Bedeutung der Werte abhängt und nicht von der Rechnung: 30 Stundenmittel sind eine
    Vorgeschichte, 30 Tageswerte wären ein Monat Wartezeit. Eine feste Zahl hier hätte
    still `None` geliefert, weil eine andere Auswertung gegen eine Schwelle liefe, die für
    etwas anderes gedacht war.
    """
    if len(values) < minimum:
        return None
    median = statistics.median(values)
    mad = statistics.median([abs(value - median) for value in values])
    return Baseline(median=median, mad=mad, samples=len(values))


# ── Speichern mit Entprellung ──────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Observation:
    """Eine Beobachtung, bevor sie gespeichert ist."""

    kind: InsightKind
    subject: str
    message: str
    evidence: dict[str, Any]


async def record(
    session: AsyncSession, *, grow_id: str, observation: Observation, now: datetime
) -> Insight:
    """Legt eine Beobachtung ab — oder schreibt die offene fort.

    **Ein anhaltender Zustand ist ein Insight.** Bei einem offenen mit derselben Art und
    demselben Gegenstand werden `last_seen_at`, `occurrences` und die Belege aktualisiert;
    `first_seen_at` bleibt, denn „seit wann" ist die halbe Information.

    Der Text wird ebenfalls aktualisiert: er enthält aktuelle Zahlen, und eine Meldung von
    vor zwei Stunden neben frischen Belegen wäre ein Widerspruch in einer Zeile.
    """
    existing = await session.scalar(
        select(Insight).where(
            Insight.grow_id == grow_id,
            Insight.kind == observation.kind,
            Insight.subject == observation.subject,
            Insight.resolved_at.is_(None),
        )
    )
    if existing is not None:
        existing.last_seen_at = now
        existing.occurrences += 1
        existing.message = observation.message
        existing.evidence = observation.evidence
        existing.engine_version = ENGINE_VERSION
        await session.flush()
        return existing

    insight = Insight(
        grow_id=grow_id,
        kind=observation.kind,
        subject=observation.subject,
        message=observation.message,
        evidence=observation.evidence,
        first_seen_at=now,
        last_seen_at=now,
        engine_version=ENGINE_VERSION,
    )
    session.add(insight)
    await session.flush()
    log.info(
        "Insight",
        extra={"grow": grow_id, "art": observation.kind.value, "gegenstand": observation.subject},
    )
    return insight


async def resolve_missing(
    session: AsyncSession,
    *,
    grow_id: str,
    seen: set[tuple[InsightKind, str]],
    kinds: set[InsightKind],
    now: datetime,
) -> int:
    """Schliesst offene Insights, die in diesem Lauf **nicht** mehr aufgefallen sind.

    Nur für die Arten, die in diesem Lauf überhaupt geprüft wurden (`kinds`): sonst
    schliesst ein Lauf, der nur Raten prüft, die Beobachtungen zu Sensoren — und die wären
    dann „vorbei", ohne dass jemand nachgesehen hat.

    Geschlossen, nicht gelöscht: dass etwas aufgefallen ist, bleibt Teil der Geschichte des
    Grows (§41).
    """
    open_ones = list(
        (
            await session.scalars(
                select(Insight).where(
                    Insight.grow_id == grow_id,
                    Insight.resolved_at.is_(None),
                    Insight.kind.in_(kinds),
                )
            )
        ).all()
    )
    closed = 0
    for insight in open_ones:
        if (insight.kind, insight.subject) not in seen:
            insight.resolved_at = now
            closed += 1
    if closed:
        await session.flush()
    return closed


# ── Detektor: ungewöhnliche Änderungsrate (§29) ──────────────────────────────

RATE_WINDOW = timedelta(minutes=30)
"""Fenster, über das die aktuelle Rate gerechnet wird.

Dreissig Minuten: kurz genug, um einen Feuchtesprung nach Lights-Off zu sehen (§43), lang
genug, dass ein einzelner Ausreisser sie nicht bestimmt.
"""

BASELINE_WINDOW = timedelta(days=7)
"""Wie weit zurück „üblich" reicht.

Eine Woche: genug Vergleichswerte, und nah genug an der aktuellen Phase. Über einen ganzen
Grow gerechnet wäre „normal" ein Mittel aus Sämling und Blüte — und damit für beide
falsch.
"""


async def detect_rate_anomalies(
    session: AsyncSession, *, grow_id: str, now: datetime
) -> list[Observation]:
    """„RH steigt schneller als normal" (§29).

    Gerechnet wird die Rate je 30-Minuten-Fenster aus Stundenmitteln der letzten Woche;
    verglichen wird die aktuelle Rate damit. Beides aus derselben Quelle, damit nicht ein
    Rohwert gegen ein Aggregat steht.

    **Die Stundenmittel entstehen hier, nicht in `measurement_1h`.** Die Verdichtung
    materialisiert bis zu einem Wasserzeichen, und nachträglich eingefügte Zeilen davor
    sind unsichtbar, bis der nächste Refresh läuft — für eine Aussage darüber, was
    „üblich" ist, wäre das eine Vorgeschichte mit Löchern. Eine Woche Rohdaten sind bei
    10-Sekunden-Takt rund 60.000 Zeilen je Sensor; gemessen kostet das rund 20 ms.

    **Nur Anstiege über der Schwelle, in beide Richtungen ausgewertet:** ein schneller
    Abfall der Feuchte ist genauso ungewöhnlich wie ein schneller Anstieg, und §29 nennt
    zwar den Anstieg, meint aber das Ungewöhnliche.
    """
    from sqlalchemy import text

    rows = (
        await session.execute(
            text(
                """
                SELECT sensor_type_id,
                       MIN(unit)                    AS unit,
                       date_trunc('hour', time)     AS bucket,
                       AVG(value)                   AS avg_value
                  FROM measurement
                 WHERE grow_id = :grow_id
                   AND time >= :since
                   AND quality > 0
                 GROUP BY sensor_type_id, date_trunc('hour', time)
                 ORDER BY sensor_type_id, bucket
                """
            ),
            {"grow_id": grow_id, "since": now - BASELINE_WINDOW},
        )
    ).all()

    by_quantity: dict[str, list[tuple[datetime, float, str]]] = {}
    for row in rows:
        if row.avg_value is None:
            continue
        by_quantity.setdefault(row.sensor_type_id, []).append(
            (row.bucket, float(row.avg_value), row.unit)
        )

    observations: list[Observation] = []
    for quantity, series in by_quantity.items():
        if len(series) < MIN_BASELINE_SAMPLES + 1:
            continue
        unit = series[-1][2]

        # Änderung je Stunde, auf das Fenster umgerechnet: die Vorgeschichte ohne den
        # letzten Punkt, damit die aktuelle Rate nicht ihre eigene Baseline mitbestimmt.
        factor = RATE_WINDOW.total_seconds() / 3600.0
        changes = [
            abs(series[index][1] - series[index - 1][1]) * factor
            for index in range(1, len(series) - 1)
        ]
        baseline = baseline_of(changes)
        if baseline is None:
            continue

        current = (series[-1][1] - series[-2][1]) * factor
        if not baseline.is_unusual(current):
            continue

        direction = "steigt" if current > 0 else "fällt"
        label = await _label_of(session, quantity)
        observations.append(
            Observation(
                kind=InsightKind.RATE,
                subject=quantity,
                message=(
                    f"{label} {direction} ungewöhnlich schnell: "
                    f"{current:+.2f} {unit} je 30 min, üblich sind "
                    f"{baseline.median:.2f}"
                    + (
                        f" ± {baseline.sigma:.2f}."
                        if baseline.mad > 0.0
                        else f" (ohne Streuung in der Vorgeschichte, "
                        f"auffällig ab {FLAT_HISTORY_FACTOR:g}-fach)."
                    )
                ),
                evidence={
                    "quantity": quantity,
                    "unit": unit,
                    "current_per_30min": round(current, 3),
                    "usual_per_30min": round(baseline.median, 3),
                    "spread": round(baseline.sigma, 3),
                    "rule": (
                        f"mehr als {DEVIATION_SIGMA:g} robuste Sigma über dem Üblichen"
                        if baseline.mad > 0.0
                        else f"mindestens {FLAT_HISTORY_FACTOR:g}-fach des Üblichen "
                        f"(die Vorgeschichte zeigt keine Streuung)"
                    ),
                    "threshold_sigma": DEVIATION_SIGMA,
                    "baseline_samples": baseline.samples,
                    "baseline_window_days": BASELINE_WINDOW.days,
                    "method": "Median und MAD über die letzten 7 Tage dieses Grows",
                },
            )
        )
    return observations


# ── Detektor: sinkendes Wachstum (WP-242, PI-05) ────────────────────────────────

GROWTH_BASELINE_WINDOW = timedelta(days=30)
"""So lang wie möglich: `growth_rate` entsteht höchstens einmal täglich (WP-237,
`CanopyScheduler`) — eine Vorgeschichte im 7-Tage-Fenster der übrigen Detektoren (oben)
läte kaum je `MIN_GROWTH_SAMPLES` Punkte. Dreissig Tage sind die kürzeste Spanne, die
überhaupt genug tägliche Werte liefern kann."""

MIN_GROWTH_SAMPLES = 10
"""Niedriger als `MIN_BASELINE_SAMPLES` (30): bei höchstens einem Wert pro Tag wäre
Dreissig ein Monat Wartezeit bis zum ersten möglichen Befund — `minimum` ist bei
`baseline_of` ein Parameter, keine feste Konstante, weil die Untergrenze von der
Bedeutung der Werte abhängt, nicht von der Rechnung."""

METRIC_LABELS: dict[str, str] = {
    "growth_rate": "Wachstumsrate",
}
"""Deutsche Bezeichnung abgeleiteter Kennzahlen für Insight-Meldungen.

`_label_of()` schlägt `SensorType` nach — für `derived_metric`-Kennzahlen (WP-237/240a)
gibt es dort keine Zeile, sie sind kein Sensor-Typ (Spec §7 gilt nur für Rohmesswerte).
Dieselbe Art Duplikat wie `sensors/metrics.py::UNITS` gegenüber
`frontend/lib/format.ts::METRIC_UNIT`: Backend-Meldungstext und Frontend-Beschriftung
laufen in diesem Projekt ohne gemeinsame Quelle, es gibt kein Codegen dafür — hier steht
nur, was dieser Detektor tatsächlich braucht, nicht jede Kennzahl."""


async def detect_growth_decline(
    session: AsyncSession, *, grow_id: str, now: datetime
) -> list[Observation]:
    """„Seit drei Beobachtungen wächst der Bestand langsamer" (Hardwareplan §16).

    **Anders als `detect_rate_anomalies`: nicht die Änderungsrate ist die Auffälligkeit,
    sondern der Wert selbst.** `growth_rate` (WP-237) ist bereits eine Rate (%/Tag) — eine
    „Rate der Rate" wäre eine andere, hier nicht gemeinte Aussage (Beschleunigung statt
    Wachstum). Auffällig ist, wenn die jüngste Wachstumsrate deutlich **unter** dem für
    diesen Grow Üblichen liegt — nicht jede Abweichung: schnelleres Wachstum als sonst ist
    kein Befund, den jemand lesen will.

    **Alle Zonen zusammen, keine Aufteilung** — dieselbe Vereinfachung wie bei den übrigen
    Detektoren in dieser Datei (`detect_rate_anomalies` unterscheidet ebenfalls keine
    Zonen). Ein Grow mit stark unterschiedlichen Zonen-Wachstumsraten würde sie in einer
    gemeinsamen Baseline mitteln; das ist eine bekannte Grenze, keine für dieses WP
    behobene.
    """
    rows = (
        await session.execute(
            select(DerivedMetric.time, DerivedMetric.value)
            .where(
                DerivedMetric.grow_id == grow_id,
                DerivedMetric.metric == "growth_rate",
                DerivedMetric.time >= now - GROWTH_BASELINE_WINDOW,
                DerivedMetric.time <= now,
            )
            .order_by(DerivedMetric.time)
        )
    ).all()
    if len(rows) < MIN_GROWTH_SAMPLES + 1:
        return []

    history = [float(value) for _, value in rows[:-1]]
    current = float(rows[-1][1])
    baseline = baseline_of(history, minimum=MIN_GROWTH_SAMPLES)
    if baseline is None or baseline.median <= 0.0:
        # Kein positiver Median heisst: schon die Vorgeschichte zeigt kein verlässliches
        # Wachstum — dann ist ein weiterer niedriger Wert keine neue Aussage (dieselbe
        # „keine Aussage möglich"-Regel wie in `Baseline.is_unusual`, Fall 3).
        return []

    threshold = (
        baseline.median - DEVIATION_SIGMA * baseline.sigma
        if baseline.mad > 0.0
        else baseline.median / FLAT_HISTORY_FACTOR
    )
    if current >= threshold:
        return []

    label = METRIC_LABELS.get("growth_rate", "growth_rate")
    return [
        Observation(
            kind=InsightKind.GROWTH_DECLINE,
            subject="growth_rate",
            message=(
                f"{label} liegt deutlich unter dem für diesen Grow üblichen Wert: "
                f"{current:.2f} %/Tag, üblich sind {baseline.median:.2f}"
                + (
                    f" ± {baseline.sigma:.2f}."
                    if baseline.mad > 0.0
                    else " (ohne Streuung in der Vorgeschichte, auffällig unter einem "
                    "Drittel des Üblichen)."
                )
            ),
            evidence={
                "quantity": "growth_rate",
                "unit": "percent_per_day",
                "current": round(current, 3),
                "usual": round(baseline.median, 3),
                "spread": round(baseline.sigma, 3),
                "threshold": round(threshold, 3),
                "baseline_samples": baseline.samples,
                "baseline_window_days": GROWTH_BASELINE_WINDOW.days,
                "method": "Median und MAD der Wachstumsrate über die letzten 30 Tage dieses Grows",
            },
        )
    ]


# ── Detektor: Sensoren, die auseinanderlaufen (§29) ────────────────────────────

DISAGREEMENT_WINDOW = timedelta(hours=1)
"""Fenster für den Vergleich zweier Sensoren."""

MIN_DISAGREEMENT_SAMPLES = 5
"""Wie viele Werte je Sensor im Fenster liegen müssen.

Fünf: unter drei ist ein Mittelwert Zufall, und ein Insight aus zwei Messwerten wäre eine
Behauptung über einen Sensor, die auf einem Wackelkontakt beruhen kann.
"""


async def detect_sensor_disagreement(
    session: AsyncSession, *, grow_id: str, now: datetime
) -> list[Observation]:
    """„Sensor A weicht ungewöhnlich stark von Sensor B ab" (§29).

    Verglichen werden Sensoren **derselben Messgröße** im selben Grow. Was „ungewöhnlich"
    ist, kommt aus dem Sensortyp: `SensorType.min_value`/`max_value` spannen den Bereich auf,
    in dem die Größe überhaupt liegt, und ein Zehntel davon ist die Schwelle.

    **Zonen werden mitgenannt, aber nicht ausgeschlossen.** Zwei Temperaturfühler in Canopy
    und Root Zone *sollen* verschieden messen (§22) — der Insight sagt darum, welche Zonen
    beteiligt sind, und überlässt die Deutung dem Menschen. Sie automatisch
    herauszurechnen hiesse, den häufigsten echten Fund zu verstecken: zwei Fühler in
    derselben Zone, von denen einer driftet.
    """
    from sensors.models import SensorType

    sensors = list(
        (
            await session.scalars(
                select(Sensor).where(Sensor.grow_id == grow_id, Sensor.enabled.is_(True))
            )
        ).all()
    )
    by_quantity: dict[str, list[Sensor]] = {}
    for sensor in sensors:
        by_quantity.setdefault(sensor.sensor_type_id, []).append(sensor)

    observations: list[Observation] = []
    for quantity, group in by_quantity.items():
        if len(group) < 2:
            continue
        sensor_type = await session.get(SensorType, quantity)
        span = _span_of(sensor_type)
        if span is None:
            continue
        threshold = span * 0.1

        averages: dict[str, tuple[float, int]] = {}
        for sensor in group:
            values = list(
                (
                    await session.scalars(
                        select(Measurement.value).where(
                            Measurement.sensor_id == sensor.id,
                            Measurement.time >= now - DISAGREEMENT_WINDOW,
                            Measurement.quality > 0.0,
                        )
                    )
                ).all()
            )
            if len(values) >= MIN_DISAGREEMENT_SAMPLES:
                averages[sensor.id] = (statistics.fmean(values), len(values))

        if len(averages) < 2:
            continue

        ordered = sorted(averages.items(), key=lambda item: item[1][0])
        low_id, (low_value, low_count) = ordered[0]
        high_id, (high_value, high_count) = ordered[-1]
        difference = high_value - low_value
        if difference <= threshold:
            continue

        names = {sensor.id: sensor for sensor in group}
        low, high = names[low_id], names[high_id]
        observations.append(
            Observation(
                kind=InsightKind.SENSOR_DISAGREEMENT,
                # Sortiert, damit dasselbe Paar immer denselben Gegenstand ergibt — sonst
                # entstehen zwei Insights für eine Beobachtung.
                subject=f"{quantity}:{'|'.join(sorted([low_id, high_id]))}",
                message=(
                    f"{low.name} und {high.name} messen "
                    f"{sensor_type.name if sensor_type is not None else quantity} "
                    f"unterschiedlich: "
                    f"{low_value:.1f} gegen {high_value:.1f} "
                    f"({difference:.1f} Unterschied, ab {threshold:.1f} auffällig)."
                    + _zone_hint(low, high)
                ),
                evidence={
                    "quantity": quantity,
                    "lower": {
                        "sensor": low.name,
                        "value": round(low_value, 2),
                        "samples": low_count,
                    },
                    "higher": {
                        "sensor": high.name,
                        "value": round(high_value, 2),
                        "samples": high_count,
                    },
                    "difference": round(difference, 2),
                    "threshold": round(threshold, 2),
                    "window_minutes": int(DISAGREEMENT_WINDOW.total_seconds() // 60),
                    "method": "Mittelwerte der letzten Stunde, Schwelle 10 % des Messbereichs",
                },
            )
        )
    return observations


async def _label_of(session: AsyncSession, quantity: str) -> str:
    """Der menschliche Name einer Messgröße — „Luftfeuchtigkeit", nicht `humidity`.

    Die Meldung eines Insights ist **Benutzertext** und steht in der Oberfläche. Der
    Schlüssel gehört in die Belege, nicht in den Satz — dieselbe Lehre wie bei den
    Tabellenbeschreibungen im Export (WP-036a) und den 409-Meldungen (WP-041a). Dritter Ort,
    gleiche Ursache: ein Feld kann Entwicklertext sein und Benutzertext werden.
    """
    from sensors.models import SensorType

    sensor_type = await session.get(SensorType, quantity)
    return sensor_type.name if sensor_type is not None else quantity


def _span_of(sensor_type: object) -> float | None:
    """Messbereich eines Sensortyps, oder `None`, wenn er offen ist.

    Ohne Bereich gibt es keine Schwelle, die etwas bedeutet — bei `flow` (0 bis offen) wäre
    jede Zahl beliebig. Dann lieber kein Insight.
    """
    minimum = getattr(sensor_type, "min_value", None)
    maximum = getattr(sensor_type, "max_value", None)
    if minimum is None or maximum is None or maximum <= minimum:
        return None
    return float(maximum) - float(minimum)


def _zone_hint(low: Sensor, high: Sensor) -> str:
    """Nennt die Zonen, wenn sie verschieden sind.

    Zwei Fühler in Canopy und Root Zone *sollen* verschieden messen (§22). Der Insight sagt
    das, statt es wegzurechnen — und ohne zu behaupten, es sei in Ordnung.
    """
    if low.zone_id and high.zone_id and low.zone_id != high.zone_id:
        return " Die beiden hängen in verschiedenen Zonen — das kann so gewollt sein."
    if low.zone_id == high.zone_id and low.zone_id:
        return " Beide hängen in derselben Zone."
    return ""


# ── Multivariate Befunde (WP-242, PI-05) ────────────────────────────────────────

QUANTITY_DOMAINS: dict[str, str] = {
    "temperature": "Klima",
    "humidity": "Klima",
    "co2": "Klima",
    "vpd": "Klima",
    "dew_point": "Klima",
    "absolute_humidity": "Klima",
    "light": "Klima",
    "ppfd": "Klima",
    "leaf_temperature": "Blatt",
    "leaf_vpd": "Blatt",
    "leaf_air_delta": "Blatt",
    "water_usage": "Wasser",
    "substrate_moisture": "Wasser",
    "water_temperature": "Wasser",
    "growth_rate": "Wachstum",
    "canopy_cover": "Wachstum",
}
"""Grobe Bereichszuordnung für die Zusammenführung gleichzeitiger Befunde.

Deckt sich mit `KI_VISION_HARDWAREPLAN.md` §16 („Umgebung, Blatttemperatur,
Wasserhaushalt und Bildentwicklung"). Ein Schlüssel, der hier fehlt (`ec`, `ph`, `power`
— jeder künftige Plugin-Sensor-Typ, Spec §7), bleibt unklassifiziert und nimmt an keiner
Zusammenführung teil: lieber ein einzelner Alarm ohne Bereich als eine erfundene
Zuordnung."""


def _merge_multivariate(observations: list[Observation]) -> list[Observation]:
    """Fasst gleichzeitige Beobachtungen aus verschiedenen Bereichen zu einem
    gemeinsamen Befund zusammen (WP-242, PI-05, Hardwareplan §16).

    **Nur `RATE`- und `GROWTH_DECLINE`-Beobachtungen nehmen teil.** Beide beschreiben eine
    Messgröße oder eine Wachstumskennzahl, nie eine Geräteaktion.
    `SENSOR_DISAGREEMENT`, `NO_EFFECT` und `ENERGY_DRIFT` bleiben unangetastet — sie über
    Bereiche hinweg mitzumischen würde einer Geräteaktion eine Ursache unterstellen, die
    niemand belegt hat. Genau das verbietet Akzeptanz #4 dieses WP.

    **Gleichzeitigkeit ist die einzige Regel, keine inhaltliche Verknüpfung.** Zwei
    Bereiche, die im selben Lauf auffallen, müssen nicht zusammenhängen — die Meldung
    behauptet das auch nicht (vgl. das Beispiel im Hardwareplan: „Eine Ursache ist daraus
    nicht belegt").
    """
    by_domain: dict[str, list[Observation]] = {}
    rest: list[Observation] = []
    for observation in observations:
        domain = (
            QUANTITY_DOMAINS.get(observation.subject)
            if observation.kind in (InsightKind.RATE, InsightKind.GROWTH_DECLINE)
            else None
        )
        if domain is None:
            rest.append(observation)
            continue
        by_domain.setdefault(domain, []).append(observation)

    involved = sorted(domain for domain, items in by_domain.items() if items)
    if len(involved) < 2:
        return [*rest, *(obs for items in by_domain.values() for obs in items)]

    components = [obs for domain in involved for obs in by_domain[domain]]
    return [*rest, _joint_observation(components, involved)]


def _joint_observation(components: list[Observation], domains: list[str]) -> Observation:
    # **Fliesstext, keine Zeilenumbrüche.** `Insight.message` ist „ein Satz in der Sprache
    # des Benutzers" (Klassendoc oben) — jede andere Meldung in dieser Datei ist Prosa,
    # keine Liste. Die Oberfläche (`frontend/app/insights/page.tsx::insight-story-lead`)
    # rendert `message` ausserdem ohne `white-space: pre-line`; eingebettete `\n` würden
    # dort stillschweigend zu Leerzeichen zusammenfallen.
    satz = (
        f"Gleichzeitig auffällig in {len(domains)} Bereichen ({', '.join(domains)}): "
        + " ".join(component.message for component in components)
        + " Eine Ursache ist daraus nicht belegt; die Werte und Zeiträume stehen in den"
        " Belegen."
    )

    # Sortiert: dieselbe Kombination von Kennzahlen ergibt immer denselben Gegenstand,
    # unabhängig von der Reihenfolge, in der die Detektoren sie gefunden haben — sonst
    # entstehen zwei Insights für dieselbe gleichzeitige Beobachtung.
    subject = "+".join(sorted({component.subject for component in components}))
    return Observation(
        kind=InsightKind.JOINT_FINDING,
        subject=subject,
        message=satz,
        evidence={
            "domains": domains,
            "components": [
                {
                    "kind": component.kind.value,
                    "subject": component.subject,
                    "message": component.message,
                    "evidence": component.evidence,
                }
                for component in components
            ],
        },
    )


# ── Ein Lauf über einen Grow ──────────────────────────────────────────────────

CHECKED_KINDS = {
    InsightKind.RATE,
    InsightKind.SENSOR_DISAGREEMENT,
    InsightKind.NO_EFFECT,
    InsightKind.ENERGY_DRIFT,
    InsightKind.GROWTH_DECLINE,
    InsightKind.JOINT_FINDING,
}
"""Die Arten, die ein Lauf prüft.

Gebraucht für `resolve_missing`: **ein Lauf darf nur schliessen, was er auch geprüft hat.**
Kommt eine weitere Art dazu, muss sie hier eingetragen werden, sonst bleiben ihre
Beobachtungen ewig offen.
"""


async def analyse(session: AsyncSession, *, grow_id: str, now: datetime) -> list[Insight]:
    """Prüft einen Grow und schreibt die Beobachtungen fort.

    Reihenfolge: erkennen, zusammenführen, speichern (mit Entprellung), und was nicht mehr
    auffällt, schliessen. Der letzte Schritt ist der, den man vergisst — ohne ihn bleibt
    jeder Insight ewig offen, und die Liste ist nach einer Woche eine Sammlung alter
    Zustände.
    """
    observations = _merge_multivariate(
        [
            *await detect_rate_anomalies(session, grow_id=grow_id, now=now),
            *await detect_growth_decline(session, grow_id=grow_id, now=now),
            *await detect_sensor_disagreement(session, grow_id=grow_id, now=now),
            *await detect_ineffective_actions(session, grow_id=grow_id, now=now),
            *await detect_energy_drift(session, grow_id=grow_id, now=now),
        ]
    )

    stored = [
        await record(session, grow_id=grow_id, observation=observation, now=now)
        for observation in observations
    ]
    await resolve_missing(
        session,
        grow_id=grow_id,
        seen={(observation.kind, observation.subject) for observation in observations},
        kinds=CHECKED_KINDS,
        now=now,
    )
    return stored


# ── Detektor: Aktionen ohne Wirkung (§29, §51) ─────────────────────────────────

NO_EFFECT_WINDOW = timedelta(days=2)
"""Zeitraum, über den Aktionen desselben Geräts betrachtet werden.

Zwei Tage: lang genug für mehrere Schaltvorgänge, kurz genug, dass eine Aussage über
„jetzt" entsteht und nicht über den ganzen Grow.
"""

MIN_ACTIONS = 4
"""Wie viele bewertete Aktionen es braucht, bevor „ohne Wirkung" behauptet wird.

Eine einzelne Aktion ohne Wirkung ist normal: die Tür stand offen, ein Fenster war auf, der
Sensor hing. Erst eine Reihe davon ist eine Aussage.
"""

NO_EFFECT_SHARE = 0.75
"""Anteil wirkungsloser Aktionen, ab dem es auffällt.

Drei von vier. Darunter ist es Streuung: eine Regel, die in einem Viertel der Fälle nichts
bewirkt, kann trotzdem richtig sein — die Umgebung ändert sich.
"""


async def detect_ineffective_actions(
    session: AsyncSession, *, grow_id: str, now: datetime
) -> list[Observation]:
    """„Temperatur reagiert trotz höherer Lüfterleistung nicht" (§29).

    Die Wirkungsmessung aus WP-013 hängt am Audit Log: jeder Eintrag trägt nach dem
    Bewertungsfenster `effect` und `effectiveness`. Hier wird nur gezählt — die Bewertung
    selbst findet dort statt, und zwei Wege zu derselben Aussage wären zwei Wahrheiten.

    **`counterproductive` zählt mit und wird eigens genannt.** Es ist der interessanteste
    Fall: die Größe hat sich in die falsche Richtung bewegt, also ist entweder die Regel
    falsch gedacht oder etwas wirkt stärker dagegen. Ihn unter „ohne Wirkung" zu verstecken
    wäre die schlechtere Meldung.
    """
    from automation.effects import Effectiveness
    from automation.models import AuditEntry, SubjectType
    from devices.models import Device

    rows = (
        await session.execute(
            select(
                AuditEntry.subject_id,
                AuditEntry.effectiveness,
                AuditEntry.automation_name,
                Device.name,
            )
            .join(Device, Device.id == AuditEntry.subject_id, isouter=True)
            .where(
                AuditEntry.grow_id == grow_id,
                AuditEntry.subject_type == SubjectType.DEVICE,
                AuditEntry.occurred_at >= now - NO_EFFECT_WINDOW,
                AuditEntry.effectiveness.is_not(None),
            )
        )
    ).all()

    by_device: dict[str, list[tuple[str, str | None]]] = {}
    names: dict[str, str] = {}
    for row in rows:
        by_device.setdefault(row.subject_id, []).append(
            (str(row.effectiveness), row.automation_name)
        )
        # `isouter`: das Audit Log überlebt das Gerät (§56). Ein Eintrag zu einem
        # gelöschten Gerät behält dann seine Kennung als Namen — besser als keine Meldung.
        names[row.subject_id] = row.name or row.subject_id

    observations: list[Observation] = []
    for device_id, judged in by_device.items():
        if len(judged) < MIN_ACTIONS:
            continue
        without = [
            value
            for value, _ in judged
            if value in {Effectiveness.NONE.value, Effectiveness.COUNTERPRODUCTIVE.value}
        ]
        share = len(without) / len(judged)
        if share < NO_EFFECT_SHARE:
            continue

        against = sum(1 for value in without if value == Effectiveness.COUNTERPRODUCTIVE.value)
        rules = sorted({name for _, name in judged if name})
        message = (
            f"{names[device_id]} schaltet, ohne dass sich etwas ändert: "
            f"{len(without)} von {len(judged)} Eingriffen der letzten "
            f"{NO_EFFECT_WINDOW.days} Tage blieben ohne messbare Wirkung."
        )
        if against:
            message += (
                f" Bei {against} davon ging die Messgröße in die falsche Richtung — "
                f"entweder ist die Regel falsch gedacht, oder etwas wirkt stärker dagegen."
            )
        observations.append(
            Observation(
                kind=InsightKind.NO_EFFECT,
                subject=device_id,
                message=message,
                evidence={
                    "device": device_id,
                    "judged_actions": len(judged),
                    "without_effect": len(without),
                    "counterproductive": against,
                    "share": round(share, 2),
                    "threshold_share": NO_EFFECT_SHARE,
                    "window_days": NO_EFFECT_WINDOW.days,
                    "rules": rules,
                    "method": (
                        "Wirkungsmessung am Audit Log (§51); gezählt werden 'none' und "
                        "'counterproductive'"
                    ),
                },
            )
        )
    return observations


# ── Detektor: Energieverbrauch driftet (§29, §39) ───────────────────────────────

DRIFT_RECENT_DAYS = 3
"""„Seit drei Tagen erhöht" — der Zeitraum aus §29, wörtlich genommen."""

DRIFT_BASELINE_DAYS = 14
"""Womit die letzten drei Tage verglichen werden.

Zwei Wochen davor: genug für einen Vergleich, und die Phase hat sich in dieser Zeit meist
nicht geändert. Wo sie es doch hat, sagt der Insight es (siehe `_phase_warning`).
"""

DRIFT_FACTOR = 1.3
"""Ab welchem Faktor der Verbrauch als erhöht gilt.

Dreissig Prozent. Darunter ist es Wetter: eine warme Woche lässt die Abluft länger laufen,
ohne dass etwas kaputt ist. Die Zahl ist eine Festlegung und steht darum hier mit
Begründung.
"""

MIN_DRIFT_KWH = 0.05
"""Untergrenze, unter der ein Faktor nichts bedeutet.

Von 0,01 auf 0,02 kWh ist eine Verdoppelung und keine Nachricht.
"""


async def detect_energy_drift(
    session: AsyncSession, *, grow_id: str, now: datetime
) -> list[Observation]:
    """„Energieverbrauch der Abluft seit drei Tagen erhöht" (§29).

    Verglichen wird der **Tagesdurchschnitt** der letzten drei Tage mit dem der zwei Wochen
    davor — nicht die Summen: drei Tage gegen vierzehn zu stellen wäre ein Vergleich von
    Zeiträumen, nicht von Verbrauch.

    Gerechnet wird aus `device_output`, derselben Quelle wie die Energieauswertung (§39,
    WP-029a). Der geschätzte Anteil zählt mit — mit Hinweis: bei einem Gerät ohne
    Leistungsmessung folgt der Verbrauch der Laufzeit, und dann sagt der Insight genau das,
    was er messen kann („es lief länger").
    """
    from sqlalchemy import text

    rows = (
        await session.execute(
            text(
                """
                SELECT d.id                              AS device_id,
                       d.name                             AS name,
                       d.type                             AS type,
                       SUM(o.energy_wh) FILTER (
                           WHERE o.time >= :recent_since
                       ) / :recent_days                    AS recent_wh_per_day,
                       SUM(o.energy_wh) FILTER (
                           WHERE o.time >= :baseline_since AND o.time < :recent_since
                       ) / :baseline_days                  AS usual_wh_per_day,
                       BOOL_OR(o.energy_estimated) FILTER (
                           WHERE o.time >= :recent_since
                       )                                   AS estimated
                  FROM device d
                  JOIN device_output o ON o.device_id = d.id
                 WHERE d.grow_id = :grow_id
                   AND o.time >= :baseline_since
                 GROUP BY d.id, d.name, d.type
                """
            ),
            {
                "grow_id": grow_id,
                "recent_since": now - timedelta(days=DRIFT_RECENT_DAYS),
                "baseline_since": now - timedelta(days=DRIFT_RECENT_DAYS + DRIFT_BASELINE_DAYS),
                "recent_days": DRIFT_RECENT_DAYS,
                "baseline_days": DRIFT_BASELINE_DAYS,
            },
        )
    ).all()

    warning = await _phase_warning(session, grow_id=grow_id, now=now)
    observations: list[Observation] = []
    for row in rows:
        if row.recent_wh_per_day is None or row.usual_wh_per_day is None:
            continue
        recent = float(row.recent_wh_per_day) / 1000.0
        usual = float(row.usual_wh_per_day) / 1000.0
        if usual < MIN_DRIFT_KWH or recent < usual * DRIFT_FACTOR:
            continue

        message = (
            f"{row.name} verbraucht seit {DRIFT_RECENT_DAYS} Tagen mehr: "
            f"{recent:.2f} kWh am Tag gegen {usual:.2f} kWh in den {DRIFT_BASELINE_DAYS} "
            f"Tagen davor."
        )
        if row.estimated:
            message += (
                " Der Wert ist aus der Nennleistung geschätzt — gemessen ist damit die "
                "Laufzeit, nicht der Verbrauch."
            )
        if warning:
            message += f" {warning}"

        observations.append(
            Observation(
                kind=InsightKind.ENERGY_DRIFT,
                subject=row.device_id,
                message=message,
                evidence={
                    "device": row.device_id,
                    "type": row.type,
                    "recent_kwh_per_day": round(recent, 3),
                    "usual_kwh_per_day": round(usual, 3),
                    "factor": round(recent / usual, 2),
                    "threshold_factor": DRIFT_FACTOR,
                    "recent_days": DRIFT_RECENT_DAYS,
                    "baseline_days": DRIFT_BASELINE_DAYS,
                    "estimated": bool(row.estimated),
                    "phase_changed": bool(warning),
                    "method": "Tagesdurchschnitt gegen die zwei Wochen davor (§39)",
                },
            )
        )
    return observations


async def _phase_warning(session: AsyncSession, *, grow_id: str, now: datetime) -> str:
    """Warnt, wenn im Vergleichszeitraum ein Phasenwechsel liegt.

    **Der Punkt, den der Workplan-Eintrag vorab benannt hat.** Ein Insight, der nach einem
    Phasenwechsel anschlägt, weil die Zielbereiche sich geändert haben, wäre Rauschen —
    und zwar Rauschen, das wie ein Befund aussieht. Herausgerechnet wird es nicht (dann wäre
    nach jedem Wechsel zwei Wochen Stille), sondern **gesagt**: dieselbe Haltung wie bei den
    Zonen im Sensorvergleich.
    """
    from grow.models import GrowPhase

    changed = await session.scalar(
        select(GrowPhase.name)
        .where(
            GrowPhase.grow_id == grow_id,
            GrowPhase.started_at.is_not(None),
            GrowPhase.started_at >= now - timedelta(days=DRIFT_RECENT_DAYS + DRIFT_BASELINE_DAYS),
        )
        .order_by(GrowPhase.started_at.desc())
        .limit(1)
    )
    if changed is None:
        return ""
    return (
        f"Im Vergleichszeitraum begann die Phase „{changed}“ — ein Teil des "
        f"Unterschieds "
        f"kann daran liegen."
    )
