"""Aufnehmen und der Zeitplan (Spec §26, WP-028b).

Der wichtigste Test dieser Datei ist `test_the_state_survives_a_restart`: **der Zustand
steht in der Datenbank, nicht im Speicher**. Ein Merker im Scheduler wäre nach einem
Neustart auf „nie", und eine Kamera mit Stundentakt nähme sofort wieder auf.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import FrozenClock
from core.config import Settings
from media.camera import CameraRegistry
from media.capture import capture, due_kind, last_capture, request_reference
from media.models import Camera, Image, ImageKind
from media.scheduler import CameraScheduler
from media.storage import ImageStore

BERLIN = ZoneInfo("Europe/Berlin")
UTC_ZONE = ZoneInfo("UTC")


@pytest.fixture
def registry() -> CameraRegistry:
    found = CameraRegistry()
    found.discover()
    return found


@pytest.fixture
def store(settings: Settings) -> ImageStore:
    return ImageStore(settings)


async def make_grow(session: AsyncSession) -> str:
    from grow.models import Grow

    grow = Grow(number=610, name="Kamera", started_at=datetime(2026, 8, 1, tzinfo=UTC).date())
    session.add(grow)
    await session.flush()
    return grow.id


def camera(grow_id: str | None, **fields: object) -> Camera:
    fields.setdefault("driver_config", {"width": 32, "height": 24})
    fields.setdefault("driver_type", "simulation")
    return Camera(
        id="cam-1",
        name="Canopy",
        grow_id=grow_id,
        **fields,
    )


# ── Aufnehmen ─────────────────────────────────────────────────────────────────


async def test_a_capture_writes_file_and_row(
    session: AsyncSession, registry: CameraRegistry, store: ImageStore
) -> None:
    grow_id = await make_grow(session)
    subject = camera(grow_id)
    session.add(subject)
    await session.flush()

    clock = FrozenClock(datetime(2026, 8, 5, 12, tzinfo=UTC))
    result = await capture(
        session,
        camera=subject,
        registry=registry,
        store=store,
        clock=clock,
        kind=ImageKind.REFERENCE,
    )
    assert result.ok
    assert result.kind is ImageKind.REFERENCE

    image = await session.get(Image, result.image_id)
    assert image is not None
    assert image.camera_id == "cam-1"
    assert image.grow_id == grow_id
    assert image.captured_at == clock.now(), "der Aufnahmezeitpunkt, nicht die Ablagezeit"
    assert store.read(image.path) is not None, "die Datei liegt da, wo die Zeile sagt"


async def test_a_camera_without_a_grow_does_not_capture(
    session: AsyncSession, registry: CameraRegistry, store: ImageStore
) -> None:
    """Ein Bild ohne Grow wäre ein Bild ohne Bedeutung (ADR-0009). Der Endpunkt sagt
    das, statt den Grow zu erraten."""
    subject = camera(None)
    session.add(subject)
    await session.flush()

    result = await capture(
        session, camera=subject, registry=registry, store=store, clock=FrozenClock()
    )
    assert not result.ok
    assert result.skipped is not None
    assert "Grow" in result.skipped
    assert store.stored_files() == set(), "keine Datei ohne Zeile"


async def test_a_failing_camera_is_remembered_and_reported_once(
    session: AsyncSession, registry: CameraRegistry, store: ImageStore
) -> None:
    """**Ein Fehler wird festgehalten, nicht verschluckt** — aber nur einmal gemeldet.

    Eine Kamera mit ausgestecktem Kabel würde sonst alle zehn Minuten ein Ereignis
    erzeugen; dieselbe Lehre wie bei den 7.800 Audit-Zeilen aus WP-042. Der Wechsel von
    „ging" zu „geht nicht" ist die Nachricht, nicht der Zustand.
    """
    from grow.models import GrowEvent

    grow_id = await make_grow(session)
    subject = camera(grow_id, driver_config={"fail": True})
    session.add(subject)
    await session.flush()

    clock = FrozenClock()
    for _ in range(3):
        result = await capture(session, camera=subject, registry=registry, store=store, clock=clock)
        assert not result.ok
        assert result.error is not None

    assert subject.last_error is not None
    assert subject.last_error_at == clock.now()

    events = list(
        (
            await session.scalars(
                select(GrowEvent).where(
                    GrowEvent.grow_id == grow_id, GrowEvent.type == "camera_failed"
                )
            )
        ).all()
    )
    assert len(events) == 1, f"drei Fehlversuche, {len(events)} Ereignisse"
    assert events[0].subject_id == "cam-1"
    assert store.stored_files() == set()


async def test_a_successful_capture_clears_the_old_error(
    session: AsyncSession, registry: CameraRegistry, store: ImageStore
) -> None:
    """Sonst steht dort ewig ein Problem, das es nicht mehr gibt — und niemand glaubt der
    Anzeige noch."""
    grow_id = await make_grow(session)
    subject = camera(grow_id, driver_config={"fail": True})
    session.add(subject)
    await session.flush()
    await capture(session, camera=subject, registry=registry, store=store, clock=FrozenClock())
    first_error = subject.last_error
    assert first_error is not None

    subject.driver_config = {"width": 32, "height": 24}
    result = await capture(
        session, camera=subject, registry=registry, store=store, clock=FrozenClock()
    )
    assert result.ok
    assert subject.last_error is None
    assert subject.last_error_at is None


# ── Der Zeitplan ──────────────────────────────────────────────────────────────


async def test_nothing_is_due_without_a_schedule(session: AsyncSession) -> None:
    """Standard ist: keine Intervallaufnahme. 10 Minuten sind rund 4.500 Bilder je Grow
    (ADR-0009) — wer das will, soll es einschalten."""
    grow_id = await make_grow(session)
    subject = camera(grow_id)
    session.add(subject)
    await session.flush()
    assert await due_kind(session, subject, datetime(2026, 8, 5, 12, tzinfo=UTC), UTC_ZONE) is None


async def test_a_disabled_camera_is_never_due(session: AsyncSession) -> None:
    """Stillgelegt heisst abgeschaltet, nicht „ausser im Zeitplan"."""
    grow_id = await make_grow(session)
    subject = camera(grow_id, enabled=False, interval_minutes=10, reference_hour=12)
    session.add(subject)
    await session.flush()
    assert await due_kind(session, subject, datetime(2026, 8, 5, 12, tzinfo=UTC), UTC_ZONE) is None


async def test_the_first_interval_capture_happens_at_once(session: AsyncSession) -> None:
    grow_id = await make_grow(session)
    subject = camera(grow_id, interval_minutes=10)
    session.add(subject)
    await session.flush()

    decision = await due_kind(session, subject, datetime(2026, 8, 5, 12, tzinfo=UTC), UTC_ZONE)
    assert decision is not None
    assert decision[0] is ImageKind.INTERVAL


async def test_the_interval_is_respected(
    session: AsyncSession, registry: CameraRegistry, store: ImageStore
) -> None:
    grow_id = await make_grow(session)
    subject = camera(grow_id, interval_minutes=10)
    session.add(subject)
    await session.flush()

    start = datetime(2026, 8, 5, 12, tzinfo=UTC)
    await capture(
        session,
        camera=subject,
        registry=registry,
        store=store,
        clock=FrozenClock(start),
        kind=ImageKind.INTERVAL,
    )

    assert await due_kind(session, subject, start + timedelta(minutes=9), UTC_ZONE) is None
    later = await due_kind(session, subject, start + timedelta(minutes=10), UTC_ZONE)
    assert later is not None and later[0] is ImageKind.INTERVAL


async def test_the_reference_picture_uses_local_time(session: AsyncSession) -> None:
    """**„Daily reference 12:00" ist 12 Uhr vor Ort gemeint** (Spec §26).

    In UTC gerechnet wanderte das Referenzbild mit der Sommerzeit, und der Vergleich
    zweier Tage verglich verschiedene Tageszeiten — genau die Aussage, um die es geht.
    Dieselbe Falle wie beim Lichtplan in WP-010.
    """
    grow_id = await make_grow(session)
    subject = camera(grow_id, reference_hour=12)
    session.add(subject)
    await session.flush()

    # 10:30 UTC ist in Berlin (Sommerzeit) 12:30 — dort ist es fällig, in UTC nicht.
    moment = datetime(2026, 8, 5, 10, 30, tzinfo=UTC)
    assert await due_kind(session, subject, moment, UTC_ZONE) is None
    berlin = await due_kind(session, subject, moment, BERLIN)
    assert berlin is not None and berlin[0] is ImageKind.REFERENCE


async def test_only_one_reference_picture_per_day(
    session: AsyncSession, registry: CameraRegistry, store: ImageStore
) -> None:
    grow_id = await make_grow(session)
    subject = camera(grow_id, reference_hour=12)
    session.add(subject)
    await session.flush()

    noon = datetime(2026, 8, 5, 12, tzinfo=UTC)
    await capture(
        session,
        camera=subject,
        registry=registry,
        store=store,
        clock=FrozenClock(noon),
        kind=ImageKind.REFERENCE,
    )
    assert await due_kind(session, subject, noon + timedelta(hours=5), UTC_ZONE) is None

    tomorrow = await due_kind(session, subject, noon + timedelta(days=1), UTC_ZONE)
    assert tomorrow is not None and tomorrow[0] is ImageKind.REFERENCE


async def test_the_reference_picture_wins_when_both_are_due(
    session: AsyncSession, registry: CameraRegistry, store: ImageStore
) -> None:
    """Das Referenzbild ist der Vergleichspunkt zwischen den Tagen (§26); ein
    Intervallbild gibt es zehn Minuten später wieder."""
    grow_id = await make_grow(session)
    subject = camera(grow_id, interval_minutes=10, reference_hour=12)
    session.add(subject)
    await session.flush()

    decision = await due_kind(session, subject, datetime(2026, 8, 5, 12, tzinfo=UTC), UTC_ZONE)
    assert decision is not None and decision[0] is ImageKind.REFERENCE


async def test_a_missed_reference_picture_is_taken_late(session: AsyncSession) -> None:
    """Nach einem Stromausfall um 11:59 darf das Bild von 12:00 nicht verlorengehen.

    Genau das könnte ein Merker im Speicher nicht: er wüsste nicht, dass es fehlt.
    """
    grow_id = await make_grow(session)
    subject = camera(grow_id, reference_hour=12)
    session.add(subject)
    await session.flush()

    decision = await due_kind(session, subject, datetime(2026, 8, 5, 20, tzinfo=UTC), UTC_ZONE)
    assert decision is not None and decision[0] is ImageKind.REFERENCE


# ── Der Scheduler ─────────────────────────────────────────────────────────────


async def test_the_scheduler_captures_what_is_due(
    committed_session: AsyncSession,
    settings: Settings,
    registry: CameraRegistry,
) -> None:
    grow_id = await make_grow(committed_session)
    subject = camera(grow_id, interval_minutes=10)
    committed_session.add(subject)
    await committed_session.commit()

    store = ImageStore(settings)
    from core.database import Database

    database = Database(settings)
    clock = FrozenClock(datetime(2026, 8, 5, 12, tzinfo=UTC))
    scheduler = CameraScheduler(
        session_factory=database.session_factory,
        clock=clock,
        registry=registry,
        settings=settings,
        zone=UTC_ZONE,
    )
    try:
        first = await scheduler.run_once()
        assert [result.ok for result in first] == [True]

        # Direkt danach ist nichts fällig — der Zeitplan hält.
        assert await scheduler.run_once() == []

        clock.advance(timedelta(minutes=10).total_seconds())
        again = await scheduler.run_once()
        assert [result.ok for result in again] == [True]
    finally:
        await database.close()

    assert len(store.stored_files()) == 2


async def test_the_scheduler_never_tries_a_remote_camera(
    committed_session: AsyncSession,
    settings: Settings,
    registry: CameraRegistry,
) -> None:
    """WP-547: seit die Oberfläche einen Takt an einer Edge-Kamera setzen darf, würde sie
    hier wie eine lokale "fällig" aussehen. Der Hub darf trotzdem nie versuchen, sie
    auszulösen — der Treiber (`drivers/camera_edge.py`) kann es nicht, und der Node holt
    sich den Takt selbst über `GET /api/v1/ingest/cameras/{id}/config` ab.
    """
    grow_id = await make_grow(committed_session)
    subject = camera(grow_id, driver_type="edge", driver_config={}, interval_minutes=10)
    committed_session.add(subject)
    await committed_session.commit()

    store = ImageStore(settings)
    from core.database import Database

    database = Database(settings)
    clock = FrozenClock(datetime(2026, 8, 5, 12, tzinfo=UTC))
    scheduler = CameraScheduler(
        session_factory=database.session_factory,
        clock=clock,
        registry=registry,
        settings=settings,
        zone=UTC_ZONE,
    )
    try:
        assert await scheduler.run_once() == []
    finally:
        await database.close()

    assert store.stored_files() == set()


async def test_the_state_survives_a_restart(
    committed_session: AsyncSession,
    settings: Settings,
    registry: CameraRegistry,
) -> None:
    """**Der Kern des Pakets.** Ein neuer Scheduler — also ein Neustart des Hubs — darf
    nicht sofort wieder aufnehmen. Der Zustand steht in der Bildtabelle, nicht im
    Speicher.
    """
    from core.database import Database

    grow_id = await make_grow(committed_session)
    subject = camera(grow_id, interval_minutes=10)
    committed_session.add(subject)
    await committed_session.commit()

    database = Database(settings)
    clock = FrozenClock(datetime(2026, 8, 5, 12, tzinfo=UTC))

    def build() -> CameraScheduler:
        """Ein **neuer** Scheduler — das ist der Neustart, um den es geht."""
        return CameraScheduler(
            session_factory=database.session_factory,
            clock=clock,
            registry=registry,
            settings=settings,
            zone=UTC_ZONE,
        )

    try:
        assert [result.ok for result in await build().run_once()] == [True]
        clock.advance(60.0)
        assert await build().run_once() == [], "ein Neustart nimmt nicht sofort wieder auf"
    finally:
        await database.close()


async def test_a_broken_camera_does_not_stop_the_others(
    committed_session: AsyncSession,
    settings: Settings,
    registry: CameraRegistry,
) -> None:
    """Eine Kamera ist eine Quelle, und eine kaputte Quelle stoppt keinen Grow."""
    from core.database import Database

    grow_id = await make_grow(committed_session)
    broken = camera(grow_id, interval_minutes=10, driver_config={"fail": True})
    broken.id = "cam-broken"
    working = camera(grow_id, interval_minutes=10)
    working.id = "cam-good"
    committed_session.add_all([broken, working])
    await committed_session.commit()

    database = Database(settings)
    try:
        scheduler = CameraScheduler(
            session_factory=database.session_factory,
            clock=FrozenClock(datetime(2026, 8, 5, 12, tzinfo=UTC)),
            registry=registry,
            settings=settings,
            zone=UTC_ZONE,
        )
        results = {result.camera_id: result.ok for result in await scheduler.run_once()}
    finally:
        await database.close()

    assert results == {"cam-broken": False, "cam-good": True}


# ── Hilfen ────────────────────────────────────────────────────────────────────


async def test_the_scheduler_skips_a_run_instead_of_falling_back_when_usb_is_unreachable(
    committed_session: AsyncSession,
    settings: Settings,
    registry: CameraRegistry,
) -> None:
    """WP-515: `media_target=usb` ohne Stick lässt den Lauf ausfallen — kein stilles
    Ablegen unter `media_root`, dieselbe Haltung wie beim Backup-Ziel."""
    from core.database import Database

    grow_id = await make_grow(committed_session)
    committed_session.add(camera(grow_id, interval_minutes=10))
    await committed_session.commit()

    ziel_usb = settings.model_copy(update={"media_target": "usb"})
    database = Database(ziel_usb)
    clock = FrozenClock(datetime(2026, 8, 5, 12, tzinfo=UTC))
    scheduler = CameraScheduler(
        session_factory=database.session_factory,
        clock=clock,
        registry=registry,
        settings=ziel_usb,
        zone=UTC_ZONE,
    )
    try:
        results = await scheduler.run_once()
    finally:
        await database.close()

    assert results == []
    assert ImageStore(settings).stored_files() == set()


async def test_last_capture_is_none_without_pictures(session: AsyncSession) -> None:
    assert await last_capture(session, "cam-1") is None


def test_the_test_store_is_a_throwaway_directory(settings: Settings) -> None:
    """Absicherung gegen die Falle, die diese Schicht geformt hat: schreibt die Testreihe
    ins echte Medien-Verzeichnis, fällt es nicht auf — der Test bleibt grün."""
    assert Path("/data/media") not in ImageStore(settings).root.parents
    assert ImageStore(settings).root != Path("/data/media")


async def test_reference_picture_is_stored(
    committed_session: AsyncSession,
    settings: Settings,
    registry: CameraRegistry,
) -> None:
    from core.database import Database

    grow_id = await make_grow(committed_session)
    committed_session.add(camera(grow_id, reference_hour=12))
    await committed_session.commit()

    database = Database(settings)
    clock = FrozenClock(datetime(2026, 8, 5, 12, tzinfo=UTC))
    scheduler = CameraScheduler(
        session_factory=database.session_factory,
        clock=clock,
        registry=registry,
        settings=settings,
        zone=UTC_ZONE,
    )
    try:
        results = await scheduler.run_once()
    finally:
        await database.close()

    assert [result.ok for result in results] == [True]
    assert len(ImageStore(settings).stored_files()) == 1


# ── Referenzbild an einer entfernten Kamera ───────────────────────────────────


async def test_a_remote_camera_gets_its_reference_picture_requested_once_a_day(
    session: AsyncSession,
) -> None:
    grow_id = await make_grow(session)
    subject = camera(grow_id, driver_type="edge", driver_config={}, reference_hour=5)
    session.add(subject)
    await session.flush()

    before = datetime(2026, 8, 5, 4, 59, tzinfo=BERLIN)
    assert await request_reference(session, subject, before, BERLIN) is None
    assert subject.capture_requested_at is None

    at_five = datetime(2026, 8, 5, 5, 0, tzinfo=BERLIN)
    assert await request_reference(session, subject, at_five, BERLIN) is not None
    assert subject.capture_requested_at == at_five
    assert subject.extra["capture_kind"] == "reference"

    # Der Node holt die Anforderung erst später ab: nicht erneut setzen, sonst nähme er
    # bei jedem Durchlauf ein neues Bild auf.
    later = datetime(2026, 8, 5, 5, 1, tzinfo=BERLIN)
    assert await request_reference(session, subject, later, BERLIN) is None
    assert subject.capture_requested_at == at_five

    next_day = datetime(2026, 8, 6, 5, 0, tzinfo=BERLIN)
    assert await request_reference(session, subject, next_day, BERLIN) is not None


async def test_no_reference_request_when_the_day_already_has_one(session: AsyncSession) -> None:
    grow_id = await make_grow(session)
    subject = camera(grow_id, driver_type="edge", driver_config={}, reference_hour=5)
    session.add(subject)
    await session.flush()
    session.add(
        Image(
            id="img-ref",
            grow_id=grow_id,
            camera_id=subject.id,
            captured_at=datetime(2026, 8, 5, 3, 10, tzinfo=UTC),
            kind=ImageKind.REFERENCE,
            image_format="jpeg",
            path="x.jpg",
            size_bytes=1,
        )
    )
    await session.flush()

    now = datetime(2026, 8, 5, 8, 0, tzinfo=BERLIN)
    assert await request_reference(session, subject, now, BERLIN) is None
