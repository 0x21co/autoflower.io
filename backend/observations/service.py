"""Zeitfenster-Zuordnung mehrerer Quellen zu einer `PlantObservation` (WP-245).

docs/KI_VISION_HARDWAREPLAN.md §9: unabhängige Nodes liefern zeitlich versetzt; die
Cloud ordnet sie innerhalb eines Zeitfensters derselben Beobachtung zu. Fehlende
Quellen bleiben sichtbar — nichts wird erfunden oder still ersetzt.

Ursprünglich für drei Quellenarten gebaut (RGB, Thermal, Klima); die Thermal-Quelle ist
seit dem Rückbau des Thermal-Features entfallen, Mechanismus und Tabelle bleiben für die
verbleibenden zwei Quellenarten unverändert gültig.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from observations.models import PlantObservation, SourceType

ALL_SOURCE_TYPES: tuple[SourceType, ...] = (
    SourceType.CANOPY_RGB,
    SourceType.CLIMATE,
)


@dataclass(frozen=True, slots=True)
class SourceEvent:
    """Ein eingetroffenes Quellenereignis, unabhängig von seiner Herkunft."""

    source_type: SourceType
    captured_at: datetime
    ref: str
    """Verweis auf die eigentlichen Daten — z. B. eine `Image.id` (RGB). Diese Klammer
    speichert keine Nutzdaten."""
    quality: float | None = None


@dataclass(frozen=True, slots=True)
class SourceStatus:
    """Der ausgewertete Zustand einer Quelle innerhalb einer Observation."""

    status: str
    """`ok` | `pending` | `missing`."""
    captured_at: datetime | None = None
    ref: str | None = None
    quality: float | None = None
    reason: str | None = None


async def assign_source(
    session: AsyncSession,
    *,
    grow_id: str,
    zone_id: str | None,
    event: SourceEvent,
    window: timedelta | None = None,
) -> PlantObservation:
    """Ordnet ein Quellenereignis einer `PlantObservation` zu, legt bei Bedarf eine an.

    Sucht zuerst eine bestehende Observation im selben Grow/Zone, deren Zeitfenster
    `event.captured_at` enthält und die diese Quelle noch nicht hat — eine zweite
    Aufnahme derselben Quellenart im selben Fenster eröffnet stattdessen eine neue
    Observation, statt die erste zu überschreiben. Findet sich keine, entsteht eine neue
    Observation mit `event.captured_at` als Fensteranfang.

    Die Kandidatensuche sperrt die Zeilen (`FOR UPDATE`): zwei nahezu gleichzeitige
    Ereignisse für dieselbe Zone dürfen sich nicht denselben Platz streitig machen
    (CLAUDE.md §8, „Prüfen-und-dann-Schreiben ist eine Race Condition"). Legt ein
    paralleler Schreiber im selben Moment dasselbe Fenster an, greift die
    `UniqueConstraint` auf der Tabelle; dieser Fall wird über eine Savepoint-Sicherung
    einmal erneut versucht.
    """
    window = window or timedelta(seconds=get_settings().observation_window_s)
    zone_key = zone_id or ""

    stmt = (
        select(PlantObservation)
        .where(
            PlantObservation.grow_id == grow_id,
            PlantObservation.zone_id == zone_key,
            PlantObservation.window_start <= event.captured_at,
            PlantObservation.window_end >= event.captured_at,
        )
        .order_by(PlantObservation.window_start)
        .with_for_update()
    )
    candidates = (await session.execute(stmt)).scalars().all()
    for obs in candidates:
        if event.source_type.value not in obs.sources:
            obs.sources = {**obs.sources, event.source_type.value: _entry(event)}
            return obs

    obs = PlantObservation(
        grow_id=grow_id,
        zone_id=zone_key,
        captured_at=event.captured_at,
        window_start=event.captured_at,
        window_end=event.captured_at + window,
        sources={event.source_type.value: _entry(event)},
    )
    session.add(obs)

    savepoint = await session.begin_nested()
    try:
        await session.flush()
    except IntegrityError:
        await savepoint.rollback()
        return await assign_source(
            session, grow_id=grow_id, zone_id=zone_id, event=event, window=window
        )
    else:
        await savepoint.commit()
    return obs


def _entry(event: SourceEvent) -> dict[str, object]:
    return {
        "captured_at": event.captured_at.isoformat(),
        "ref": event.ref,
        "quality": event.quality,
    }


def resolve(observation: PlantObservation, *, now: datetime) -> dict[SourceType, SourceStatus]:
    """Wertet aus, welche Quellen da sind, aussstehen oder endgültig fehlen.

    Vor Fensterende gilt eine fehlende Quelle als `pending` (kann noch eintreffen),
    danach als `missing` mit maschinenlesbarem Grund — analog zu §9 des Hardwareplans:
    ``RGB OK / Klima MISSING``.
    """
    result: dict[SourceType, SourceStatus] = {}
    for source_type in ALL_SOURCE_TYPES:
        raw = observation.sources.get(source_type.value)
        if raw is not None:
            result[source_type] = SourceStatus(
                status="ok",
                captured_at=datetime.fromisoformat(raw["captured_at"]),
                ref=raw["ref"],
                quality=raw.get("quality"),
            )
        elif now < observation.window_end:
            result[source_type] = SourceStatus(status="pending")
        else:
            result[source_type] = SourceStatus(status="missing", reason="no_event_in_window")
    return result
