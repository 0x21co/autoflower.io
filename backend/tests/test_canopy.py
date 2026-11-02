"""Erste Bildkennzahlen: `canopy_cover` und `growth_rate` (WP-237).

**Alle Bilder hier sind erzeugt, keine echten Grow-Fotos** — es gibt in dieser Umgebung
keine (siehe `media/canopy.py`, Modul-Docstring). Geprüft wird nicht „ist die Zahl
plausibel für eine echte Pflanze", sondern die drei Entscheidungen, die dieses WP trifft:

1. **Eine unbrauchbare Aufnahme wird gemeldet, nicht ausgewertet.**
2. **`canopy_cover` misst die tatsächliche Pflanzenfläche**, an einem Bild mit bekanntem
   Grün-Anteil nachgewiesen.
3. **`growth_rate` braucht einen Vorgänger** — ohne einen wird nichts erfunden, und mit
   einem stimmt die Rate mit der einfachen Differenzrechnung überein.
"""

from __future__ import annotations

import io
from datetime import UTC, date, datetime, timedelta

from PIL import Image as PILImage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import FrozenClock
from core.config import Settings
from grow.models import Grow
from media.canopy import EXG_SCHWELLE, measure, store
from media.models import Image as ImageRow
from media.models import ImageFormat, ImageKind
from media.storage import ImageStore
from sensors.metrics import Metric
from sensors.models import DerivedMetric


def _bild(width: int = 200, height: int = 150, *, gruen_anteil: float = 0.5) -> bytes:
    """Ein Bild mit einem exakt bekannten Grün-Anteil: die obere Hälfte 'Erde' (braun,
    kein Pflanzen-ExG), ein Block darunter 'Pflanze' (klar über der ExG-Schwelle)."""
    bild = PILImage.new("RGB", (width, height), color=(120, 90, 60))  # Erde
    gruen_zeilen = round(height * gruen_anteil)
    pflanze = PILImage.new("RGB", (width, gruen_zeilen), color=(40, 160, 40))  # Pflanze
    bild.paste(pflanze, (0, height - gruen_zeilen))
    puffer = io.BytesIO()
    bild.save(puffer, format="JPEG", quality=90)
    return puffer.getvalue()


def _dunkles_bild(width: int = 200, height: int = 150) -> bytes:
    bild = PILImage.new("RGB", (width, height), color=(2, 2, 2))
    puffer = io.BytesIO()
    bild.save(puffer, format="JPEG", quality=90)
    return puffer.getvalue()


def test_exg_threshold_separates_soil_from_plant() -> None:
    assert EXG_SCHWELLE < (2 * 160 - 40 - 40)  # Pflanze aus _bild()
    assert EXG_SCHWELLE >= (2 * 90 - 120 - 60)  # Erde aus _bild()


def test_canopy_cover_matches_the_known_green_fraction() -> None:
    daten = _bild(gruen_anteil=0.3)
    ergebnis = measure(daten)
    assert 0.25 < ergebnis.fraction < 0.35


async def _grow(session: AsyncSession, number: int = 930) -> Grow:
    grow = Grow(number=number, name="Canopy", started_at=date(2026, 9, 1))
    session.add(grow)
    await session.flush()
    return grow


async def _bild_zeile(
    session: AsyncSession,
    store_: ImageStore,
    *,
    grow_id: str,
    zone_id: str,
    captured_at: datetime,
    daten: bytes,
    image_id: str,
) -> ImageRow:
    relative = f"test/{image_id}.jpg"
    store_.write(relative, daten)
    zeile = ImageRow(
        id=image_id,
        grow_id=grow_id,
        zone_id=zone_id,
        captured_at=captured_at,
        kind=ImageKind.INTERVAL,
        image_format=ImageFormat.JPEG,
        size_bytes=len(daten),
        path=relative,
    )
    session.add(zeile)
    await session.flush()
    return zeile


async def test_an_unusable_image_is_reported_not_evaluated(
    session: AsyncSession, clock: FrozenClock, settings: Settings
) -> None:
    image_store = ImageStore(settings)
    grow = await _grow(session)
    zeile = await _bild_zeile(
        session,
        image_store,
        grow_id=grow.id,
        zone_id="zelt-1",
        captured_at=datetime(2026, 9, 8, 10, 0, tzinfo=UTC),
        daten=_dunkles_bild(),
        image_id="img-dunkel",
    )

    ergebnis = await store(session, clock, zeile, image_store)

    assert ergebnis.stored == 0
    assert ergebnis.reason is not None

    rows = (
        await session.scalars(
            select(DerivedMetric).where(DerivedMetric.metric == Metric.CANOPY_COVER.value)
        )
    ).all()
    assert rows == []


async def test_growth_rate_needs_a_predecessor(
    session: AsyncSession, clock: FrozenClock, settings: Settings
) -> None:
    image_store = ImageStore(settings)
    grow = await _grow(session)

    erste_zeit = datetime(2026, 9, 6, 10, 0, tzinfo=UTC)
    erstes_bild = await _bild_zeile(
        session,
        image_store,
        grow_id=grow.id,
        zone_id="zelt-1",
        captured_at=erste_zeit,
        daten=_bild(gruen_anteil=0.2),
        image_id="img-tag1",
    )
    erstes_ergebnis = await store(session, clock, erstes_bild, image_store)
    assert erstes_ergebnis.stored == 1  # nur canopy_cover, noch kein Vorgänger

    zweite_zeit = erste_zeit + timedelta(days=2)
    zweites_bild = await _bild_zeile(
        session,
        image_store,
        grow_id=grow.id,
        zone_id="zelt-1",
        captured_at=zweite_zeit,
        daten=_bild(gruen_anteil=0.4),
        image_id="img-tag3",
    )
    zweites_ergebnis = await store(session, clock, zweites_bild, image_store)
    assert zweites_ergebnis.stored == 2  # canopy_cover und growth_rate

    erste_cover = await session.scalar(
        select(DerivedMetric).where(
            DerivedMetric.grow_id == grow.id,
            DerivedMetric.metric == Metric.CANOPY_COVER.value,
            DerivedMetric.time == erste_zeit,
        )
    )
    zweite_cover = await session.scalar(
        select(DerivedMetric).where(
            DerivedMetric.grow_id == grow.id,
            DerivedMetric.metric == Metric.CANOPY_COVER.value,
            DerivedMetric.time == zweite_zeit,
        )
    )
    rate = await session.scalar(
        select(DerivedMetric).where(
            DerivedMetric.grow_id == grow.id,
            DerivedMetric.metric == Metric.GROWTH_RATE.value,
            DerivedMetric.time == zweite_zeit,
        )
    )
    assert erste_cover is not None and zweite_cover is not None and rate is not None
    erwartete_rate = round((zweite_cover.value - erste_cover.value) / 2, 3)
    assert rate.value == erwartete_rate
