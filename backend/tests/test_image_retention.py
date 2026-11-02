"""Aufbewahrung von Bildern (Spec §26, §41, ADR-0009, WP-044).

**Eine Regel, die Bilder löscht, ist eine Entscheidung über Datenverlust** — die Tests prüfen
darum vor allem, was **bleibt**:

* Referenzbilder (der Tagesvergleich hängt daran),
* Handaufnahmen (jemand hat den Auslöser gedrückt),
* alles an einem Ereignis (§16, §41),
* ein Bild je Kalendertag, damit ein Timelapse nicht leer wird.

Und dass ohne gesetzte Frist **gar nichts** passiert.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings
from grow.models import Grow
from media.models import Image, ImageFormat, ImageKind
from media.retention import apply, plan
from media.storage import ImageStore
from tests.test_media_storage import png

NOW = datetime(2026, 8, 20, 12, tzinfo=UTC)
BERLIN = ZoneInfo("Europe/Berlin")


@pytest.fixture
def store(settings: Settings) -> ImageStore:
    return ImageStore(settings)


async def make_grow(session: AsyncSession, number: int = 700) -> Grow:
    grow = Grow(number=number, name="Bilder", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    return grow


async def ensure_camera(session: AsyncSession, grow: Grow, camera_id: str) -> None:
    """Legt die Kamera an, falls sie fehlt.

    `Image.camera_id` ist ein Fremdschlüssel — eine erfundene Kennung geht nicht durch, und
    das ist richtig so: ein Bild ohne Kamera, die es je gab, wäre ein Bild ohne Herkunft.
    """
    from media.models import Camera

    if await session.get(Camera, camera_id) is not None:
        return
    session.add(
        Camera(
            id=camera_id,
            grow_id=grow.id,
            name=camera_id,
            driver_type="simulation",
        )
    )
    await session.flush()


async def add_image(
    session: AsyncSession,
    store: ImageStore,
    grow: Grow,
    *,
    captured_at: datetime,
    kind: ImageKind = ImageKind.INTERVAL,
    camera_id: str | None = "cam-1",
    event_id: str | None = None,
) -> Image:
    """Legt Zeile **und** Datei an — sonst prüft der Test die halbe Wahrheit."""
    if camera_id is not None:
        await ensure_camera(session, grow, camera_id)
    data = png(8, 8)
    image = Image(
        grow_id=grow.id,
        camera_id=camera_id,
        event_id=event_id,
        captured_at=captured_at,
        kind=kind,
        image_format=ImageFormat.PNG,
        width=8,
        height=8,
        size_bytes=len(data),
        path="",
    )
    session.add(image)
    await session.flush()
    image.path = store.relative_path(image.id, captured_at, ImageFormat.PNG)
    store.write(image.path, data)
    await session.flush()
    return image


# ── Ohne Frist passiert nichts ────────────────────────────────────────────────


async def test_without_a_retention_period_nothing_is_deleted(
    session: AsyncSession, store: ImageStore
) -> None:
    """**Die Vorgabe.** Ein geratener Vorgabewert löscht Daten, die niemand freigegeben hat —
    dieselbe Haltung wie bei den Sicherheitsgrenzen."""
    grow = await make_grow(session, 701)
    for tage in range(1, 40):
        await add_image(session, store, grow, captured_at=NOW - timedelta(days=tage))

    found = await plan(session, keep_days=0, now=NOW, zone=UTC)
    assert found.count == 0
    assert await apply(session, store=store, found=found) == 0
    assert len((await session.scalars(select(Image))).all()) == 39


# ── Was bleibt ────────────────────────────────────────────────────────────────


async def test_reference_pictures_stay(session: AsyncSession, store: ImageStore) -> None:
    """Der Vergleich „vor drei Wochen gegen heute" hängt an ihnen — sie zu löschen hiesse,
    die Frage unbeantwortbar zu machen, für die die Kamera aufgestellt wurde."""
    grow = await make_grow(session, 702)
    alt = await add_image(
        session, store, grow, captured_at=NOW - timedelta(days=60), kind=ImageKind.REFERENCE
    )

    found = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert found.doomed == []
    assert found.protected == 1
    assert await session.get(Image, alt.id) is not None


async def test_hand_taken_pictures_stay(session: AsyncSession, store: ImageStore) -> None:
    """Ein Mensch, der ein Bild macht, hat einen Grund, und die Anlage kennt ihn nicht."""
    grow = await make_grow(session, 703)
    await add_image(
        session, store, grow, captured_at=NOW - timedelta(days=90), kind=ImageKind.MANUAL
    )

    found = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert found.count == 0
    assert found.protected == 1


async def test_a_picture_on_an_event_stays(session: AsyncSession, store: ImageStore) -> None:
    """„So sah es aus, als ich das notiert habe" (§16) ist Teil der Geschichte des Grows
    (§41)."""
    from grow.models import GrowEvent

    grow = await make_grow(session, 704)
    event = GrowEvent(
        grow_id=grow.id,
        occurred_at=NOW - timedelta(days=60),
        type="note",
        title="Blattrand braun",
    )
    session.add(event)
    await session.flush()
    await add_image(session, store, grow, captured_at=NOW - timedelta(days=60), event_id=event.id)

    found = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert found.count == 0
    assert found.protected == 1


async def test_one_picture_per_day_survives(session: AsyncSession, store: ImageStore) -> None:
    """**Ein Timelapse ohne Rohmaterial wäre nach der Frist leer.**

    Ein Bild am Tag trägt den Verlauf weiter — und genau darum geht es bei einem Grow über
    zwölf Wochen.
    """
    grow = await make_grow(session, 705)
    tag = NOW - timedelta(days=40)
    for stunde in (6, 9, 12, 15, 18):
        await add_image(session, store, grow, captured_at=tag.replace(hour=stunde))

    found = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert found.count == 4
    assert found.kept_daily == 1

    await apply(session, store=store, found=found)
    rest = (await session.scalars(select(Image))).all()
    assert len(rest) == 1
    assert rest[0].captured_at.hour == 6, "das erste des Tages bleibt"


async def test_each_camera_keeps_its_own_daily_picture(
    session: AsyncSession, store: ImageStore
) -> None:
    """Zwei Kameras zeigen zwei Orte. Ein Tagesbild je Tag **und Kamera** — sonst hätte die
    zweite Kamera nach der Frist keinen Verlauf mehr."""
    grow = await make_grow(session, 706)
    tag = NOW - timedelta(days=40)
    for kamera in ("cam-1", "cam-2"):
        for stunde in (6, 12):
            await add_image(
                session, store, grow, captured_at=tag.replace(hour=stunde), camera_id=kamera
            )

    found = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert found.kept_daily == 2
    assert found.count == 2


async def test_recent_pictures_are_untouched(session: AsyncSession, store: ImageStore) -> None:
    grow = await make_grow(session, 707)
    for stunde in range(0, 24, 3):
        await add_image(session, store, grow, captured_at=NOW - timedelta(hours=stunde))

    found = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert found.count == 0


# ── Der Kalendertag ist Ortszeit ──────────────────────────────────────────────


async def test_the_day_boundary_is_local_time(session: AsyncSession, store: ImageStore) -> None:
    """**Dieselbe Falle wie beim Lichtplan (WP-021b).**

    Ein „Bild je Tag" nach UTC wäre in Mitteleuropa im Sommer der Zeitraum 02:00 bis 02:00 —
    und das erste Bild des Tages eines aus der Nacht, in der die Lampe aus war. Hier liegen
    zwei Aufnahmen in **einem** Berliner Tag und in **zwei** UTC-Tagen.
    """
    grow = await make_grow(session, 708)
    # 23:30 UTC = 01:30 Berliner Zeit des Folgetags; 00:30 UTC = 02:30 desselben Tages.
    await add_image(session, store, grow, captured_at=datetime(2026, 7, 1, 23, 30, tzinfo=UTC))
    await add_image(session, store, grow, captured_at=datetime(2026, 7, 2, 0, 30, tzinfo=UTC))

    nach_utc = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert nach_utc.kept_daily == 2, "in UTC sind das zwei Tage"

    nach_berlin = await plan(session, keep_days=30, now=NOW, zone=BERLIN)
    assert nach_berlin.kept_daily == 1, "in Ortszeit ist es einer"
    assert nach_berlin.count == 1


# ── Reihenfolge beim Löschen ──────────────────────────────────────────────────


async def test_the_row_goes_before_the_file(session: AsyncSession, store: ImageStore) -> None:
    """**Von zwei unvollständigen Zuständen ist der harmlosere zu wählen** (ADR-0009).

    Eine Datei ohne Zeile kostet Platz und ist über `GET /images/orphans` auffindbar. Eine
    Zeile ohne Datei ist ein Bild, das die Liste verspricht und der Abruf nicht liefern kann.
    """
    grow = await make_grow(session, 709)
    tag = NOW - timedelta(days=40)
    behalten = await add_image(session, store, grow, captured_at=tag.replace(hour=6))
    weg = await add_image(session, store, grow, captured_at=tag.replace(hour=12))
    pfad = weg.path

    found = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert await apply(session, store=store, found=found) == 1

    assert await session.get(Image, weg.id) is None
    assert store.read(pfad) is None, "die Datei ist mit weg"
    assert store.read(behalten.path) is not None, "die andere nicht"


async def test_a_missing_file_does_not_stop_the_deletion(
    session: AsyncSession, store: ImageStore, settings: Settings
) -> None:
    """Eine Zeile ohne Datei ist genau der Fall, den die Aufbewahrung aufräumen soll — sie
    darf nicht daran scheitern, dass die Datei schon fehlt."""
    grow = await make_grow(session, 710)
    tag = NOW - timedelta(days=40)
    await add_image(session, store, grow, captured_at=tag.replace(hour=6))
    verwaist = await add_image(session, store, grow, captured_at=tag.replace(hour=12))
    Path(store.root / verwaist.path).unlink()

    found = await plan(session, keep_days=30, now=NOW, zone=UTC)
    assert await apply(session, store=store, found=found) == 1
    assert await session.get(Image, verwaist.id) is None


# ── Auf einen Grow beschränkt ─────────────────────────────────────────────────


async def test_the_plan_can_be_limited_to_one_grow(
    session: AsyncSession, store: ImageStore
) -> None:
    """Ein Grow, der aufgeräumt wird, ist etwas anderes als eine Anlage, die aufräumt."""
    eins = await make_grow(session, 711)
    zwei = await make_grow(session, 712)
    tag = NOW - timedelta(days=40)
    for grow in (eins, zwei):
        for stunde in (6, 12):
            await add_image(session, store, grow, captured_at=tag.replace(hour=stunde))

    found = await plan(session, keep_days=30, now=NOW, zone=UTC, grow_id=eins.id)
    assert found.count == 1
    assert all(image.grow_id == eins.id for image in found.doomed)
