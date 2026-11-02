"""Lesezugriff auf Messwerte (Spec §14, §24).

Der Kern ist die Wahl der Datenquelle. Ein Chart über 30 Tage darf nicht 260 000
Rohwerte pro Sensor laden. Deshalb:

* Für jeden Zeitraum ist ein Ziel-Bucket definiert, sodass ein Chart immer im Bereich
  einiger Hundert Punkte landet.
* Die Quelle ist das gröbste Continuous Aggregate, das noch feiner ist als der
  Bucket. Nur wenn der Bucket kleiner als eine Minute ist, wird die Rohtabelle
  gelesen.
* Beim Verdichten kommen `min` und `max` mit. Ein Mittelwert allein würde eine
  Feuchtigkeitsspitze verschwinden lassen — genau die, um die es in Spec §30 geht.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Row, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import Clock
from sensors.models import Sensor, SensorType
from sensors.schemas import CurrentValue, Series, SeriesPoint, TimeRange

MAX_POINTS = 720
"""Zielgröße einer Zeitreihe für die Anzeige."""


@dataclass(frozen=True, slots=True)
class Source:
    """Eine Datenquelle für Zeitreihen."""

    name: str
    bucket_seconds: int
    is_raw: bool = False


RAW = Source(name="raw", bucket_seconds=0, is_raw=True)

AGGREGATES: tuple[Source, ...] = (
    Source(name="measurement_1m", bucket_seconds=60),
    Source(name="measurement_5m", bucket_seconds=300),
    Source(name="measurement_1h", bucket_seconds=3600),
)

# Ziel-Bucket je Zeitraum. Ergibt jeweils 360 bis 720 Punkte.
BUCKET_FOR_RANGE: dict[TimeRange, int] = {
    TimeRange.HOUR: 10,
    TimeRange.SIX_HOURS: 60,
    TimeRange.DAY: 300,
    TimeRange.WEEK: 1800,
    TimeRange.MONTH: 7200,
}


DERIVED_AGGREGATES: tuple[Source, ...] = (
    Source(name="derived_metric_1m", bucket_seconds=60),
    Source(name="derived_metric_5m", bucket_seconds=300),
    Source(name="derived_metric_1h", bucket_seconds=3600),
)
"""Verdichtungsstufen der abgeleiteten Kennzahlen (WP-114, Migration 0031).

**Dieselben drei Stufen wie bei den Messwerten, mit Absicht.** VPD und Temperatur liegen
im selben Diagramm uebereinander; zwei verschiedene Verdichtungsraster wuerden die
Kurven gegeneinander verschieben, und der Betrachter wuerde einen Versatz sehen, den es
in den Daten nicht gibt.
"""


def pick_derived_source(bucket_seconds: int) -> Source:
    """Waehlt das groebste Kennzahlen-Aggregat, das den Bucket noch exakt fuellen kann."""
    usable = [
        source
        for source in DERIVED_AGGREGATES
        if source.bucket_seconds <= bucket_seconds and bucket_seconds % source.bucket_seconds == 0
    ]
    return max(usable, key=lambda source: source.bucket_seconds) if usable else RAW


def pick_bucket_seconds(span: timedelta, requested: TimeRange | None = None) -> int:
    """Bestimmt die Bucket-Größe.

    Für die festen Zeiträume aus Spec §24 steht sie in `BUCKET_FOR_RANGE`. Für
    `entire` oder freie Zeitfenster wird sie aus der Dauer gerechnet und auf die
    nächste sinnvolle Stufe gerundet — sonst bekäme ein 104-Tage-Grow krumme
    Bucket-Grenzen, die sich zwischen zwei Abfragen verschieben.
    """
    if requested is not None and requested in BUCKET_FOR_RANGE:
        return BUCKET_FOR_RANGE[requested]

    raw = max(1, int(span.total_seconds() // MAX_POINTS))
    steps = (10, 30, 60, 300, 900, 1800, 3600, 7200, 21600, 43200, 86400)
    for step in steps:
        if raw <= step:
            return step
    return steps[-1]


def pick_source(bucket_seconds: int) -> Source:
    """Wählt das gröbste Aggregat, das den Bucket noch exakt füllen kann.

    Ein Aggregat ist nur brauchbar, wenn seine Bucket-Größe den Ziel-Bucket ohne Rest
    teilt — sonst würden Punkte über Aggregat-Grenzen hinweg gemischt und Mittelwerte
    wären falsch gewichtet.
    """
    usable = [
        source
        for source in AGGREGATES
        if source.bucket_seconds <= bucket_seconds and bucket_seconds % source.bucket_seconds == 0
    ]
    return max(usable, key=lambda source: source.bucket_seconds) if usable else RAW


class MeasurementRepository:
    """Abfragen auf Messwerten."""

    def __init__(self, session: AsyncSession, clock: Clock) -> None:
        self._session = session
        self._clock = clock

    def resolve_window(
        self,
        time_range: TimeRange,
        grow_started_at: datetime | None = None,
        end: datetime | None = None,
    ) -> tuple[datetime, datetime]:
        """Rechnet einen Zeitraum aus Spec §24 in ein konkretes Fenster um."""
        finish = end or self._clock.now()
        duration = time_range.duration
        if duration is not None:
            return finish - duration, finish
        if grow_started_at is None:
            # `entire` ohne Grow-Start: ein Jahr ist mehr, als ein Grow je dauert.
            return finish - timedelta(days=365), finish
        start = grow_started_at
        if start.tzinfo is None:
            start = start.replace(tzinfo=UTC)
        return start, finish

    async def series(
        self,
        *,
        sensor_id: str,
        start: datetime,
        end: datetime,
        time_range: TimeRange | None = None,
        bucket_seconds: int | None = None,
        min_quality: float = 0.0,
    ) -> Series:
        """Verdichtete Zeitreihe eines Sensors.

        `bucket_seconds` übersteuert die automatische Wahl. Für Charts nicht nutzen —
        gedacht für Analytics und Forecast, die eine bestimmte Auflösung brauchen.
        """
        # Typ, Zone und Einheit ausdrücklich per Join laden, nicht über die
        # Relationship: ein Lazy-Load an einem Objekt aus der Identity Map schlägt
        # im Async-Kontext fehl (MissingGreenlet).
        meta = (
            await self._session.execute(
                select(Sensor.sensor_type_id, Sensor.zone_id, SensorType.unit)
                .join(SensorType, SensorType.id == Sensor.sensor_type_id)
                .where(Sensor.id == sensor_id)
            )
        ).one_or_none()
        if meta is None:
            raise KeyError(sensor_id)
        sensor_type_id, zone_id, unit = meta

        bucket = bucket_seconds or pick_bucket_seconds(end - start, time_range)
        source = pick_source(bucket)
        rows = await self._fetch(
            source=source,
            bucket_seconds=bucket,
            start=start,
            end=end,
            sensor_ids=(sensor_id,),
            min_quality=min_quality,
        )
        return Series(
            sensor_id=sensor_id,
            sensor_type_id=sensor_type_id,
            zone_id=zone_id,
            unit=unit,
            bucket_seconds=bucket,
            source=source.name,
            points=[
                SeriesPoint(
                    time=row.bucket,
                    value=row.avg_value,
                    min_value=row.min_value,
                    max_value=row.max_value,
                    samples=row.samples,
                )
                for row in rows
            ],
        )

    async def series_by_type(
        self,
        *,
        grow_id: str,
        sensor_type_id: str,
        start: datetime,
        end: datetime,
        zone_id: str | None = None,
        time_range: TimeRange | None = None,
        bucket_seconds: int | None = None,
        min_quality: float = 0.0,
    ) -> Series:
        """Zeitreihe einer Messgröße über alle passenden Sensoren eines Grows.

        Nützlich für Zonenvergleiche (Spec §22): "Canopy 25,2 °C, Exhaust 25,8 °C".
        """
        query = select(Sensor.id).where(
            Sensor.grow_id == grow_id, Sensor.sensor_type_id == sensor_type_id
        )
        if zone_id is not None:
            query = query.where(Sensor.zone_id == zone_id)
        sensor_ids = tuple((await self._session.scalars(query)).all())

        unit = await self._session.scalar(
            select(SensorType.unit).where(SensorType.id == sensor_type_id)
        )
        bucket = bucket_seconds or pick_bucket_seconds(end - start, time_range)
        source = pick_source(bucket)
        rows = (
            await self._fetch(
                source=source,
                bucket_seconds=bucket,
                start=start,
                end=end,
                sensor_ids=sensor_ids,
                min_quality=min_quality,
            )
            if sensor_ids
            else []
        )
        return Series(
            sensor_id=None,
            sensor_type_id=sensor_type_id,
            zone_id=zone_id,
            unit=unit or "",
            bucket_seconds=bucket,
            source=source.name,
            points=[
                SeriesPoint(
                    time=row.bucket,
                    value=row.avg_value,
                    min_value=row.min_value,
                    max_value=row.max_value,
                    samples=row.samples,
                )
                for row in rows
            ],
        )

    async def _fetch(
        self,
        *,
        source: Source,
        bucket_seconds: int,
        start: datetime,
        end: datetime,
        sensor_ids: Sequence[str],
        min_quality: float,
    ) -> Sequence[Row[tuple[datetime, float, float, float, int]]]:
        """Liest verdichtete Punkte aus Rohtabelle oder Aggregat.

        Roh-SQL, weil `time_bucket()` eine Timescale-Funktion ist und die Quelle je
        nach Zeitraum wechselt. Alle Werte sind gebunden — nur die Tabellennamen
        stammen aus der festen Liste in `AGGREGATES`.
        """
        if source.is_raw:
            statement = text(
                """
                SELECT time_bucket(make_interval(secs => :bucket), time) AS bucket,
                       avg(value)   AS avg_value,
                       min(value)   AS min_value,
                       max(value)   AS max_value,
                       count(*)     AS samples
                  FROM measurement
                 WHERE sensor_id = ANY(:sensor_ids)
                   AND time >= :start AND time < :end
                   AND quality >= :min_quality
                 GROUP BY bucket
                 ORDER BY bucket
                """
            )
        else:
            statement = text(
                f"""
                SELECT time_bucket(make_interval(secs => :bucket), bucket) AS bucket,
                       sum(avg_value * samples) / sum(samples) AS avg_value,
                       min(min_value) AS min_value,
                       max(max_value) AS max_value,
                       sum(samples)::bigint AS samples
                  FROM {source.name}
                 WHERE sensor_id = ANY(:sensor_ids)
                   AND bucket >= :start AND bucket < :end
                 GROUP BY 1
                 ORDER BY 1
                """
            )

        result = await self._session.execute(
            statement,
            {
                "bucket": bucket_seconds,
                "sensor_ids": list(sensor_ids),
                "start": start,
                "end": end,
                "min_quality": min_quality,
            },
        )
        return result.all()

    async def current_values(self, grow_id: str) -> list[CurrentValue]:
        """Letzte Werte aller Sensoren eines Grows, für das Dashboard (Spec §23)."""
        now = self._clock.now()
        rows = (
            await self._session.execute(
                select(Sensor, SensorType.unit)
                .join(SensorType, SensorType.id == Sensor.sensor_type_id)
                .where(Sensor.grow_id == grow_id, Sensor.enabled.is_(True))
                .order_by(Sensor.name)
            )
        ).all()

        values: list[CurrentValue] = []
        for sensor, unit in rows:
            age = (
                (now - sensor.last_seen_at).total_seconds()
                if sensor.last_seen_at is not None
                else None
            )
            values.append(
                CurrentValue(
                    sensor_id=sensor.id,
                    sensor_type_id=sensor.sensor_type_id,
                    name=sensor.name,
                    zone_id=sensor.zone_id,
                    unit=unit,
                    value=sensor.last_value,
                    measured_at=sensor.last_seen_at,
                    age_seconds=age,
                    # Kein Wert gilt als veraltet: "noch nie gemessen" ist kein
                    # brauchbarer Zustand für eine Regelentscheidung (Spec §35).
                    stale=age is None or age > sensor.stale_after_s,
                )
            )
        return values

    async def stale_sensors(self, grow_id: str | None = None) -> list[Sensor]:
        """Sensoren, die länger als erlaubt nichts geliefert haben (Spec §35)."""
        query = select(Sensor).where(Sensor.enabled.is_(True))
        if grow_id is not None:
            query = query.where(Sensor.grow_id == grow_id)
        now = self._clock.now()
        return [
            sensor
            for sensor in (await self._session.scalars(query)).all()
            if sensor.last_seen_at is None
            or (now - sensor.last_seen_at).total_seconds() > sensor.stale_after_s
        ]
