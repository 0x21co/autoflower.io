"""Gemeinsamer Beobachtungsvertrag für Rohmessung und abgeleitete Kennzahl (WP-239).

docs/PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md, PI-01: Eine Auswertung, die eine Grösse lesen
will, soll nicht wissen müssen, ob sie als Rohmesswert (`measurement`) oder als berechnete
Kennzahl (`derived_metric`) abgelegt ist. Temperatur kommt direkt vom Sensor, VPD ist immer
eine Rechnung — aus Sicht der Auswertung ist beides „der aktuelle Wert einer Grösse, mit
Einheit und Qualität, für einen Grow und eine Zone".

**Was dieser Vertrag ausdrücklich nicht tut.** `measurement` und `derived_metric` werden
nicht zusammengelegt (Produktkonzept PI-01, „keine Zusammenlegung"). Ein Rohmesswert bleibt
unveränderlich, eine Kennzahl bleibt neu berechenbar — das Datenmodell (CLAUDE.md §1) trägt
diesen Unterschied bewusst weiter. Dieses Modul ist nur der **Leseweg**, keine dritte
Tabelle, und dupliziert nicht die auf Performance getrimmten Verlaufsabfragen mit
Continuous Aggregates (`api/v1/metrics.py`, `sensors/repository.py`) — die bleiben, wie sie
sind, und bedienen weiter Diagramme und Exporte.

**Herkunft ist ein Pflichtfeld, kein Rateergebnis.** `ObservationRef.origin` entscheidet,
welche Tabelle gelesen wird — ein Sensor-Typ und eine Kennzahl mit demselben Namen (heute
nicht der Fall, aber vom Datenmodell her nicht ausgeschlossen) können sich dadurch nicht
verwechseln.

**Modellbasierte Aussagen** (z. B. `media/vision.py::ImageObservation`) gehören bewusst
nicht in diesen Leseweg. Sie sind kein Skalarwert mit Einheit, sondern Fliesstext mit
Modell-/Prompt-Provenienz (ADR-0019) — ein drittes `Origin`-Mitglied dafür wäre heute ein
Erweiterungspunkt ohne Aufrufer (CLAUDE.md §1, „erst bei der zweiten echten
Implementierung"). Braucht PI-05/WP-242 später einen gemeinsamen Zugriff auch auf diese
Aussagen, bekommt der seine eigene, an die Textform passende Erweiterung.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from sensors.models import DerivedMetric, Measurement


class Origin(enum.StrEnum):
    """Herkunft eines Werts — die Tabelle, aus der gelesen wird."""

    MEASUREMENT = "measurement"
    DERIVED_METRIC = "derived_metric"


class ObservationStatus(enum.StrEnum):
    """Zustand eines gelesenen Werts — nie ein stillschweigendes `None`."""

    OK = "ok"
    MISSING = "missing"
    """Für diese Referenz liegt kein Wert vor (nie gemessen, oder ausserhalb des
    betrachteten Zeitraums)."""
    STALE = "stale"
    """Ein Wert liegt vor, ist aber älter als die vom Aufrufer verlangte Frische."""
    NOT_COMPARABLE = "not_comparable"
    """Ein Wert liegt vor, seine Qualität unterschreitet aber die verlangte Schwelle."""


@dataclass(frozen=True, slots=True)
class ObservationRef:
    """Eindeutige Adresse einer Grösse: Herkunft, Schlüssel, Grow, Zone.

    `key` ist bewusst `str`, nicht die geschlossene `Metric`-Aufzählung
    (`sensors/metrics.py`) — eine simulierte oder neue Kennzahl, die dort noch keinen
    Eintrag hat, muss trotzdem über denselben Vertrag lesbar sein.
    """

    origin: Origin
    key: str
    grow_id: str
    zone_id: str = ""
    """Leerer Text für grow-weite Grössen — dieselbe Konvention wie `DerivedMetric.zone_id`
    (nie `None`: Teil eines Primär-/Eindeutigkeitsschlüssels, `NULL` wäre dort nicht
    eindeutig vergleichbar)."""


@dataclass(frozen=True, slots=True)
class ObservationValue:
    """Ein gelesener Wert mit explizitem Zustand statt eines stillen `None`."""

    ref: ObservationRef
    status: ObservationStatus
    time: datetime | None = None
    value: float | None = None
    unit: str | None = None
    quality: float | None = None
    """`None` bei `derived_metric` — eine Kennzahl ist eine Rechnung, keine Messung mit
    Vertrauenswert (`sensors/models.py::DerivedMetric` hat keine Qualitätsspalte). Das
    bleibt hier sichtbar statt durch eine erfundene `1.0` verdeckt zu werden."""
    reason: str | None = None
    """Maschinenlesbarer Grund bei jedem Status ausser `ok`."""


def _zone_filter_measurement(zone_id: str) -> ColumnElement[bool]:
    """`measurement.zone_id` ist `NULL` für zonenlose Sensoren, `derived_metric.zone_id`
    dagegen `""` (Primärschlüsselspalte, s. o.). Zwei Tabellen, zwei Konventionen für
    „keine Zone" — genau die Verwechslung, die dieser Vertrag ausschliessen soll, wäre
    hier am naheliegendsten passiert.
    """
    if zone_id == "":
        return Measurement.zone_id.is_(None)
    return Measurement.zone_id == zone_id


async def _latest_measurement(
    session: AsyncSession, ref: ObservationRef
) -> tuple[datetime, float, str, float] | None:
    row = (
        await session.execute(
            select(Measurement.time, Measurement.value, Measurement.unit, Measurement.quality)
            .where(
                Measurement.grow_id == ref.grow_id,
                Measurement.sensor_type_id == ref.key,
                _zone_filter_measurement(ref.zone_id),
            )
            .order_by(Measurement.time.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    return row[0], float(row[1]), row[2], float(row[3])


async def _latest_derived_metric(
    session: AsyncSession, ref: ObservationRef
) -> tuple[datetime, float, str, None] | None:
    row = (
        await session.execute(
            select(DerivedMetric.time, DerivedMetric.value, DerivedMetric.unit)
            .where(
                DerivedMetric.grow_id == ref.grow_id,
                DerivedMetric.metric == ref.key,
                DerivedMetric.zone_id == ref.zone_id,
            )
            .order_by(DerivedMetric.time.desc())
            .limit(1)
        )
    ).first()
    if row is None:
        return None
    return row[0], float(row[1]), row[2], None


async def read_current(
    session: AsyncSession,
    ref: ObservationRef,
    *,
    now: datetime,
    max_age: timedelta | None = None,
    min_quality: float | None = None,
) -> ObservationValue:
    """Der jüngste Wert einer Referenz, mit explizitem Zustand.

    `max_age` und `min_quality` sind Aufrufer-Entscheidungen, keine Vorgabe dieses
    Moduls: was „frisch genug" oder „vertrauenswürdig genug" heisst, ist keine
    Eigenschaft der Grösse selbst, sondern der Frage, die der Aufrufer damit beantworten
    will (Spec §35 verlangt das für Sicherheitsentscheidungen, ein Chat-Kontext ist
    grosszügiger). Ohne Angabe wird nicht geprüft — ein weggelassener Parameter ist kein
    heimlicher Rückfall auf eine Zahl, die hier niemand entschieden hat.
    """
    row = (
        await _latest_measurement(session, ref)
        if ref.origin is Origin.MEASUREMENT
        else await _latest_derived_metric(session, ref)
    )
    if row is None:
        return ObservationValue(ref=ref, status=ObservationStatus.MISSING, reason="no_data")

    time, value, unit, quality = row
    if max_age is not None and now - time > max_age:
        return ObservationValue(
            ref=ref,
            status=ObservationStatus.STALE,
            time=time,
            value=value,
            unit=unit,
            quality=quality,
            reason="older_than_max_age",
        )
    if min_quality is not None and quality is not None and quality < min_quality:
        return ObservationValue(
            ref=ref,
            status=ObservationStatus.NOT_COMPARABLE,
            time=time,
            value=value,
            unit=unit,
            quality=quality,
            reason="quality_below_threshold",
        )
    return ObservationValue(
        ref=ref, status=ObservationStatus.OK, time=time, value=value, unit=unit, quality=quality
    )


async def read_history(
    session: AsyncSession,
    ref: ObservationRef,
    *,
    start: datetime,
    end: datetime,
    min_quality: float = 0.0,
) -> list[ObservationValue]:
    """Vorhandene Werte einer Referenz im Zeitraum, älteste zuerst.

    Liefert nur Punkte mit Qualität über `min_quality` (Vorgabe `0.0`, dieselbe
    Schwelle wie an den bestehenden Lesestellen, z. B. `automation/gateway.py::_latest`).
    Eine Verlaufsabfrage, die unbrauchbare Punkte mitzählt, würde das falsche Bild einer
    durchgängigen Reihe erzeugen. Wer wissen will, *dass* Punkte fehlten, liest das aus der
    Lücke zwischen den Zeitstempeln — kein Punkt behauptet hier einen erfundenen Wert.

    `derived_metric` hat keine Qualitätsspalte; `min_quality` wirkt dort nicht (jeder
    gespeicherte Wert gilt als brauchbar — dieselbe Annahme wie überall sonst im Projekt,
    wo `derived_metric` gelesen wird).
    """
    if ref.origin is Origin.MEASUREMENT:
        rows = (
            await session.execute(
                select(Measurement.time, Measurement.value, Measurement.unit, Measurement.quality)
                .where(
                    Measurement.grow_id == ref.grow_id,
                    Measurement.sensor_type_id == ref.key,
                    _zone_filter_measurement(ref.zone_id),
                    Measurement.time >= start,
                    Measurement.time < end,
                    Measurement.quality > min_quality,
                )
                .order_by(Measurement.time)
            )
        ).all()
        return [
            ObservationValue(
                ref=ref,
                status=ObservationStatus.OK,
                time=time,
                value=float(value),
                unit=unit,
                quality=float(quality),
            )
            for time, value, unit, quality in rows
        ]

    metric_rows = (
        await session.execute(
            select(DerivedMetric.time, DerivedMetric.value, DerivedMetric.unit)
            .where(
                DerivedMetric.grow_id == ref.grow_id,
                DerivedMetric.metric == ref.key,
                DerivedMetric.zone_id == ref.zone_id,
                DerivedMetric.time >= start,
                DerivedMetric.time < end,
            )
            .order_by(DerivedMetric.time)
        )
    ).all()
    return [
        ObservationValue(
            ref=ref, status=ObservationStatus.OK, time=time, value=float(value), unit=unit
        )
        for time, value, unit in metric_rows
    ]
