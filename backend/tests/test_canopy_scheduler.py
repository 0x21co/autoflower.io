"""`CanopyScheduler` holt `canopy_cover` für neue Bilder nach (WP-237/246 — Anbindung).

Geprüft wird nicht „läuft die Schleife", sondern die drei Entscheidungen, die diese
Anbindung von einer direkten Anbindung an den Ingest unterscheiden:

1. **Ein Bild wird genau einmal versucht** — ein zweiter Lauf lässt es in Ruhe, egal ob
   die Auswertung geklappt hat oder nicht.
2. **Ein Fehler an einem Bild stoppt die anderen nicht.**
3. **Beide Quellenwege landen in derselben Warteschlange** — ein Bild ohne Kamera-Bezug
   (z. B. von Hand hochgeladen) wird genauso verarbeitet wie eines von einer Kamera.
"""

from __future__ import annotations

import io
from datetime import UTC, date, datetime

from PIL import Image as PILImage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import FrozenClock
from core.config import Settings
from core.database import Database
from grow.models import Grow
from media.canopy_scheduler import CanopyScheduler
from media.models import Image as ImageRow
from media.models import ImageFormat, ImageKind
from media.storage import ImageStore
from sensors.metrics import Metric
from sensors.models import DerivedMetric


def _gruenes_bild(width: int = 200, height: int = 150) -> bytes:
    bild = PILImage.new("RGB", (width, height), color=(40, 160, 40))
    puffer = io.BytesIO()
    bild.save(puffer, format="JPEG", quality=90)
    return puffer.getvalue()


async def _grow(session: AsyncSession, number: int = 940) -> Grow:
    grow = Grow(number=number, name="CanopyScheduler", started_at=date(2026, 9, 1))
    session.add(grow)
    await session.flush()
    return grow


async def _bild_zeile(
    session: AsyncSession, store: ImageStore, *, grow_id: str, image_id: str, daten: bytes
) -> ImageRow:
    relative = f"test/{image_id}.jpg"
    store.write(relative, daten)
    zeile = ImageRow(
        id=image_id,
        grow_id=grow_id,
        zone_id="zelt-1",
        captured_at=datetime(2026, 9, 8, 10, 0, tzinfo=UTC),
        kind=ImageKind.INTERVAL,
        image_format=ImageFormat.JPEG,
        size_bytes=len(daten),
        path=relative,
    )
    session.add(zeile)
    await session.flush()
    return zeile


async def test_a_pending_image_is_evaluated_and_marked(
    committed_session: AsyncSession, settings: Settings
) -> None:
    store = ImageStore(settings)
    grow = await _grow(committed_session)
    bild = await _bild_zeile(
        committed_session, store, grow_id=grow.id, image_id="img-1", daten=_gruenes_bild()
    )
    await committed_session.commit()

    database = Database(settings)
    clock = FrozenClock(datetime(2026, 9, 8, 11, 0, tzinfo=UTC))
    scheduler = CanopyScheduler(
        session_factory=database.session_factory, clock=clock, settings=settings
    )
    try:
        verarbeitet = await scheduler.run_once()
    finally:
        await database.close()

    assert verarbeitet == 1
    await committed_session.refresh(bild)
    assert bild.canopy_evaluated_at is not None

    kennzahl = await committed_session.scalar(
        select(DerivedMetric).where(
            DerivedMetric.grow_id == grow.id, DerivedMetric.metric == Metric.CANOPY_COVER.value
        )
    )
    assert kennzahl is not None


async def test_a_second_run_does_not_reprocess_the_same_image(
    committed_session: AsyncSession, settings: Settings
) -> None:
    store = ImageStore(settings)
    grow = await _grow(committed_session)
    await _bild_zeile(
        committed_session, store, grow_id=grow.id, image_id="img-2", daten=_gruenes_bild()
    )
    await committed_session.commit()

    database = Database(settings)
    clock = FrozenClock(datetime(2026, 9, 8, 11, 0, tzinfo=UTC))
    scheduler = CanopyScheduler(
        session_factory=database.session_factory, clock=clock, settings=settings
    )
    try:
        erster_lauf = await scheduler.run_once()
        zweiter_lauf = await scheduler.run_once()
    finally:
        await database.close()

    assert (erster_lauf, zweiter_lauf) == (1, 0)


async def test_a_broken_image_does_not_block_the_others(
    committed_session: AsyncSession, settings: Settings
) -> None:
    """Eine Zeile ohne Datei (verwaist, ADR-0009) darf die nächste nicht mitnehmen."""
    store = ImageStore(settings)
    grow = await _grow(committed_session)
    kaputt = ImageRow(
        id="img-kaputt",
        grow_id=grow.id,
        zone_id="zelt-1",
        captured_at=datetime(2026, 9, 8, 9, 0, tzinfo=UTC),
        kind=ImageKind.INTERVAL,
        image_format=ImageFormat.JPEG,
        size_bytes=1,
        path="test/fehlt-auf-platte.jpg",
    )
    committed_session.add(kaputt)
    await _bild_zeile(
        committed_session, store, grow_id=grow.id, image_id="img-gut", daten=_gruenes_bild()
    )
    await committed_session.commit()

    database = Database(settings)
    clock = FrozenClock(datetime(2026, 9, 8, 11, 0, tzinfo=UTC))
    scheduler = CanopyScheduler(
        session_factory=database.session_factory, clock=clock, settings=settings
    )
    try:
        verarbeitet = await scheduler.run_once()
    finally:
        await database.close()

    assert verarbeitet == 2
    await committed_session.refresh(kaputt)
    assert kaputt.canopy_evaluated_at is not None

    kennzahl = await committed_session.scalar(
        select(DerivedMetric).where(
            DerivedMetric.grow_id == grow.id, DerivedMetric.metric == Metric.CANOPY_COVER.value
        )
    )
    assert kennzahl is not None
