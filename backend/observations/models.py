"""`PlantObservation` — Zuordnung unabhängiger Quellen zu einem Zeitpunkt (WP-245).

docs/KI_VISION_HARDWAREPLAN.md §8/§9: RGB-Bild und Klimawert kommen von unabhängigen
Nodes mit eigener Uhr. Die Observation fasst sie zusammen, sobald ihre Zeitstempel in
dasselbe Fenster fallen — ohne `measurement`/`derived_metric` anzufassen (WP-239 bleibt
der Vertrag für Rohmessung und Kennzahl, dies hier ist die Klammer über mehrere
*Quellen*, nicht über mehrere *Sensoren*).
"""

from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from core.database import Base
from core.models import JsonDict, Timestamped, UUIDPrimaryKey


class SourceType(enum.StrEnum):
    """Die Quellenarten aus KI_VISION_HARDWAREPLAN.md §3."""

    CANOPY_RGB = "canopy_rgb"
    CLIMATE = "climate"


class PlantObservation(Base, UUIDPrimaryKey, Timestamped):
    """Eine Beobachtung: bis zu zwei Quellen desselben Zeitfensters.

    `sources` hält nur, was tatsächlich eingetroffen ist — Schlüssel `SourceType`,
    Wert `{"captured_at", "ref", "quality"}`. Eine fehlende Quelle steht **nicht** als
    Platzhalter in `sources`; ob sie noch aussteht oder endgültig fehlt, ergibt sich aus
    dem Fensterende (`observations.service.resolve`) statt aus einem gespeicherten
    Zustand, der veralten könnte.
    """

    __tablename__ = "plant_observation"
    __table_args__ = (
        UniqueConstraint("grow_id", "zone_id", "window_start", name="uq_plant_observation_window"),
    )

    grow_id: Mapped[str] = mapped_column(ForeignKey("grow.id", ondelete="CASCADE"), nullable=False)
    zone_id: Mapped[str] = mapped_column(String(36), default="", nullable=False)
    """Leerer Text statt NULL: Teil der Eindeutigkeitsprüfung gegen das Fenster, und
    NULL wäre dort nicht eindeutig vergleichbar (dieselbe Begründung wie
    `DerivedMetric.zone_id`, sensors/models.py)."""

    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    """Fensteranfang — der Zeitstempel der Quelle, die die Observation eröffnet hat."""

    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    window_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    sources: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
