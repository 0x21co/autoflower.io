"""Timelapse und Tagesvergleich (Spec §26, ADR-0010, WP-028c).

Zwei Dinge werden hier geprüft, und beide sind Entscheidungen aus ADR-0010:

* **Standardmäßig nur Referenzbilder.** Ein Timelapse aus allen Bildern zeigt vor allem
  das Licht an- und ausgehen.
* **Der Videoexport ist optional, und der Test läuft in beiden Fällen.** Ohne ffmpeg
  muss die Antwort 503 sein und den Grund nennen; mit ffmpeg muss eine abspielbare Datei
  entstehen. Ein Pfad, der nur auf einer Maschine mit ffmpeg lebt und dort nie geprüft
  wird, ist die eigentliche Gefahr dieser Entscheidung.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings
from media.models import Camera, Image, ImageFormat, ImageKind
from media.storage import ImageStore
from media.timelapse import ffmpeg_available, frames, render_video
from tests.test_media_storage import png

BERLIN = ZoneInfo("Europe/Berlin")
START = datetime(2026, 8, 1, tzinfo=UTC)

needs_ffmpeg = pytest.mark.skipif(
    not ffmpeg_available(), reason="ffmpeg ist nicht installiert (ADR-0010)"
)


@pytest.fixture
async def grow(client: AsyncClient) -> dict[str, Any]:
    body: dict[str, Any] = (
        await client.post("/api/v1/grows", json={"name": "Timelapse", "started_at": "2026-08-01"})
    ).json()
    return body


async def add_image(
    session: AsyncSession,
    store: ImageStore,
    *,
    grow_id: str,
    when: datetime,
    kind: ImageKind = ImageKind.REFERENCE,
    camera_id: str | None = None,
) -> Image:
    from core.models import new_id

    image_id = new_id()
    data = png(32, 24)
    relative = store.relative_path(image_id, when, ImageFormat.PNG)
    store.write(relative, data)
    image = Image(
        id=image_id,
        grow_id=grow_id,
        camera_id=camera_id,
        captured_at=when,
        kind=kind,
        image_format=ImageFormat.PNG,
        width=32,
        height=24,
        size_bytes=len(data),
        path=relative,
    )
    session.add(image)
    await session.flush()
    return image


# ── Die Bildfolge ─────────────────────────────────────────────────────────────


async def test_the_sequence_is_chronological_with_day_numbers(
    session: AsyncSession, settings: Settings
) -> None:
    """Tagesnummern und keine Kalenderdaten — dieselbe Sprache wie die Timeline (§25)."""
    store = ImageStore(settings)
    grow_id = await _grow(session)
    for day in (5, 1, 3):
        await add_image(
            session, store, grow_id=grow_id, when=START + timedelta(days=day - 1, hours=12)
        )

    sequence = await frames(session, grow_id=grow_id, started_at=START.date())
    assert [frame.day for frame in sequence] == [1, 3, 5]


async def test_only_reference_pictures_by_default(
    session: AsyncSession, settings: Settings
) -> None:
    """**Die Entscheidung aus ADR-0010.** Ein Timelapse aus allen Bildern zeigt vor allem
    das Licht an- und ausgehen; die Pflanze ist darin die kleinere Bewegung."""
    store = ImageStore(settings)
    grow_id = await _grow(session)
    await add_image(session, store, grow_id=grow_id, when=START + timedelta(hours=12))
    await add_image(
        session,
        store,
        grow_id=grow_id,
        when=START + timedelta(hours=18),
        kind=ImageKind.INTERVAL,
    )

    assert len(await frames(session, grow_id=grow_id, started_at=START.date())) == 1
    assert len(await frames(session, grow_id=grow_id, started_at=START.date(), kind=None)) == 2


async def test_the_hour_filter_picks_one_picture_per_day(
    session: AsyncSession, settings: Settings
) -> None:
    """Damit sich aus Intervallbildern nachträglich eine Reihe zur gleichen Tageszeit
    bilden lässt — der Unterschied zwischen sichtbarem Wachstum und flackerndem Licht."""
    store = ImageStore(settings)
    grow_id = await _grow(session)
    for day in range(3):
        for hour in (3, 11, 20):
            await add_image(
                session,
                store,
                grow_id=grow_id,
                when=START + timedelta(days=day, hours=hour),
                kind=ImageKind.INTERVAL,
            )

    sequence = await frames(session, grow_id=grow_id, started_at=START.date(), kind=None, hour=12)
    assert [frame.captured_at.hour for frame in sequence] == [11, 11, 11]
    assert [frame.day for frame in sequence] == [1, 2, 3]


async def test_the_day_of_the_hour_filter_is_local_time(
    session: AsyncSession, settings: Settings
) -> None:
    """Eine Aufnahme um 23:30 Ortszeit gehört zu **diesem** Tag.

    In UTC gerechnet fiele sie in den Folgetag und verdrängte dort die richtige —
    dieselbe Falle wie beim Lichtplan (WP-010) und bei den Bildpfaden (WP-028a).
    """
    store = ImageStore(settings)
    grow_id = await _grow(session)
    # 21:30 UTC ist in Berlin 23:30 desselben Tages, in UTC noch der 1. August.
    await add_image(session, store, grow_id=grow_id, when=datetime(2026, 8, 1, 21, 30, tzinfo=UTC))
    # 22:30 UTC ist in Berlin 00:30 des 2. August.
    await add_image(session, store, grow_id=grow_id, when=datetime(2026, 8, 1, 22, 30, tzinfo=UTC))

    in_utc = await frames(session, grow_id=grow_id, started_at=START.date(), hour=23)
    in_berlin = await frames(
        session, grow_id=grow_id, started_at=START.date(), hour=23, zone=BERLIN
    )
    assert len(in_utc) == 1, "in UTC liegen beide am 1. August"
    assert len(in_berlin) == 2, "in Berlin liegt die zweite Aufnahme am 2. August"


# ── Der Endpunkt ──────────────────────────────────────────────────────────────


async def test_the_endpoint_reports_whether_a_video_is_possible(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Damit die Oberfläche den Export-Knopf nur zeigt, wenn er etwas tut. Ein Knopf, der
    in einen Fehler führt, ist schlechter als keiner."""
    body = (await client.get(f"/api/v1/images/timelapse?grow_id={grow['id']}")).json()
    assert body["video"]["available"] is ffmpeg_available()
    if not ffmpeg_available():
        assert "ffmpeg" in body["video"]["reason"]
        assert "apt-get" in body["video"]["reason"], "die Meldung nennt den Weg"


async def test_an_empty_sequence_is_not_an_error(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Ein Grow ohne Bilder ist ein normaler Zustand, kein Fehler."""
    response = await client.get(f"/api/v1/images/timelapse?grow_id={grow['id']}")
    assert response.status_code == 200
    body = response.json()
    assert body["count"] == 0
    assert body["first_at"] is None


async def test_all_is_an_explicit_choice(client: AsyncClient, grow: dict[str, Any]) -> None:
    """`?kind=` (leer) wäre ein Validierungsfehler und `?kind` weglassen heisst
    „Standard". `all` ist darum ein eigener Wert."""
    assert (
        await client.get(f"/api/v1/images/timelapse?grow_id={grow['id']}&kind=all")
    ).status_code == 200
    assert (
        await client.get(f"/api/v1/images/timelapse?grow_id={grow['id']}&kind=")
    ).status_code == 422


async def test_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/images/timelapse?grow_id=gibt-es-nicht")).status_code == 404


async def test_the_sequence_carries_no_paths(
    client: AsyncClient, committed_session: AsyncSession, settings: Settings, grow: dict[str, Any]
) -> None:
    """Der Ablageort ist eine Angelegenheit des Backends (ADR-0009)."""
    await add_image(
        committed_session,
        ImageStore(settings),
        grow_id=grow["id"],
        when=START + timedelta(hours=12),
    )
    await committed_session.commit()

    body = (await client.get(f"/api/v1/images/timelapse?grow_id={grow['id']}")).json()
    assert body["count"] == 1
    assert "path" not in body["frames"][0]


# ── Der Videoexport ───────────────────────────────────────────────────────────


@pytest.mark.skipif(ffmpeg_available(), reason="hier geht es um den Fall ohne ffmpeg")
async def test_without_ffmpeg_the_export_says_so(client: AsyncClient, grow: dict[str, Any]) -> None:
    """**503 mit Grund, kein leerer Download.**"""
    response = await client.get(f"/api/v1/images/timelapse/video?grow_id={grow['id']}")
    assert response.status_code == 503
    assert "ffmpeg" in response.json()["detail"]


@needs_ffmpeg
async def test_with_ffmpeg_a_playable_file_appears(
    client: AsyncClient, committed_session: AsyncSession, settings: Settings, grow: dict[str, Any]
) -> None:
    """Mit ffmpeg muss eine Datei entstehen, die auch eine ist.

    Geprüft am Inhalt: ein MP4 trägt `ftyp` in den ersten Bytes. „Antwort war 200"
    würde auch eine leere Datei bestehen.
    """
    store = ImageStore(settings)
    for day in range(3):
        await add_image(
            committed_session, store, grow_id=grow["id"], when=START + timedelta(days=day, hours=12)
        )
    await committed_session.commit()

    response = await client.get(f"/api/v1/images/timelapse/video?grow_id={grow['id']}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "video/mp4"
    assert b"ftyp" in response.content[:32]
    assert len(response.content) > 200


@needs_ffmpeg
async def test_rendering_without_pictures_is_refused(settings: Settings) -> None:
    with pytest.raises(ValueError):
        await render_video(ImageStore(settings), [])


async def test_a_video_of_nothing_is_404(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Nur sinnvoll mit ffmpeg — ohne ffmpeg greift vorher der 503. Beides ist eine
    Antwort mit Grund, und das ist der Punkt."""
    response = await client.get(f"/api/v1/images/timelapse/video?grow_id={grow['id']}")
    assert response.status_code in (404, 503)
    detail = response.json()["detail"]
    assert "Referenzbilder" in detail or "ffmpeg" in detail


# ── Tagesvergleich ────────────────────────────────────────────────────────────


async def test_two_days_can_be_compared(
    client: AsyncClient, committed_session: AsyncSession, settings: Settings, grow: dict[str, Any]
) -> None:
    store = ImageStore(settings)
    for day in (0, 6):
        await add_image(
            committed_session, store, grow_id=grow["id"], when=START + timedelta(days=day, hours=12)
        )
    await committed_session.commit()

    body = (await client.get(f"/api/v1/images/compare?grow_id={grow['id']}&day_a=1&day_b=7")).json()
    assert body["left"]["day"] == 1
    assert body["right"]["day"] == 7
    assert body["days_between"] == 6
    assert body["left"]["note"] is None


async def test_a_day_without_a_reference_picture_says_so(
    client: AsyncClient, committed_session: AsyncSession, settings: Settings, grow: dict[str, Any]
) -> None:
    """**Ein Vergleich, der schweigt, behauptet etwas.**

    Eine Intervallaufnahme um 03:00 gegen ein Referenzbild um 12:00 zeigt vor allem das
    Licht — als Wachstum gelesen ist das eine falsche Aussage.
    """
    store = ImageStore(settings)
    await add_image(committed_session, store, grow_id=grow["id"], when=START + timedelta(hours=12))
    await add_image(
        committed_session,
        store,
        grow_id=grow["id"],
        when=START + timedelta(days=6, hours=3),
        kind=ImageKind.INTERVAL,
    )
    await committed_session.commit()

    body = (await client.get(f"/api/v1/images/compare?grow_id={grow['id']}&day_a=1&day_b=7")).json()
    assert body["right"]["kind"] == "interval"
    assert body["right"]["note"] is not None
    assert "Referenzbild" in body["right"]["note"]


async def test_a_day_without_any_picture_is_404(client: AsyncClient, grow: dict[str, Any]) -> None:
    response = await client.get(f"/api/v1/images/compare?grow_id={grow['id']}&day_a=1&day_b=2")
    assert response.status_code == 404
    assert "Tag 1" in response.json()["detail"]


async def test_the_comparison_can_be_limited_to_one_camera(
    client: AsyncClient, committed_session: AsyncSession, settings: Settings, grow: dict[str, Any]
) -> None:
    """Zwei Kameras im Zelt zeigen zwei Ansichten; ein Vergleich zwischen ihnen zeigt den
    Standortwechsel, nicht das Wachstum."""
    store = ImageStore(settings)
    for camera_id in ("cam-a", "cam-b"):
        committed_session.add(
            Camera(id=camera_id, name=camera_id, grow_id=grow["id"], driver_type="simulation")
        )
    await committed_session.flush()
    await add_image(
        committed_session,
        store,
        grow_id=grow["id"],
        when=START + timedelta(hours=12),
        camera_id="cam-a",
    )
    await add_image(
        committed_session,
        store,
        grow_id=grow["id"],
        when=START + timedelta(days=1, hours=12),
        camera_id="cam-b",
    )
    await committed_session.commit()

    both = await client.get(f"/api/v1/images/compare?grow_id={grow['id']}&day_a=1&day_b=2")
    assert both.status_code == 200
    only_a = await client.get(
        f"/api/v1/images/compare?grow_id={grow['id']}&day_a=1&day_b=2&camera_id=cam-a"
    )
    assert only_a.status_code == 404, "cam-a hat an Tag 2 nichts aufgenommen"


async def _grow(session: AsyncSession) -> str:
    from grow.models import Grow

    grow = Grow(number=620, name="Timelapse", started_at=START.date())
    session.add(grow)
    await session.flush()
    return grow.id
