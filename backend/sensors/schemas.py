"""Schemas für Telemetrie (Spec §14, §24).

Die Feldnamen der Eingabe folgen exakt dem Beispiel in Spec §14 — ein ESP32-Node
soll das Format ohne Übersetzung senden können.
"""

from __future__ import annotations

import enum
from datetime import datetime, timedelta
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Quality = Annotated[float, Field(ge=0.0, le=1.0)]


class MeasurementIn(BaseModel):
    """Ein eingehender Messwert.

    Der Sensor wird entweder direkt über `sensor_id` benannt oder über
    `node_id` + `type` aufgelöst — ein Node kennt seine internen Kanäle, aber
    nicht die UUIDs der Plattform.
    """

    model_config = ConfigDict(extra="forbid")

    timestamp: datetime | None = None
    """Zeitpunkt der Messung. Fehlt er, setzt der Ingest die Empfangszeit."""

    sensor_id: str | None = None
    node_id: str | None = None
    type: str | None = None
    """Sensor-Typ, z. B. `temperature`. Zusammen mit `node_id` die Alternative zu
    `sensor_id`."""

    value: float
    unit: str | None = None
    """Nur zur Kontrolle. Weicht sie von der Einheit des Sensor-Typs ab, wird der
    Wert abgelehnt statt stillschweigend falsch gespeichert."""

    quality: Quality = 1.0

    @field_validator("timestamp")
    @classmethod
    def _reject_naive(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.tzinfo is None:
            raise ValueError("timestamp muss eine Zeitzone tragen")
        return value

    @model_validator(mode="after")
    def _needs_an_addressable_sensor(self) -> Self:
        if self.sensor_id is None and not (self.node_id and self.type):
            raise ValueError("entweder sensor_id oder node_id und type angeben")
        return self


class MeasurementBatch(BaseModel):
    """Mehrere Messwerte in einem Aufruf.

    Nodes senden gebündelt: bei 100 Sensoren im 10-Sekunden-Takt sind Einzelaufrufe
    reine Verschwendung.
    """

    model_config = ConfigDict(extra="forbid")

    measurements: list[MeasurementIn] = Field(min_length=1, max_length=5000)


class RejectedMeasurement(BaseModel):
    """Ein nicht gespeicherter Messwert samt Grund.

    Der Ingest verschweigt nichts: was nicht gespeichert wurde, kommt mit Begründung
    zurück und wird geloggt.
    """

    index: int
    reason: str
    detail: str | None = None


class IngestResult(BaseModel):
    accepted: int
    rejected: int
    flagged: int
    """Gespeichert, aber als unplausibel markiert (`quality = 0`)."""

    deduplicated: int = 0
    """Werte, die im Stapel von einem späteren Wert desselben Sensors zum selben
    Zeitpunkt überschrieben wurden."""

    rejections: list[RejectedMeasurement] = Field(default_factory=list)


class TimeRange(enum.StrEnum):
    """Auswählbare Zeiträume (Spec §24)."""

    HOUR = "1h"
    SIX_HOURS = "6h"
    DAY = "24h"
    WEEK = "7d"
    MONTH = "30d"
    ENTIRE_GROW = "entire"

    @property
    def duration(self) -> timedelta | None:
        """`None` für `entire` — die Länge ergibt sich aus dem Grow."""
        return {
            TimeRange.HOUR: timedelta(hours=1),
            TimeRange.SIX_HOURS: timedelta(hours=6),
            TimeRange.DAY: timedelta(days=1),
            TimeRange.WEEK: timedelta(days=7),
            TimeRange.MONTH: timedelta(days=30),
        }.get(self)


class SeriesPoint(BaseModel):
    """Ein Punkt einer verdichteten Zeitreihe.

    Neben dem Mittelwert kommen Minimum und Maximum mit: eine kurze Spitze darf beim
    Verdichten nicht verschwinden, sonst sieht ein Chart stabiler aus als der Grow war.
    """

    time: datetime
    value: float
    min_value: float
    max_value: float
    samples: int


class Series(BaseModel):
    """Eine Zeitreihe für die Anzeige."""

    sensor_id: str | None = None
    sensor_type_id: str
    zone_id: str | None = None
    unit: str
    bucket_seconds: int
    source: str
    """Woher die Punkte kommen: `raw` oder der Name des Aggregats. Macht sichtbar,
    wie stark verdichtet wurde."""

    points: list[SeriesPoint]


class CurrentValue(BaseModel):
    """Letzter bekannter Wert eines Sensors, inklusive Alter."""

    sensor_id: str
    sensor_type_id: str
    name: str
    zone_id: str | None
    unit: str
    value: float | None
    measured_at: datetime | None
    age_seconds: float | None
    stale: bool
    """Wahr, wenn der Wert älter als `Sensor.stale_after_s` ist (Spec §35)."""
