"""Cloud-Observation-Synchronisierung über mehrere Nodes (WP-245).

docs/KI_VISION_HARDWAREPLAN.md §9: RGB-Node und Klima-Node haben je eine eigene Uhr und
liefern nicht synchron. Geprüft wird nicht „kommt ein Ereignis an", sondern die drei
Entscheidungen, die dieses WP trifft:

1. **Zeitversetzte Ereignisse landen in derselben Observation** — solange sie ins
   selbe Fenster fallen (§9-Beispiel: 09:59:58 / 10:00:01 / 10:00:03).
2. **Ein Ereignis ausserhalb des Fensters eröffnet eine neue Observation**, statt eine
   falsche Zuordnung zu erzwingen.
3. **Eine fehlende Quelle wird benannt, nicht erfunden** — `pending` solange das
   Fenster offen ist, `missing` mit Grund danach.

Beide Quellenarten (RGB, Klima) werden hier ausschliesslich über `SourceEvent`
simuliert — kein Treiber, keine Hardware nötig (§49). RGB hat bereits einen
produktiven Simulationstreiber (`drivers/camera_simulation.py`), Klima ebenso
(`drivers/simulation.py`) — hier interessiert nur die Zuordnung, nicht die Quelle der
Nutzdaten.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow
from observations.models import PlantObservation, SourceType
from observations.service import SourceEvent, assign_source, resolve

WINDOW = timedelta(seconds=120)


async def _grow(session: AsyncSession, number: int = 900) -> Grow:
    grow = Grow(number=number, name="Vision", started_at=date(2026, 9, 1))
    session.add(grow)
    await session.flush()
    return grow


async def test_staggered_sources_join_the_same_observation(session: AsyncSession) -> None:
    grow = await _grow(session)
    base = datetime(2026, 9, 8, 10, 0, 0, tzinfo=UTC)

    await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CLIMATE, base - timedelta(seconds=2), ref="m-1"),
        window=WINDOW,
    )
    obs = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CANOPY_RGB, base + timedelta(seconds=3), ref="img-1"),
        window=WINDOW,
    )

    result = (
        (await session.execute(select(PlantObservation).where(PlantObservation.grow_id == grow.id)))
        .scalars()
        .all()
    )
    assert len(result) == 1
    assert result[0].id == obs.id
    assert set(obs.sources) == {"climate", "canopy_rgb"}


async def test_an_event_outside_the_window_opens_a_new_observation(
    session: AsyncSession,
) -> None:
    grow = await _grow(session)
    base = datetime(2026, 9, 8, 10, 0, 0, tzinfo=UTC)

    first = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CLIMATE, base, ref="m-1"),
        window=WINDOW,
    )
    second = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CLIMATE, base + WINDOW + timedelta(seconds=1), ref="m-2"),
        window=WINDOW,
    )

    assert first.id != second.id


async def test_a_repeated_source_in_the_same_window_opens_a_new_observation(
    session: AsyncSession,
) -> None:
    """Zwei RGB-Aufnahmen kurz hintereinander sind zwei Beobachtungen, nicht eine mit
    überschriebenem Bild — sonst verliert die erste ihre Zuordnung stillschweigend."""
    grow = await _grow(session)
    base = datetime(2026, 9, 8, 10, 0, 0, tzinfo=UTC)

    first = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CANOPY_RGB, base, ref="img-1"),
        window=WINDOW,
    )
    second = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CANOPY_RGB, base + timedelta(seconds=5), ref="img-2"),
        window=WINDOW,
    )

    assert first.id != second.id
    assert first.sources["canopy_rgb"]["ref"] == "img-1"
    assert second.sources["canopy_rgb"]["ref"] == "img-2"


async def test_missing_source_is_pending_before_the_window_closes(
    session: AsyncSession,
) -> None:
    grow = await _grow(session)
    base = datetime(2026, 9, 8, 10, 0, 0, tzinfo=UTC)

    obs = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CLIMATE, base, ref="m-1"),
        window=WINDOW,
    )

    status = resolve(obs, now=base + timedelta(seconds=30))
    assert status[SourceType.CLIMATE].status == "ok"
    assert status[SourceType.CANOPY_RGB].status == "pending"
    assert status[SourceType.CANOPY_RGB].reason is None


async def test_missing_source_is_reported_with_a_reason_after_the_window(
    session: AsyncSession,
) -> None:
    grow = await _grow(session)
    base = datetime(2026, 9, 8, 10, 0, 0, tzinfo=UTC)

    obs = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CLIMATE, base, ref="m-1"),
        window=WINDOW,
    )

    status = resolve(obs, now=base + WINDOW + timedelta(seconds=1))
    assert status[SourceType.CANOPY_RGB].status == "missing"
    assert status[SourceType.CANOPY_RGB].reason == "no_event_in_window"


async def test_different_zones_do_not_share_an_observation(session: AsyncSession) -> None:
    grow = await _grow(session)
    base = datetime(2026, 9, 8, 10, 0, 0, tzinfo=UTC)

    a = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-1",
        event=SourceEvent(SourceType.CLIMATE, base, ref="m-1"),
        window=WINDOW,
    )
    b = await assign_source(
        session,
        grow_id=grow.id,
        zone_id="zelt-2",
        event=SourceEvent(SourceType.CLIMATE, base, ref="m-2"),
        window=WINDOW,
    )

    assert a.id != b.id
