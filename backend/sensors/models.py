"""ORM-Modelle für Sensoren und Messwerte (Spec §7, §14, §15)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base
from core.models import HasMetadata, JsonDict, SlugPrimaryKey, Timestamped, UUIDPrimaryKey

if TYPE_CHECKING:
    from devices.models import Node
    from grow.models import Grow, Zone


class SensorType(Base, SlugPrimaryKey, Timestamped, HasMetadata):
    """Ein Sensor-Typ — **als Daten, nicht als Enum im Code**.

    Spec §7 verlangt ausdrücklich, dass das Datenmodell nicht auf die dort
    genannten Sensoren beschränkt ist und neue Typen per Plugin dazukommen können.
    Deshalb ist jeder Typ eine Zeile: `temperature`, `humidity`, `co2`, aber ebenso
    ein später ergänzter Typ, den der Kern nicht kennt.
    """

    __tablename__ = "sensor_type"
    __table_args__ = (
        CheckConstraint("default_interval_s > 0", name="interval_positive"),
        CheckConstraint(
            "min_value IS NULL OR max_value IS NULL OR min_value < max_value",
            name="range_ordered",
        ),
    )

    name: Mapped[str] = mapped_column(String(80), nullable=False)
    unit: Mapped[str] = mapped_column(String(24), nullable=False)
    """Einheit als Text, z. B. `celsius`, `percent`, `ppm` (Spec §14)."""

    category: Mapped[str] = mapped_column(String(40), default="environment", nullable=False)
    description: Mapped[str | None] = mapped_column(Text, default=None)

    default_interval_s: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    """Messintervall-Vorgabe (Spec §14). Pro Sensor überschreibbar."""

    min_value: Mapped[float | None] = mapped_column(Float, default=None)
    max_value: Mapped[float | None] = mapped_column(Float, default=None)
    """Plausibilitätsgrenzen. Werte ausserhalb gelten als Messfehler, nicht als Alarm."""

    precision: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    is_builtin: Mapped[bool] = mapped_column(default=True, nullable=False)
    plugin: Mapped[str | None] = mapped_column(String(80), default=None)
    """Name des liefernden Plugins, leer bei mitgelieferten Typen (Spec §60, WP-033c).

    **Diese beiden Felder beantworten die Frage nach der Herkunft** — sie stehen seit dem
    ersten Datenmodell hier. WP-033c hat zwischenzeitlich eine dritte Spalte `source` angelegt,
    die dasselbe sagte; sie ist mit Migration 0018 wieder weg. Zwei Quellen für dieselbe
    Wahrheit sind eine zu viel.
    """


class Sensor(Base, UUIDPrimaryKey, Timestamped, HasMetadata):
    """Eine konkrete Messquelle an einer Position.

    Sensoren hängen üblicherweise an einem Node (Spec §6), nicht direkt am Hub.
    `offset` und `scale` erlauben Kalibrierung — Spec §54 nennt genau diesen Fall
    ("Sensor #3 liest etwa 1,2 °C höher").
    """

    __tablename__ = "sensor"
    __table_args__ = (
        UniqueConstraint("node_id", "external_key", name="uq_sensor_node_key"),
        CheckConstraint("interval_s IS NULL OR interval_s > 0", name="interval_positive"),
        Index("ix_sensor_grow_type", "grow_id", "sensor_type_id"),
    )

    grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), default=None, index=True
    )
    zone_id: Mapped[str | None] = mapped_column(
        ForeignKey("zone.id", ondelete="SET NULL"), default=None, index=True
    )
    node_id: Mapped[str | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), default=None, index=True
    )
    sensor_type_id: Mapped[str] = mapped_column(
        ForeignKey("sensor_type.id", ondelete="RESTRICT"), nullable=False
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    external_key: Mapped[str | None] = mapped_column(String(80), default=None)
    """Kennung auf dem Node, z. B. der Kanal oder das MQTT-Teiltopic."""

    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    interval_s: Mapped[int | None] = mapped_column(Integer, default=None)
    """Überschreibt `SensorType.default_interval_s`, wenn gesetzt."""

    stale_after_s: Mapped[int] = mapped_column(Integer, default=120, nullable=False)
    """Ab wann ein Wert als veraltet gilt (Spec §35, "sensor stale timeout")."""

    offset: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    scale: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)

    last_value: Mapped[float | None] = mapped_column(Float, default=None)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    """Letzter Wert im Schnellzugriff — Dashboard und Stale-Erkennung ohne Zeitreihe."""

    sensor_type: Mapped[SensorType] = relationship(lazy="joined")
    grow: Mapped[Grow | None] = relationship(back_populates="sensors")
    zone: Mapped[Zone | None] = relationship(lazy="joined")
    node: Mapped[Node | None] = relationship(back_populates="sensors")

    def calibrate(self, raw: float) -> float:
        """Rechnet einen Rohwert in den kalibrierten Wert um.

        `scale` und `offset` sind Spaltendefaults — an einer noch nicht
        geschriebenen Instanz sind sie `None`. Deshalb hier der neutrale Fallback:
        eine unkalibrierte Instanz soll den Rohwert liefern, nicht abstürzen.
        """
        scale = 1.0 if self.scale is None else self.scale
        offset = 0.0 if self.offset is None else self.offset
        return raw * scale + offset


class Measurement(Base):
    """Ein Messwert (Spec §14).

    Wird in der Migration zur TimescaleDB-Hypertable gemacht (ADR-0002). Der
    Primärschlüssel ist `(time, sensor_id)`: Timescale verlangt die Zeitspalte im
    Schlüssel, und derselbe Sensor liefert pro Zeitpunkt genau einen Wert.

    `sensor_type_id` und `unit` sind absichtlich denormalisiert: Charts und Exporte
    lesen Millionen Zeilen und sollen dafür keinen Join brauchen.
    """

    __tablename__ = "measurement"
    __table_args__ = (
        PrimaryKeyConstraint("time", "sensor_id", name="pk_measurement"),
        CheckConstraint("quality >= 0 AND quality <= 1", name="quality_in_range"),
        Index("ix_measurement_grow_type_time", "grow_id", "sensor_type_id", "time"),
        Index("ix_measurement_zone_time", "zone_id", "time"),
        # **Ohne `sensor_type_id`.** Der Index darüber deckt jede Abfrage, die Grow *und*
        # Messgröße bindet — aber nicht die, die nur nach dem jüngsten Messwert des Grows
        # fragt: bei offener zweiter Spalte lässt sich aus ihm kein `max(time)` ziehen,
        # PostgreSQL liest dann alle Zeilen des Grows. Genau das tat der Schaltpfad bei
        # **jeder** Aktion (`automation.gateway._build_context`, Review P1-5).
        Index("ix_measurement_grow_time", "grow_id", "time"),
    )

    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sensor_id: Mapped[str] = mapped_column(
        ForeignKey("sensor.id", ondelete="CASCADE"), nullable=False
    )
    grow_id: Mapped[str | None] = mapped_column(String(36), default=None)
    zone_id: Mapped[str | None] = mapped_column(String(36), default=None)
    sensor_type_id: Mapped[str] = mapped_column(String(64), nullable=False)

    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(24), nullable=False)
    quality: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    """Vertrauen in den Wert, 0..1 (Spec §14). Interpolierte oder verrauschte Werte
    bekommen weniger, damit Analytics sie gewichten kann."""


class DerivedMetric(Base):
    """Eine berechnete Kennzahl wie VPD oder ein Trend (Spec §21).

    Getrennt von `measurement`, weil abgeleitete Werte nachträglich neu berechnet
    werden können — ein Rohmesswert nie.
    """

    __tablename__ = "derived_metric"
    __table_args__ = (
        PrimaryKeyConstraint("time", "grow_id", "metric", "zone_id", name="pk_derived_metric"),
        Index("ix_derived_metric_grow_metric_time", "grow_id", "metric", "time"),
    )

    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    grow_id: Mapped[str] = mapped_column(String(36), nullable=False)
    zone_id: Mapped[str] = mapped_column(String(36), default="", nullable=False)
    """Leerer Text statt NULL: Teil des Primärschlüssels, und NULL wäre dort nicht
    eindeutig vergleichbar."""

    metric: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(24), default="", nullable=False)
    inputs: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Woraus der Wert berechnet wurde — macht die Zahl nachvollziehbar (Spec §2)."""
