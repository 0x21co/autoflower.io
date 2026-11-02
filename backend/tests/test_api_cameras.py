"""Kamera-Endpunkte (Spec §26, §44, WP-028b).

Der Zeitplan steht in `test_capture.py`, der Treiber in `test_camera.py`. Hier geht es um
die Entscheidungen der Endpunkte: dass ein unbekannter Treiber **beim Anlegen** auffällt
und nicht erst bei der ersten Aufnahme, dass eine gescheiterte Aufnahme mit 200 und Grund
antwortet statt mit einem Fehlercode, und dass Abschalten eine eigene Absicht ist.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from typing import Any, cast

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings
from media.storage import ImageStore


@pytest.fixture
async def grow(client: AsyncClient) -> dict[str, Any]:
    response = await client.post("/api/v1/grows", json={"name": "Kameras"})
    body: dict[str, Any] = response.json()
    return body


async def create(client: AsyncClient, **fields: Any) -> Any:
    payload = {"id": "cam-canopy", "name": "Canopy oben", **fields}
    return await client.post("/api/v1/cameras", json=payload)


# ── Treiber ───────────────────────────────────────────────────────────────────


async def test_the_driver_list_reports_load_errors_too(client: AsyncClient) -> None:
    """Ein Treiber, der sich nicht laden liess, ist der wahrscheinlichste Grund dafür,
    dass eine Kamera fehlt. Ihn zu verschweigen macht die Suche unmöglich."""
    body = (await client.get("/api/v1/cameras/drivers")).json()
    treiber = {item["driver_type"]: item for item in body["drivers"]}
    assert "simulation" in treiber
    assert body["errors"] == []
    # **Am Namen geprüft, nicht an der Position** (WP-218). Vorher stand hier
    # `body["drivers"][0]`, und das hiess stillschweigend „simulation ist der erste".
    # Mit `edge` gibt es seither einen Treiber, der alphabetisch davor liegt **und**
    # absichtlich kein `config_schema` hat: an einer Kamera, die von einem Edge Node
    # beliefert wird, ist hier nichts einzustellen. Der Test fiel damit um, ohne dass
    # an dem, was er prüfen soll, etwas falsch war.
    assert treiber["simulation"]["config_schema"], "die Oberfläche baut daraus das Formular"


async def test_the_driver_list_names_remote_and_ptz(client: AsyncClient) -> None:
    """WP-548: die Oberfläche braucht `remote` schon vor dem Anlegen einer Kamera, um
    zu wissen, ob ein Node-Feld sinnvoll ist — nicht erst über `driver_type == "..."`."""
    body = (await client.get("/api/v1/cameras/drivers")).json()
    treiber = {item["driver_type"]: item for item in body["drivers"]}
    assert treiber["simulation"]["remote"] is False
    assert treiber["simulation"]["ptz"] is False
    assert treiber["edge"]["remote"] is True
    assert treiber["edge"]["ptz"] is False
    assert treiber["obsbot_tail_air_srt"]["remote"] is True
    assert treiber["obsbot_tail_air_srt"]["ptz"] is True


async def test_an_unknown_driver_is_refused_at_creation(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """**Nicht erst bei der ersten Aufnahme.** Eine Kamera mit einem Treiber, den es
    nicht gibt, sieht in der Liste vollständig aus und liefert nie ein Bild — genau die
    Art Fehler, die man erst Tage später merkt.
    """
    response = await create(client, driver_type="gopro", grow_id=grow["id"])
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "gopro" in detail
    assert "simulation" in detail, "die Meldung nennt, was es gibt"


# ── Anlegen und Ändern ────────────────────────────────────────────────────────


async def test_a_camera_can_be_created(client: AsyncClient, grow: dict[str, Any]) -> None:
    response = await create(client, grow_id=grow["id"], interval_minutes=10, reference_hour=12)
    assert response.status_code == 201
    body = response.json()
    assert body["interval_minutes"] == 10
    assert body["reference_hour"] == 12
    assert body["image_count"] == 0
    assert body["last_capture_at"] is None


async def test_the_same_id_twice_is_409(client: AsyncClient, grow: dict[str, Any]) -> None:
    await create(client, grow_id=grow["id"])
    response = await create(client, grow_id=grow["id"], name="Nochmal")
    assert response.status_code == 409


async def test_an_unknown_grow_is_named(client: AsyncClient) -> None:
    response = await create(client, grow_id="gibt-es-nicht")
    assert response.status_code == 422
    assert "gibt-es-nicht" in response.json()["detail"]


async def test_an_id_with_spaces_is_refused(client: AsyncClient) -> None:
    """Sprechende IDs wie `cam-canopy` (Spec §10) — nicht „Kamera im Zelt oben"."""
    response = await create(client, id="Kamera im Zelt")
    assert response.status_code == 422


async def test_a_camera_can_be_changed(client: AsyncClient, grow: dict[str, Any]) -> None:
    await create(client, grow_id=grow["id"], interval_minutes=10)
    response = await client.patch(
        "/api/v1/cameras/cam-canopy", json={"interval_minutes": 30, "name": "Canopy neu"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["interval_minutes"] == 30
    assert body["name"] == "Canopy neu"


async def test_null_in_a_patch_does_not_switch_the_schedule_off(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """**`null` ist von „nicht mitgesendet" nicht zu unterscheiden.**

    Ein Formular, das ein leeres Feld schickt, würde sonst still die Intervallaufnahme
    abschalten — und niemand sieht es, bis Bilder fehlen. Abschalten ist eine Absicht und
    hat einen eigenen Endpunkt.
    """
    await create(client, grow_id=grow["id"], interval_minutes=10, reference_hour=12)
    body = (
        await client.patch(
            "/api/v1/cameras/cam-canopy", json={"interval_minutes": None, "reference_hour": None}
        )
    ).json()
    assert body["interval_minutes"] == 10
    assert body["reference_hour"] == 12

    off = (await client.delete("/api/v1/cameras/cam-canopy/schedule")).json()
    assert off["interval_minutes"] is None
    assert off["reference_hour"] is None


async def test_only_one_half_of_the_schedule_can_be_switched_off(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    await create(client, grow_id=grow["id"], interval_minutes=10, reference_hour=12)
    body = (await client.delete("/api/v1/cameras/cam-canopy/schedule?reference=false")).json()
    assert body["interval_minutes"] is None
    assert body["reference_hour"] == 12


# ── Aufnehmen ─────────────────────────────────────────────────────────────────


async def test_capturing_now_returns_the_camera_with_its_newest_picture(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    await create(client, grow_id=grow["id"])
    response = await client.post("/api/v1/cameras/cam-canopy/capture")
    assert response.status_code == 200
    body = response.json()
    assert body["image_count"] == 1
    assert body["last_image_id"] is not None
    assert body["last_error"] is None

    file = await client.get(f"/api/v1/images/{body['last_image_id']}/file")
    assert file.status_code == 200
    assert file.headers["content-type"] == "image/png"


async def test_a_failed_capture_answers_200_with_the_reason(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """**Kein Fehlercode.** Eine Kamera, die kein Bild liefert, ist ein Zustand der
    Anlage und kein Fehler des Aufrufs — dieselbe Haltung wie beim Ingest und beim
    Profil-Anwenden. Der Grund steht in `last_error`.
    """
    await create(client, grow_id=grow["id"], driver_config={"fail": True})
    response = await client.post("/api/v1/cameras/cam-canopy/capture")
    assert response.status_code == 200
    body = response.json()
    assert body["image_count"] == 0
    assert body["last_error"] is not None
    assert body["last_error_at"] is not None


async def test_a_camera_without_a_grow_says_so(client: AsyncClient) -> None:
    await create(client)
    response = await client.post("/api/v1/cameras/cam-canopy/capture")
    assert response.status_code == 409
    assert "Grow" in response.json()["detail"]


async def test_a_disabled_camera_does_not_capture_on_demand(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Stillgelegt heisst abgeschaltet, nicht „ausser auf Zuruf"."""
    await create(client, grow_id=grow["id"], enabled=False)
    response = await client.post("/api/v1/cameras/cam-canopy/capture")
    assert response.status_code == 409
    assert "stillgelegt" in response.json()["detail"]


async def test_the_kind_can_be_chosen(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Damit sich ein Referenzbild von Hand nachtragen lässt (§26)."""
    await create(client, grow_id=grow["id"])
    body = (await client.post("/api/v1/cameras/cam-canopy/capture?kind=reference")).json()
    image = (await client.get(f"/api/v1/images/{body['last_image_id']}")).json()
    assert image["kind"] == "reference"


# ── PTZ (WP-548) ─────────────────────────────────────────────────────────────────


async def test_a_camera_without_ptz_reports_so(client: AsyncClient, grow: dict[str, Any]) -> None:
    """`simulation` kann nicht schwenken — die Liste sagt das, ohne den Treibernamen zu
    kennen (`CameraPlugin.ptz`)."""
    body = (await create(client, grow_id=grow["id"])).json()
    assert body["ptz_capable"] is False


async def test_ptz_is_refused_for_a_camera_that_cannot_move(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    await create(client, grow_id=grow["id"])
    response = await client.post("/api/v1/cameras/cam-canopy/ptz", json={"pan": "left"})
    assert response.status_code == 409


async def test_a_ptz_capable_camera_reports_so_and_accepts_a_command(
    client: AsyncClient, grow: dict[str, Any], committed_session: AsyncSession
) -> None:
    from devices.models import Node
    from media.models import Camera

    committed_session.add(Node(id="pi-zelt", name="Pi im Zelt", kind="raspberrypi"))
    await committed_session.commit()
    body = (
        await create(
            client,
            grow_id=grow["id"],
            driver_type="obsbot_tail_air_srt",
            node_id="pi-zelt",
            driver_config={"visca_host": "192.168.1.50"},
        )
    ).json()
    assert body["ptz_capable"] is True

    response = await client.post("/api/v1/cameras/cam-canopy/ptz", json={"pan": "left", "speed": 8})
    assert response.status_code == 200

    camera = await committed_session.get(Camera, "cam-canopy")
    assert camera is not None
    assert camera.ptz_command == {"pan": "left", "speed": 8}
    assert camera.ptz_command_requested_at is not None


async def test_an_empty_ptz_command_is_refused(client: AsyncClient, grow: dict[str, Any]) -> None:
    """Ohne pan/tilt/zoom/preset hätte der Befehl keine Wirkung — das soll auffallen,
    nicht stillschweigend nichts tun."""
    await create(
        client,
        grow_id=grow["id"],
        driver_type="obsbot_tail_air_srt",
        driver_config={"visca_host": "192.168.1.50"},
    )
    response = await client.post("/api/v1/cameras/cam-canopy/ptz", json={})
    assert response.status_code == 422


async def test_ptz_is_refused_for_a_disabled_camera(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    await create(
        client,
        grow_id=grow["id"],
        driver_type="obsbot_tail_air_srt",
        driver_config={"visca_host": "192.168.1.50"},
        enabled=False,
    )
    response = await client.post("/api/v1/cameras/cam-canopy/ptz", json={"zoom": "in"})
    assert response.status_code == 409
    assert "stillgelegt" in response.json()["detail"]


async def test_the_last_ptz_command_overwrites_the_previous_one(
    client: AsyncClient, grow: dict[str, Any], committed_session: AsyncSession
) -> None:
    """Ein gehaltener Joystick ueberschreibt den vorherigen Befehl mit Absicht — keine
    Warteschlange (wie `capture_requested_at`)."""
    from media.models import Camera

    await create(
        client,
        grow_id=grow["id"],
        driver_type="obsbot_tail_air_srt",
        driver_config={"visca_host": "192.168.1.50"},
    )
    await client.post("/api/v1/cameras/cam-canopy/ptz", json={"pan": "left"})
    await client.post("/api/v1/cameras/cam-canopy/ptz", json={"pan": "right"})

    camera = await committed_session.get(Camera, "cam-canopy")
    assert camera is not None
    assert camera.ptz_command == {"pan": "right", "speed": 5}


# ── Entfernen ─────────────────────────────────────────────────────────────────


async def test_removing_a_camera_with_pictures_names_them(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    await create(client, grow_id=grow["id"])
    await client.post("/api/v1/cameras/cam-canopy/capture")

    response = await client.delete("/api/v1/cameras/cam-canopy")
    assert response.status_code == 409
    assert "1 Aufnahmen" in response.json()["detail"]
    assert "stilllegen" in response.json()["detail"]


async def test_the_pictures_survive_the_camera(
    client: AsyncClient, grow: dict[str, Any], settings: Settings
) -> None:
    """`image.camera_id` ist `SET NULL`: Aufnahmen sind Historie (§41) und hängen nicht
    daran, dass das Gerät noch existiert."""
    await create(client, grow_id=grow["id"])
    body = (await client.post("/api/v1/cameras/cam-canopy/capture")).json()
    image_id = body["last_image_id"]

    assert (await client.delete("/api/v1/cameras/cam-canopy?force=true")).status_code == 204

    image = (await client.get(f"/api/v1/images/{image_id}")).json()
    assert image["camera_id"] is None, "die Zuordnung ist weg"
    assert (await client.get(f"/api/v1/images/{image_id}/file")).status_code == 200
    assert len(ImageStore(settings).stored_files()) == 1, "die Datei liegt noch da"


async def test_an_empty_camera_can_be_removed_at_once(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Wer sich vertippt hat, soll nicht durch eine Rückfrage müssen, die nichts
    schützt."""
    await create(client, grow_id=grow["id"])
    assert (await client.delete("/api/v1/cameras/cam-canopy")).status_code == 204


async def test_an_unknown_camera_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/cameras/gibt-es-nicht")).status_code == 404
    assert (await client.post("/api/v1/cameras/gibt-es-nicht/capture")).status_code == 404


# ── Live-Ansicht (WP-261, ADR-0030) ─────────────────────────────────────────────
#
# **Der Endpunkt wird hier direkt aufgerufen, nicht ueber den HTTP-Client.** Seine
# Antwort ist ein `StreamingResponse`, dessen Erzeuger nie von selbst endet, solange
# jemand zusieht (genau der Zweck) — `httpx`s ASGI-Testtransport sammelt eine Antwort
# aber vor der Auslieferung vollstaendig ein, statt sie Stueck fuer Stueck durchzulassen,
# und ein Test, der ueber HTTP auf das erste Bild wartet, haengt darum unter dem
# Testtransport, nie am echten Server. Geprueft wird deshalb dieselbe Funktion, die die
# Route bedient — Setup-Nebenwirkungen (Absage, `stream_requested_until`) **und** ein
# echtes erstes Bild aus dem zurueckgegebenen Erzeuger, ohne den ASGI-Umweg.


def _context(client: AsyncClient) -> Any:
    transport: Any = client._transport  # noqa: SLF001 — Testinfrastruktur
    return transport.app.state.context


class _KeineAbmeldung:
    """Ersatz fuer `Request` — die Live-Ansicht braucht nur `is_disconnected()`."""

    async def is_disconnected(self) -> bool:
        return False


async def _erstes_bild_und_abmelden(antwort: Any) -> bytes:
    """Liest genau ein Bild aus der `StreamingResponse` und meldet danach ab.

    `body_iterator` ist bei Starlette als `AsyncIterable` typisiert — zu allgemein fuer
    `anext`/`aclose`, obwohl es zur Laufzeit immer der Generator aus `bilder()` ist
    (`api/v1/cameras.py`). Der Cast steht hier an einer Stelle statt an zweien.
    """
    erzeuger = cast(AsyncGenerator[bytes, None], antwort.body_iterator)
    try:
        return await anext(erzeuger)
    finally:
        await erzeuger.aclose()


async def test_a_camera_at_the_hub_streams_a_real_frame(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Kamera am Hub: eine eigene Aufnahmeschleife im Prozess liefert das erste Bild."""
    from api.v1.cameras import stream as stream_endpoint

    await create(client, grow_id=grow["id"])
    context = _context(client)

    # **`async with`, nicht `async for … context.database.session()`.** Eine Ausnahme
    # im Schleifenkörper (jeder fehlgeschlagene `assert`) erreicht den Erzeuger von
    # `Database.session()` nie — ein `for`-Rumpf, der wirft, wird nie per `athrow` in
    # den Generator zurückgereicht, sein Aufräumcode (Commit/Schliessen) läuft also
    # nie, und die Transaktion bleibt offen, bis der Garbage Collector sie irgendwann
    # einholt. Genau das liess einen späteren Test mit derselben Node-ID kollidieren.
    # `async with` ruft `__aexit__` dagegen garantiert auf, auch bei einer Ausnahme.
    async with context.database.session_factory() as session:
        antwort = await stream_endpoint(
            "cam-canopy",
            _KeineAbmeldung(),  # type: ignore[arg-type]
            session,
            context,
        )
        assert antwort.media_type is not None
        assert antwort.media_type.startswith("multipart/x-mixed-replace")
        chunk = await _erstes_bild_und_abmelden(antwort)
        assert chunk.startswith(b"--motherplant-live")
        assert b"Content-Type: image/png" in chunk, "die Simulation liefert PNG (Spec §49)"


async def test_a_disabled_camera_refuses_the_stream(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    await create(client, grow_id=grow["id"], enabled=False)
    antwort = await client.get("/api/v1/cameras/cam-canopy/stream")
    assert antwort.status_code == 409
    assert "stillgelegt" in antwort.json()["detail"]


async def test_opening_the_stream_for_a_remote_camera_requests_it(
    client: AsyncClient, grow: dict[str, Any], committed_session: AsyncSession
) -> None:
    """Fuer eine entfernte Kamera setzt das Oeffnen `stream_requested_until` in die
    Zukunft — der Node liest das beim naechsten Konfigurationsabruf (ADR-0029). Kein
    lokaler Aufnahmelauf: das erste Bild kommt hier vom (simulierten) Ingest-Pfad."""
    from api.v1.cameras import stream as stream_endpoint
    from devices.models import Node
    from media.models import Camera

    committed_session.add(Node(id="pi-zelt", name="Pi im Zelt", kind="raspberrypi"))
    await committed_session.commit()
    await create(client, grow_id=grow["id"], driver_type="edge", node_id="pi-zelt")
    context = _context(client)

    # `async with`, nicht `async for` — Begründung in der vorigen Funktion.
    async with context.database.session_factory() as session:
        antwort = await stream_endpoint(
            "cam-canopy",
            _KeineAbmeldung(),  # type: ignore[arg-type]
            session,
            context,
        )
        kamera = await committed_session.get(Camera, "cam-canopy")
        assert kamera is not None
        assert kamera.stream_requested_until is not None
        assert kamera.stream_requested_until > context.clock.now()

        # Ein Live-Frame, wie ihn `POST /ingest/cameras/{id}/stream-frame` einreichen
        # wuerde — die entfernte Kamera hat keine eigene Aufnahmeschleife am Hub.
        await context.stream_hub.veroeffentlichen("cam-canopy", _fake_jpeg())
        chunk = await _erstes_bild_und_abmelden(antwort)
        assert b"Content-Type: image/jpeg" in chunk


def _fake_jpeg() -> bytes:
    from tests.test_media_storage import jpeg

    return jpeg()
