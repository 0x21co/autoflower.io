"""Events der Sensor-Domäne."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import ClassVar

from core.events import Event


@dataclass(frozen=True, kw_only=True)
class MeasurementRecorded(Event):
    """Ein Messwert wurde gespeichert.

    Rule Engine, WebSocket-Layer und Alerting hören hierauf, ohne den Ingest zu
    kennen (docs/ARCHITECTURE.md).
    """

    name: ClassVar[str] = "measurement.recorded"

    sensor_id: str
    sensor_type_id: str
    zone_id: str | None = None
    value: float = 0.0
    unit: str = ""
    quality: float = 1.0
    measured_at: datetime | None = None


@dataclass(frozen=True, kw_only=True)
class MeasurementsIngested(Event):
    """Ein Stapel wurde verarbeitet — für Metriken und Ingest-Überwachung."""

    name: ClassVar[str] = "measurement.batch"

    accepted: int = 0
    rejected: int = 0
    flagged: int = 0


@dataclass(frozen=True, kw_only=True)
class ImplausibleValue(Event):
    """Ein Wert lag ausserhalb des physikalisch möglichen Bereichs des Sensor-Typs.

    Das ist ein Hinweis auf einen defekten Sensor, nicht auf ein Klimaproblem —
    Alerting soll das unterschiedlich behandeln (Spec §29).
    """

    name: ClassVar[str] = "measurement.implausible"

    sensor_id: str
    sensor_type_id: str
    value: float = 0.0
    allowed_min: float | None = None
    allowed_max: float | None = None


@dataclass(frozen=True, kw_only=True)
class SensorWentStale(Event):
    """Ein Sensor hat länger als erlaubt nichts geliefert (Spec §35)."""

    name: ClassVar[str] = "sensor.stale"

    sensor_id: str
    sensor_type_id: str
    last_seen_at: datetime | None = None
    stale_after_s: int = 0
    details: dict[str, str] = field(default_factory=dict)
