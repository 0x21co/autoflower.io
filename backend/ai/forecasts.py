"""Prognosen und Selbstbenotung (Spec/Produktkonzept PI-06, WP-243).

**Eine Prognose ist eine überprüfbare Behauptung über die Zukunft, keine Erklärung
der Gegenwart.** Das unterscheidet sie von einem Insight (`ai/insights.py`, „die
Feuchte steigt jeden Abend") und von einer Empfehlung (`ai/recommendations.py`, „stelle
die Abluft höher"): eine Prognose sagt „in einer Stunde wird Temperatur X ihr Zielband
verlassen" — und genau dieser Satz lässt sich später als richtig oder falsch feststellen.

**Erste, eng definierte Prognoseart: Zielbereich-Ausbruch.** Aus dem linearen Trend
einer Messgrösse (`sensors.metrics.fit_line`, derselbe Trend, den `/ueberwachung` schon
zeigt) wird ihr Wert in `HORIZON` extrapoliert und mit dem Zielband verglichen, das zu
diesem künftigen Zeitpunkt gelten wird — nicht mit dem heutigen, sonst wäre eine
Vorhersage über die Nacht hinweg an der Tagesgrenze systematisch falsch.

**Die Selbstbenotung ist rein rechnerisch, kein Textmodell ist beteiligt.** `resolve_due()`
vergleicht die gespeicherte Vorhersage nur mit der tatsächlichen Messung um den
Zielzeitpunkt — es gibt keine Stelle, an der eine KI ihre eigene Bewertung überschreiben
könnte, weil an dieser Stelle überhaupt keine KI mitspricht (Produktkonzept-Akzeptanz 4).

**Fehlende Folgedaten sind kein Treffer und kein Fehlschlag.** Findet sich im
Toleranzfenster um den Zielzeitpunkt keine Messung (Sensor abgeklemmt, Anlage aus), wird
die Prognose als `no_data` markiert und aus Trefferquote/Fehler herausgehalten — sonst
würde eine ausgefallene Anlage ihre eigene Prognosequalität unsichtbar verbessern oder
verschlechtern, je nachdem, wie man das Fehlen interpretiert.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from sqlalchemy import DateTime, Enum, Float, ForeignKey, Index, Integer, String, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.models import Timestamped, UUIDPrimaryKey
from grow.models import Grow
from grow.queries import UTC_ZONE, ActiveTargets, active_targets
from sensors.metrics import TREND_WINDOW, TargetRange, _phase_light_schedule, fit_line
from sensors.models import Measurement

if TYPE_CHECKING:
    from automation.lighting import LightSchedule

HORIZON = timedelta(hours=1)
"""Wie weit vorausgesagt wird. Kurz genug, dass die lineare Verlängerung des jüngsten
Trends noch plausibel ist; lang genug, um vor einem Zielbereich-Ausbruch handlungsrelevant
zu sein. Eine Eigenschaft der Methode, keine fachliche Grenze — die stehen in den
Zielbereichen der Phase, nicht hier (CLAUDE.md: Zielwerte nie hardcoden gilt für die,
nicht für den Vorhersagehorizont des Verfahrens selbst)."""

METHOD_VERSION = "linear_trend_v1"
"""Kennung des Vorhersageverfahrens. Ändert sich die Rechnung grundlegend (anderes
Modell, andere Fensterbreite), bekommt sie eine neue Version — Trefferquoten bleiben
dadurch je Version vergleichbar, statt eine bessere Methode in der Statistik einer
schlechteren zu verstecken (Produktkonzept PI-06: „Vergleich über Modellversionen")."""

RESOLUTION_TOLERANCE = timedelta(minutes=15)
"""Toleranzfenster um den Zielzeitpunkt, in dem eine Messung noch als „die Folgedaten"
zählt. Ohne dieses Fenster wäre jede Prognose, deren nächste Messung eine Minute zu
spät kommt, `no_data` — bei üblichen Messtakten von unter einer Minute ist das nicht der
Grund, aber ein Sensor mit selteneren Takten soll nicht systematisch unauswertbar sein."""

MIN_GAP_BETWEEN_FORECASTS = timedelta(hours=1)
"""Ohne diesen Abstand würde jeder Seitenaufruf von `/ueberwachung` (oder ein Poll)
eine neue, noch unaufgelöste Prognose für dieselbe Messgrösse anlegen."""


class ForecastKind(enum.StrEnum):
    TARGET_BAND_EXIT = "target_band_exit"


class ForecastResolution(enum.StrEnum):
    """Der Ausgang der Selbstbenotung."""

    PENDING = "pending"
    """Zielzeitpunkt noch nicht erreicht."""

    HIT = "hit"
    """Vorhersage (Ausbruch ja/nein) traf zu."""

    MISS = "miss"
    """Vorhersage traf nicht zu."""

    NO_DATA = "no_data"
    """Keine Messung im Toleranzfenster um den Zielzeitpunkt — weder Treffer noch
    Fehlschlag, zählt getrennt (Produktkonzept PI-06, Akzeptanz 2)."""


class Forecast(Base, UUIDPrimaryKey, Timestamped):
    """Eine einzelne Vorhersage samt ihrer späteren Bewertung."""

    __tablename__ = "forecast"
    __table_args__ = (
        Index("ix_forecast_grow_quantity_created", "grow_id", "quantity", "created_at"),
        Index("ix_forecast_due", "resolution", "target_at"),
    )

    grow_id: Mapped[str] = mapped_column(ForeignKey("grow.id", ondelete="CASCADE"), nullable=False)
    quantity: Mapped[str] = mapped_column(String(48), nullable=False)
    kind: Mapped[ForecastKind] = mapped_column(
        Enum(ForecastKind, name="forecast_kind", native_enum=False, length=32), nullable=False
    )
    method_version: Mapped[str] = mapped_column(String(32), nullable=False)

    basis_value: Mapped[float] = mapped_column(Float, nullable=False)
    basis_measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trend_per_10min: Mapped[float] = mapped_column(Float, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)

    horizon_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    target_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    predicted_value: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_low: Mapped[float] = mapped_column(Float, nullable=False)
    predicted_high: Mapped[float] = mapped_column(Float, nullable=False)
    """Unsicherheitsband: `predicted_value` ± eine Standardabweichung der jüngsten
    Messwerte um den Trend (`LinearFit.residual_std`) — eine ehrliche Grösse aus den
    Daten selbst, keine erfundene Genauigkeit."""

    predicted_band_min: Mapped[float | None] = mapped_column(Float, nullable=True)
    predicted_band_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    """Das Zielband, das zum Zielzeitpunkt gelten wird — Tag- oder Nachtband, je nachdem,
    was der Lichtplan der Phase für `target_at` vorhersagt. Mindestens eine der beiden
    Grenzen ist gesetzt (sonst gäbe es kein Ausbruchsrisiko und keine Prognose)."""

    predicted_exit: Mapped[bool] = mapped_column(nullable=False)

    resolution: Mapped[ForecastResolution] = mapped_column(
        Enum(ForecastResolution, name="forecast_resolution", native_enum=False, length=16),
        nullable=False,
        default=ForecastResolution.PENDING,
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    actual_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    actual_measured_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    actual_exit: Mapped[bool | None] = mapped_column(nullable=True)


async def _recent_points(
    session: AsyncSession, *, grow_id: str, quantity: str, now: datetime
) -> list[tuple[datetime, float]]:
    rows = (
        await session.execute(
            select(Measurement.time, Measurement.value)
            .where(
                Measurement.grow_id == grow_id,
                Measurement.sensor_type_id == quantity,
                Measurement.quality > 0.0,
                Measurement.time >= now - TREND_WINDOW,
                Measurement.time <= now,
            )
            .order_by(Measurement.time)
        )
    ).all()
    return [(row.time, row.value) for row in rows]


def _band_at(
    *,
    active: ActiveTargets,
    schedule: LightSchedule | None,
    quantity: str,
    target_at: datetime,
    zone: ZoneInfo = UTC_ZONE,
) -> TargetRange | None:
    """Welches Zielband zum künftigen Zeitpunkt `target_at` gelten wird.

    Kennt die Anlage einen Lichtplan, wird er **für `target_at`** ausgewertet, nicht für
    jetzt — sonst wäre eine Prognose über einen Tag/Nacht-Wechsel hinweg am falschen
    Band gemessen. Ohne Lichtplan (Lichtstand kommt aus einem Sensor oder ist konstant
    dunkel) bleibt nur die Annahme, dass der jetzige Lichtstand anhält — eine
    dokumentierte Näherung, keine Messung der Zukunft.
    """
    lights_on_at_target = (
        schedule.output_at(target_at.astimezone(zone)) > 0.0
        if schedule is not None
        else active.light.lights_on
    )
    ranges = active.day_ranges if lights_on_at_target else active.night_ranges
    return ranges.get(quantity)


async def generate(
    session: AsyncSession, *, grow_id: str, now: datetime, zone: ZoneInfo = UTC_ZONE
) -> list[Forecast]:
    """Neue Prognosen für alle Messgrössen mit aktivem Zielband, sofern der Trend

    genug Messwerte hat und keine noch unaufgelöste Prognose derselben Grösse aus den
    letzten `MIN_GAP_BETWEEN_FORECASTS` besteht. Löst vorher fällige Prognosen auf
    (`resolve_due`) — ein einziger Aufruf hält beide Aufgaben aktuell, statt einen
    zweiten, separat zu erinnernden Einstiegspunkt zu brauchen.
    """
    await resolve_due(session, grow_id=grow_id, now=now)

    grow = await session.get(Grow, grow_id)
    if grow is None:
        return []

    active = await active_targets(session, grow_id, now, zone)
    if active.phase is None:
        return []

    candidates = sorted(set(active.day_ranges) | set(active.night_ranges))
    if not candidates:
        return []

    target_at = now + HORIZON
    schedule = _phase_light_schedule(active.phase)

    recent_cutoff = now - MIN_GAP_BETWEEN_FORECASTS
    skip = set(
        await session.scalars(
            select(Forecast.quantity).where(
                Forecast.grow_id == grow_id,
                Forecast.quantity.in_(candidates),
                Forecast.created_at >= recent_cutoff,
            )
        )
    )

    created: list[Forecast] = []
    for quantity in candidates:
        if quantity in skip:
            continue
        band = _band_at(
            active=active, schedule=schedule, quantity=quantity, target_at=target_at, zone=zone
        )
        if band is None or not band.defined:
            continue

        points = await _recent_points(session, grow_id=grow_id, quantity=quantity, now=now)
        fit = fit_line(points)
        if fit is None:
            continue

        predicted_value = fit.value_at(target_at)
        forecast = Forecast(
            grow_id=grow_id,
            quantity=quantity,
            kind=ForecastKind.TARGET_BAND_EXIT,
            method_version=METHOD_VERSION,
            basis_value=points[-1][1],
            basis_measured_at=points[-1][0],
            trend_per_10min=fit.slope_per_10min,
            sample_count=fit.sample_count,
            horizon_minutes=int(HORIZON.total_seconds() // 60),
            target_at=target_at,
            predicted_value=predicted_value,
            predicted_low=predicted_value - fit.residual_std,
            predicted_high=predicted_value + fit.residual_std,
            predicted_band_min=band.minimum,
            predicted_band_max=band.maximum,
            predicted_exit=not band.contains(predicted_value),
        )
        session.add(forecast)
        created.append(forecast)

    if created:
        await session.flush()
    return created


async def resolve_due(session: AsyncSession, *, grow_id: str, now: datetime) -> list[Forecast]:
    """Prognosen dieses Grows, deren Zielzeitpunkt erreicht ist, mit der Wirklichkeit

    abgleichen. Rein rechnerisch — siehe Moduldocstring.
    """
    due = (
        await session.scalars(
            select(Forecast).where(
                Forecast.grow_id == grow_id,
                Forecast.resolution == ForecastResolution.PENDING,
                Forecast.target_at <= now,
            )
        )
    ).all()

    resolved: list[Forecast] = []
    for forecast in due:
        window_start = forecast.target_at - RESOLUTION_TOLERANCE
        window_end = forecast.target_at + RESOLUTION_TOLERANCE
        nearest = (
            await session.execute(
                select(Measurement.value, Measurement.time)
                .where(
                    Measurement.grow_id == forecast.grow_id,
                    Measurement.sensor_type_id == forecast.quantity,
                    Measurement.quality > 0.0,
                    Measurement.time >= window_start,
                    Measurement.time <= window_end,
                )
                .order_by(func.abs(func.extract("epoch", Measurement.time - forecast.target_at)))
                .limit(1)
            )
        ).first()

        if nearest is None:
            forecast.resolution = ForecastResolution.NO_DATA
            forecast.resolution_reason = "keine Messung im Toleranzfenster um die Zielzeit"
            forecast.resolved_at = now
            resolved.append(forecast)
            continue

        value, measured_at = nearest
        band = TargetRange(minimum=forecast.predicted_band_min, maximum=forecast.predicted_band_max)
        actual_exit = not band.contains(value)
        forecast.actual_value = value
        forecast.actual_measured_at = measured_at
        forecast.actual_exit = actual_exit
        forecast.resolution = (
            ForecastResolution.HIT
            if actual_exit == forecast.predicted_exit
            else ForecastResolution.MISS
        )
        forecast.resolved_at = now
        resolved.append(forecast)

    if resolved:
        await session.flush()
    return resolved


@dataclass(frozen=True)
class ForecastQuality:
    """Trefferquote und Stichprobengrösse — **immer zusammen**, nie eine Zahl ohne die

    andere (Produktkonzept PI-06, Akzeptanz 3): eine Trefferquote von 100 % bei einer
    einzigen Prognose sagt etwas anderes aus als bei hundert."""

    method_version: str
    quantity: str
    sample_count: int
    """Auswertbare Prognosen (`hits + misses`) — die Grundlage der Trefferquote."""

    hits: int
    misses: int
    no_data: int
    """Getrennt gezählt, nie Teil von `sample_count` (Akzeptanz 2)."""

    hit_rate: float | None
    mean_absolute_error: float | None


async def quality(
    session: AsyncSession, *, grow_id: str, quantity_filter: str | None = None
) -> list[ForecastQuality]:
    """Prognosequalität je Messgrösse und Methodenversion — getrennt, damit eine bessere

    Methode sich nicht in der Statistik einer schlechteren versteckt."""
    query = select(Forecast).where(
        Forecast.grow_id == grow_id, Forecast.resolution != ForecastResolution.PENDING
    )
    if quantity_filter is not None:
        query = query.where(Forecast.quantity == quantity_filter)

    rows = (await session.scalars(query)).all()
    groups: dict[tuple[str, str], list[Forecast]] = {}
    for row in rows:
        groups.setdefault((row.quantity, row.method_version), []).append(row)

    result: list[ForecastQuality] = []
    for (quantity_name, version), items in sorted(groups.items()):
        hits = sum(1 for f in items if f.resolution == ForecastResolution.HIT)
        misses = sum(1 for f in items if f.resolution == ForecastResolution.MISS)
        no_data = sum(1 for f in items if f.resolution == ForecastResolution.NO_DATA)
        evaluable = hits + misses
        errors = [
            abs(f.actual_value - f.predicted_value)
            for f in items
            if f.resolution in (ForecastResolution.HIT, ForecastResolution.MISS)
            and f.actual_value is not None
        ]
        result.append(
            ForecastQuality(
                method_version=version,
                quantity=quantity_name,
                sample_count=evaluable,
                hits=hits,
                misses=misses,
                no_data=no_data,
                hit_rate=(hits / evaluable) if evaluable else None,
                mean_absolute_error=(sum(errors) / len(errors)) if errors else None,
            )
        )
    return result
