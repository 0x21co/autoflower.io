"""Cloud Image Ingest für Edge-Kameras (WP-216, `docs/CAMERA_EDGE_NODE.md` §12–§16, §22).

Geprüft wird nicht „kommt ein Bild an", sondern die vier Entscheidungen, an denen dieser
Pfad scheitern kann:

1. **Wer darf schreiben** — Token → Node → Kamera → Grow, serverseitig. Ein Node, der die
   Kamera eines anderen bespielt, ist der Fall, den §16 ausschliesst.
2. **Was passiert bei einer Wiederholung** — ein Edge Node schickt erneut, wenn ihm die
   Antwort verlorengeht. Zweimal dasselbe Bild in der Timeline wäre ein Ruckler im
   Timelapse, den später niemand mehr erklärt.
3. **Welcher Statuscode** — der Uploader auf dem Pi teilt Antworten in „später nochmal"
   und „sichtbarer Fehler". Ein falsch gewählter Code entscheidet, ob eine Aufnahme
   wartet oder verlorengeht.
4. **Kommt der Node durch die Anmeldepflicht** — der Pfad trägt eine Kennung in der
   Mitte, und `OPEN_ENDPOINTS` konnte bis zu diesem WP nur exakte Zeichenketten.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from api.main import create_app
from core.config import Settings
from core.database import Database
from core.secrets import hash_token
from devices.models import Node, NodeStatus
from grow.models import Grow, GrowStatus
from media.models import Camera, Image, ImageKind
from observations.models import PlantObservation
from tests.test_media_storage import jpeg

TOKEN = "edge-token-geheim-0123456789"
FREMD_TOKEN = "fremd-token-geheim-0123456789"


@pytest.fixture
async def edge(committed_session: AsyncSession) -> dict[str, str]:
    """Ein Grow, zwei Nodes mit Token und eine Kamera am ersten davon."""
    grow = Grow(number=816, name="Edge", status=GrowStatus.ACTIVE, started_at=date(2026, 8, 1))
    committed_session.add(grow)
    committed_session.add(
        Node(id="pi-zelt", name="Pi im Zelt", kind="raspberrypi", token_hash=hash_token(TOKEN))
    )
    committed_session.add(
        Node(
            id="pi-fremd", name="Fremder Pi", kind="raspberrypi", token_hash=hash_token(FREMD_TOKEN)
        )
    )
    await committed_session.flush()
    committed_session.add(
        Camera(
            id="brio",
            name="BRIO",
            grow_id=grow.id,
            node_id="pi-zelt",
            driver_type="simulation",
            driver_config={},
        )
    )
    await committed_session.flush()
    ids = {"grow_id": grow.id}
    await committed_session.commit()
    return ids


def _felder(
    *,
    capture_id: str = "aufnahme-1",
    captured_at: datetime | None = None,
    data: bytes | None = None,
) -> tuple[dict[str, str], dict[str, tuple[str, bytes, str]]]:
    """Formularfelder und Datei so, wie `motherplant_edge/uploader.py` sie schickt."""
    rohdaten = jpeg() if data is None else data
    moment = captured_at or datetime.now(UTC) - timedelta(minutes=5)
    felder = {
        "capture_id": capture_id,
        "captured_at": moment.isoformat(),
        "width": "12",
        "height": "7",
        "sha256": hashlib.sha256(rohdaten).hexdigest(),
        "runtime_version": "0.1.0",
    }
    return felder, {"image": (f"{capture_id}.jpg", rohdaten, "image/jpeg")}


async def _lade_hoch(
    client: AsyncClient,
    *,
    kamera: str = "brio",
    token: str = TOKEN,
    node: str = "pi-zelt",
    capture_id: str = "aufnahme-1",
    captured_at: datetime | None = None,
    data: bytes | None = None,
) -> Response:
    felder, dateien = _felder(capture_id=capture_id, captured_at=captured_at, data=data)
    return await client.post(
        f"/api/v1/ingest/cameras/{kamera}/images",
        data=felder,
        files=dateien,
        headers={"X-Node-Id": node, "X-Node-Token": token},
    )


# ── Der Weg, für den das alles gebaut ist ───────────────────────────────────────


async def test_a_fake_jpeg_becomes_an_image_row_and_a_file(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession, settings: Settings
) -> None:
    """Fake-JPEG → API → Zeile in der Datenbank **und** Datei im Volume (§33).

    Beides zusammen: eine Zeile ohne Datei wäre ein Versprechen ohne Deckung, eine Datei
    ohne Zeile eine Waise, die niemand findet (ADR-0009).
    """
    antwort = await _lade_hoch(client)
    assert antwort.status_code == 201, antwort.text
    rumpf = antwort.json()
    assert rumpf["duplicate"] is False
    assert rumpf["grow_id"] == edge["grow_id"], "der Grow kommt aus der Kamera, nicht vom Node"

    zeile = await committed_session.get(Image, rumpf["image_id"])
    assert zeile is not None
    assert zeile.capture_id == "aufnahme-1"
    assert zeile.camera_id == "brio"
    assert zeile.kind is ImageKind.INTERVAL, "ein Edge-Bild ist Rohstoff fürs Timelapse"
    assert zeile.width == 12 and zeile.height == 7
    assert (settings.media_root / zeile.path).is_file(), "die Datei muss wirklich liegen"


async def test_an_image_after_a_reference_request_is_stored_as_reference(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Der Hub fordert das Tagesbild an; das nächste Bild des Nodes ist dieses."""
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.extra = {"capture_kind": "reference"}
    await committed_session.commit()

    antwort = await _lade_hoch(client, capture_id="tagesbild")
    assert antwort.status_code == 201, antwort.text
    zeile = await committed_session.get(Image, antwort.json()["image_id"])
    assert zeile is not None and zeile.kind is ImageKind.REFERENCE

    await committed_session.refresh(kamera)
    assert "capture_kind" not in kamera.extra, "gilt nur für ein Bild"

    folgebild = await _lade_hoch(client, capture_id="danach")
    zeile = await committed_session.get(Image, folgebild.json()["image_id"])
    assert zeile is not None and zeile.kind is ImageKind.INTERVAL


async def test_the_dimensions_come_from_the_file_not_from_the_form(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """**Was in der Datei steht, schlägt, was der Node behauptet** (§16).

    Die gemeldeten Zahlen sind eine Angabe des Absenders; die ersten Bytes sind das Bild.
    """
    felder, dateien = _felder()
    felder["width"] = "9999"
    felder["height"] = "1"
    antwort = await client.post(
        "/api/v1/ingest/cameras/brio/images",
        data=felder,
        files=dateien,
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    assert antwort.status_code == 201
    zeile = await committed_session.get(Image, antwort.json()["image_id"])
    assert zeile is not None
    assert (zeile.width, zeile.height) == (12, 7)


async def test_the_upload_marks_the_node_as_online(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """**Wer liefert, ist online** — dieselbe Stelle wie beim Messwertpfad.

    Ohne diese Zeile stünde ein Kameraknoten auf `OFFLINE`, während stündlich Bilder von
    ihm eintreffen, und eine Überwachung, die das meldet, ist wertlos.
    """
    node = await committed_session.get(Node, "pi-zelt")
    assert node is not None
    # Ueber `.value` verglichen und nicht mit `is`: mypy verengt den Typ sonst auf
    # `OFFLINE` und haelt die zweite Pruefung fuer unerreichbar — die Zeile dazwischen
    # veraendert den Wert aber in der Datenbank.
    assert node.status.value == NodeStatus.OFFLINE.value

    assert (await _lade_hoch(client)).status_code == 201

    await committed_session.refresh(node)
    assert node.status.value == NodeStatus.ONLINE.value
    assert node.last_seen_at is not None


# ── Zugang ──────────────────────────────────────────────────────────────────────


async def test_a_foreign_camera_is_refused(client: AsyncClient, edge: dict[str, str]) -> None:
    """**Die Zeile, die den Mandanten trennt.** Ein gültiges Token ist keine Erlaubnis für
    jede Kamera — nur für die, die diesem Node zugeordnet ist."""
    antwort = await _lade_hoch(client, token=FREMD_TOKEN, node="pi-fremd")
    assert antwort.status_code == 403
    assert "pi-zelt" not in antwort.text, "wem sie gehört, geht den Absender nichts an"


async def test_a_wrong_token_is_401(client: AsyncClient, edge: dict[str, str]) -> None:
    """Ein falsches Geheimnis ist ein Fehler und nie ein „dann eben ohne" (ADR-0008) —
    auch dann, wenn `require_node_token` aus ist."""
    antwort = await _lade_hoch(client, token="falsch")
    assert antwort.status_code == 401


async def test_without_a_token_the_path_is_refused_even_when_none_is_required(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """**Hier gibt es kein „dann eben ohne"**, anders als beim Messwertpfad.

    Der ganze Endpunkt entscheidet anhand des Nodes, welche Kamera und welcher Grow
    gemeint sind. Ohne Node gibt es nichts zu entscheiden — auch im Heimnetz nicht.
    """
    felder, dateien = _felder()
    antwort = await client.post("/api/v1/ingest/cameras/brio/images", data=felder, files=dateien)
    assert antwort.status_code == 401
    assert "X-Node-Token" in antwort.json()["detail"]


async def test_an_unknown_camera_is_404(client: AsyncClient, edge: dict[str, str]) -> None:
    antwort = await _lade_hoch(client, kamera="gibtsnicht")
    assert antwort.status_code == 404


async def test_a_disabled_camera_is_refused(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Stillgelegt heisst „nimm nicht auf" (WP-043). 403 ist für den Uploader endgültig —
    gewollt: eine stillgelegte Kamera, die weiter puffert, füllt die Karte des Pi."""
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.enabled = False
    await committed_session.commit()

    antwort = await _lade_hoch(client)
    assert antwort.status_code == 403


async def test_a_camera_without_a_grow_answers_409_so_the_node_keeps_the_picture(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """**409 und nicht 422**, und der Unterschied ist die ganze Absicht.

    409 steht in keiner der beiden Listen des Uploaders und gilt dort als „später
    nochmal". Die Aufnahmen bleiben also in der Warteschlange, bis jemand die Kamera einem
    Grow zuordnet — der Mangel ist behebbar und darf keine Bilder kosten.
    """
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.grow_id = None
    await committed_session.commit()

    antwort = await _lade_hoch(client)
    assert antwort.status_code == 409


# ── Idempotenz ──────────────────────────────────────────────────────────────────


async def test_the_same_capture_id_twice_leaves_one_row(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """**Der Normalfall an einer Leitung, die abreisst** (§12).

    Der Node hat die Bestätigung nicht gesehen und schickt erneut. Zweimal dasselbe Bild
    wäre ein Ruckler im Timelapse, den später niemand mehr erklärt.
    """
    erste = await _lade_hoch(client)
    zweite = await _lade_hoch(client)

    assert erste.status_code == 201
    assert zweite.status_code == 201
    assert zweite.json()["duplicate"] is True
    assert zweite.json()["image_id"] == erste.json()["image_id"]

    anzahl = await committed_session.scalar(
        select(func.count()).select_from(Image).where(Image.capture_id == "aufnahme-1")
    )
    assert anzahl == 1


async def test_two_different_captures_are_two_rows(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    assert (await _lade_hoch(client, capture_id="a")).status_code == 201
    assert (await _lade_hoch(client, capture_id="b")).status_code == 201
    anzahl = await committed_session.scalar(
        select(func.count()).select_from(Image).where(Image.camera_id == "brio")
    )
    assert anzahl == 2


# ── Was abgelehnt wird ──────────────────────────────────────────────────────────


async def test_something_that_is_not_an_image_is_422(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """Geprüft wird der **Inhalt**, nicht die Endung (ADR-0009). Der Dateiname sagt `.jpg`."""
    antwort = await _lade_hoch(client, data=b"das ist kein Bild, nur Text")
    assert antwort.status_code == 422


async def test_a_picture_over_the_limit_is_413(
    client: AsyncClient, edge: dict[str, str], settings: Settings, clean_database: Database
) -> None:
    """**413 und nicht 422**: „zu gross" trifft eine Grenze aus der Konfiguration, „kein
    Bild" trifft den Inhalt. Der Node zeigt daraus zwei verschiedene Sätze an."""
    eng = settings.model_copy(update={"max_image_mb": 0.001})
    application = create_app(eng, database=Database(eng, engine=clean_database.engine))
    transport = ASGITransport(app=application)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as eng_client,
        application.router.lifespan_context(application),
    ):
        antwort = await _lade_hoch(eng_client, data=jpeg() + b"\x00" * 4000)
    assert antwort.status_code == 413
    assert "MOTHERPLANT_MAX_IMAGE_MB" in antwort.text


async def test_an_overlong_capture_id_is_422_and_not_a_database_error(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """Sie muss in `String(64)` passen. Ohne die Längenangabe am Feld wäre das kein 422,
    sondern ein 500 — ein Fehler des Absenders, den die Anlage als eigenen meldete."""
    antwort = await _lade_hoch(client, capture_id="x" * 65)
    assert antwort.status_code == 422


async def test_a_wrong_checksum_is_refused(client: AsyncClient, edge: dict[str, str]) -> None:
    """Eine Summe, die nicht passt, ergibt beim Wiederholen dieselbe Summe — darum 422
    (endgültig) statt einer Aufnahme, die ewig in der Schlange kreist."""
    felder, dateien = _felder()
    felder["sha256"] = "00" * 32
    antwort = await client.post(
        "/api/v1/ingest/cameras/brio/images",
        data=felder,
        files=dateien,
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    assert antwort.status_code == 422
    assert "Prüfsumme" in antwort.json()["detail"]


async def test_a_picture_from_the_future_is_refused(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """Ein Bild von morgen steht in der Timeline vor allen echten Aufnahmen."""
    antwort = await _lade_hoch(client, captured_at=datetime.now(UTC) + timedelta(days=1))
    assert antwort.status_code == 422
    assert "Zukunft" in antwort.json()["detail"]


async def test_a_picture_from_1970_is_refused(client: AsyncClient, edge: dict[str, str]) -> None:
    """Eine Uhr ohne gesetztes Datum, nicht eine nachgeholte Aufnahme."""
    antwort = await _lade_hoch(client, captured_at=datetime(1970, 1, 1, tzinfo=UTC))
    assert antwort.status_code == 422


async def test_a_picture_from_three_days_ago_is_accepted(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """**Nachholen ist der Zweck der Warteschlange** (§21).

    Der Zeitstempel bleibt der der Aufnahme und wird nie durch „jetzt" ersetzt — sonst
    läge ein Bild, das drei Tage gewartet hat, drei Tage falsch in der Timeline.
    """
    aufgenommen = datetime.now(UTC) - timedelta(days=3)
    antwort = await _lade_hoch(client, captured_at=aufgenommen)
    assert antwort.status_code == 201
    zeile = await committed_session.get(Image, antwort.json()["image_id"])
    assert zeile is not None
    assert abs((zeile.captured_at - aufgenommen).total_seconds()) < 1


# ── Mengenbegrenzung ────────────────────────────────────────────────────────────


async def test_too_many_pictures_per_minute_is_429(
    client: AsyncClient, edge: dict[str, str], settings: Settings, clean_database: Database
) -> None:
    """§24. **429 und nicht 422**: der Upload ist in Ordnung, es ist nur zu viel davon."""
    eng = settings.model_copy(update={"ingest_max_images_per_minute": 1})
    application = create_app(eng, database=Database(eng, engine=clean_database.engine))
    transport = ASGITransport(app=application)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as eng_client,
        application.router.lifespan_context(application),
    ):
        assert (await _lade_hoch(eng_client, capture_id="a")).status_code == 201
        zweite = await _lade_hoch(eng_client, capture_id="b")
    assert zweite.status_code == 429
    assert "Bilder" in zweite.text, "die Meldung darf nicht von Messwerten reden"


async def test_the_measurement_budget_is_not_spent_on_pictures(
    client: AsyncClient, edge: dict[str, str], settings: Settings, clean_database: Database
) -> None:
    """**Zwei Zähler, mit Absicht.** Auf einem gemeinsamen nähme eine Kamera ihrem Node
    die Messwertquote weg — und ein Sensorknoten im Sekundentakt umgekehrt die Bildquote."""
    eng = settings.model_copy(update={"ingest_max_per_minute": 1})
    application = create_app(eng, database=Database(eng, engine=clean_database.engine))
    transport = ASGITransport(app=application)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as eng_client,
        application.router.lifespan_context(application),
    ):
        for nummer in range(3):
            antwort = await _lade_hoch(eng_client, capture_id=f"bild-{nummer}")
            assert antwort.status_code == 201, antwort.text


# ── Heartbeat ───────────────────────────────────────────────────────────────────


def _zustand() -> dict[str, object]:
    return {
        "node_id": "pi-zelt",
        "runtime_version": "0.1.0",
        "uptime_seconds": 4200,
        "last_capture_at": datetime.now(UTC).isoformat(),
        "last_upload_at": None,
        "queued_images": 3,
        "spool_bytes": 2_400_000,
        "camera_connected": True,
        "dropped_images": 0,
        "last_error": None,
    }


async def test_the_heartbeat_marks_the_node_online_and_keeps_the_edge_numbers(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """**Der Online-Zustand geht durch `mark_node_seen`** und nirgends sonst — ein vierter
    Ort, an dem `Node.status` gesetzt wird, wäre die vierte Wahrheit über dieselbe Frage.

    Die Edge-Zahlen liegen in `Node.extra` (`HasMetadata`) und kosten keine Migration: sie
    sind Anzeige, kein Fachdatum.
    """
    antwort = await client.post(
        "/api/v1/ingest/nodes/pi-zelt/heartbeat",
        json=_zustand(),
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    assert antwort.status_code == 202, antwort.text

    node = await committed_session.get(Node, "pi-zelt")
    assert node is not None
    await committed_session.refresh(node)
    assert node.status is NodeStatus.ONLINE
    assert node.extra["edge"]["queued_images"] == 3
    assert node.extra["edge"]["spool_bytes"] == 2_400_000
    assert node.extra["edge"]["camera_connected"] is True
    assert "gemeldet_at" in node.extra["edge"]


async def test_the_runtime_version_does_not_become_a_firmware_version(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """`Node.firmware_version` vergleicht WP-209 mit dem Firmware-Katalog. Eine
    Python-Version dort hiesse, der Oberfläche ein ESP32-Update für einen Raspberry Pi
    anzubieten."""
    await client.post(
        "/api/v1/ingest/nodes/pi-zelt/heartbeat",
        json=_zustand(),
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    node = await committed_session.get(Node, "pi-zelt")
    assert node is not None
    await committed_session.refresh(node)
    assert node.firmware_version is None
    assert node.extra["edge"]["runtime_version"] == "0.1.0"


async def test_ein_esp32_meldet_seine_firmware_version(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Derselbe Endpunkt, zweiter Melder (WP-210).

    **Der Befund, aus dem das entstand** (WP-209, Befund 1): `PublishStatus()` beginnt mit
    `if (!mqtt_client.connected()) return;`. Auf dem HTTPS-Weg ist MQTT nie verbunden — ein
    Node lieferte alle zehn Sekunden Messwerte und stand daneben auf „Firmware noch nicht
    gemeldet". Und ohne Version gibt es keinen Versionsvergleich, also kein OTA.

    **Die Feldnamen sind die des MQTT-Wegs** (`BuildStatusPayload`): die Firmware hat einen
    Erzeuger für ihre Statusmeldung, nur der Transportweg unterscheidet sich. Und die Zahlen
    landen dort, wo `devices/telemetry.py` sie hinschreibt — oben in `extra`, nicht unter
    `edge`. Zwei Formen derselben Meldung sähe die Oberfläche als zwei Geräteklassen.
    """
    antwort = await client.post(
        "/api/v1/ingest/nodes/pi-zelt/heartbeat",
        json={"uptime_s": 84213, "firmware": "0.4.0", "rssi": -61, "free_heap": 142000},
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    assert antwort.status_code == 202, antwort.text

    node = await committed_session.get(Node, "pi-zelt")
    assert node is not None
    await committed_session.refresh(node)
    assert node.status is NodeStatus.ONLINE
    assert node.firmware_version == "0.4.0"
    assert node.extra["rssi"] == -61
    assert node.extra["uptime_s"] == 84213
    assert node.extra["free_heap"] == 142000
    # **Kein `edge`-Zweig für einen ESP32.** Sonst stünde dort ein Zeitstempel und nichts
    # weiter, und in der Übersicht sähe der Node aus wie ein Kamera-Knoten ohne Kamera.
    assert "edge" not in (node.extra or {})


async def test_eine_zu_lange_firmware_version_wird_abgewiesen(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """`Node.firmware_version` ist `String(40)`.

    Ohne Grenze im Schema käme ein längerer Wert erst in der Datenbank an die Wand — aus
    einer Meldung würde ein 500, und der Node wiederholte sie endlos.
    """
    antwort = await client.post(
        "/api/v1/ingest/nodes/pi-zelt/heartbeat",
        json={"firmware": "x" * 41},
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    assert antwort.status_code == 422


async def test_a_heartbeat_for_a_foreign_node_is_refused(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """Der Pfad sagt, über wen gemeldet wird; das Token sagt, wer meldet."""
    antwort = await client.post(
        "/api/v1/ingest/nodes/pi-zelt/heartbeat",
        json=_zustand(),
        headers={"X-Node-Id": "pi-fremd", "X-Node-Token": FREMD_TOKEN},
    )
    assert antwort.status_code == 403


async def test_an_unknown_field_in_the_heartbeat_does_not_break_it(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """**Ein Heartbeat ist eine Meldung, kein Vertrag.** Ein Node mit neuerer Runtime
    schickt irgendwann ein Feld mehr; ein 422 darauf verlöre den Zustand genau des Geräts,
    das voraus ist."""
    zustand = _zustand()
    zustand["cpu_temperature_c"] = 61.5
    antwort = await client.post(
        "/api/v1/ingest/nodes/pi-zelt/heartbeat",
        json=zustand,
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    assert antwort.status_code == 202


# ── Anmeldepflicht ──────────────────────────────────────────────────────────────


@pytest.fixture
async def locked_client(settings: Settings, clean_database: Database) -> AsyncIterator[AsyncClient]:
    """Eine App mit Anmeldepflicht **und** Token-Pflicht — die Cloud-Einstellung."""
    streng = settings.model_copy(update={"require_auth": True, "require_node_token": True})
    application = create_app(streng, database=Database(streng, engine=clean_database.engine))
    transport = ASGITransport(app=application)
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http_client,
        application.router.lifespan_context(application),
    ):
        yield http_client


async def test_an_edge_node_gets_through_a_required_login(
    locked_client: AsyncClient, edge: dict[str, str]
) -> None:
    """**Ein Node hat kein Cookie.** Der Pfad trägt die Kamera-Kennung in der Mitte, und
    `OPEN_ENDPOINTS` konnte bis zu diesem WP nur exakte Zeichenketten — ohne Muster bekäme
    jeder Edge Node in der Cloud 401, an Code, den niemand angefasst hat."""
    antwort = await _lade_hoch(locked_client)
    assert antwort.status_code == 201, antwort.text


async def test_without_a_node_token_the_open_path_stays_closed(
    locked_client: AsyncClient, edge: dict[str, str]
) -> None:
    """**Die Ausnahme gilt nur, wenn auch ein Token mitkommt** (ADR-0022 P0-2). Sonst wäre
    aus einer Ausnahme für Geräte eine Ausnahme für jeden geworden."""
    felder, dateien = _felder()
    antwort = await locked_client.post(
        "/api/v1/ingest/cameras/brio/images", data=felder, files=dateien
    )
    assert antwort.status_code == 401
    assert antwort.json()["message"] == "Nicht angemeldet."


async def test_the_pattern_does_not_open_the_node_management_path(
    locked_client: AsyncClient, edge: dict[str, str]
) -> None:
    """**Das Muster deckt ein Segment, nicht einen Präfix.**

    Genau hier lag der Fehler aus ADR-0022 P0-2: ein zu weites Muster öffnete den Weg,
    auf dem man sich ein gültiges Node-Token ausstellen lässt. Wer das kann, braucht
    danach keine Anmeldung mehr.
    """
    antwort = await locked_client.post(
        "/api/v1/nodes/pi-zelt/token", headers={"X-Node-Token": TOKEN}
    )
    assert antwort.status_code == 401, "der Verwaltungspfad bleibt hinter der Anmeldung"


# ── Der Rueckweg: der Node holt seine Einstellungen (WP-233, ADR-0029) ──────────


async def _konfig(
    client: AsyncClient, *, kamera: str = "brio", token: str = TOKEN, node: str = "pi-zelt"
) -> Response:
    return await client.get(
        f"/api/v1/ingest/cameras/{kamera}/config",
        headers={"X-Node-Id": node, "X-Node-Token": token},
    )


async def test_the_node_reads_the_settings_of_its_own_camera(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Was in der Oberflaeche eingestellt wird, muss der Node abrufen koennen.

    Das ist der ganze Zweck des Pakets: bis dahin landeten `controls` in der Datenbank
    und der Pi las weiter seine oertliche Datei — wer den Fokus verstellte, aenderte
    nichts, und niemand sah warum.
    """
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.controls = {"focus_absolute": 20, "focus_automatic_continuous": 0}
    kamera.controls_night = {"gain": 40}
    kamera.night_skip_enabled = True
    kamera.night_start = time(22, 0)
    kamera.night_end = time(6, 0)
    await committed_session.commit()

    antwort = await _konfig(client)

    assert antwort.status_code == 200
    inhalt = antwort.json()
    assert inhalt["controls"] == {"focus_absolute": 20, "focus_automatic_continuous": 0}
    assert inhalt["controls_night"] == {"gain": 40}
    assert inhalt["night_skip_enabled"] is True
    assert inhalt["night_start"] == "22:00:00"
    assert inhalt["night_end"] == "06:00:00"
    assert inhalt["capture_requested_at"] is None


async def test_a_node_cannot_read_the_settings_of_a_foreign_camera(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """Dieselbe Grenze wie beim Bild-Ingest (§16).

    Eine fremde Kamera zu **lesen** ist harmloser als sie zu bespielen — es waere
    trotzdem eine Auskunft ueber die Anlage eines anderen Kunden.
    """
    antwort = await _konfig(client, token=FREMD_TOKEN, node="pi-fremd")

    assert antwort.status_code == 403
    assert "pi-zelt" not in antwort.text


async def test_settings_need_a_node_token(client: AsyncClient, edge: dict[str, str]) -> None:
    """Ohne Token kein Abruf — der Pfad steht in `OPEN_ENDPOINT_PATTERNS`, das Token nicht."""
    antwort = await client.get("/api/v1/ingest/cameras/brio/config")

    assert antwort.status_code == 401


async def test_a_disabled_camera_still_answers_with_enabled_false(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Stillgelegt heisst: der Node erfaehrt es und hoert auf.

    Mit 403 abzuweisen waere das Gegenteil dessen, was Stilllegen bewirken soll — der
    Node behielte seinen letzten Stand und naehme weiter auf.
    """
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.enabled = False
    await committed_session.commit()

    antwort = await _konfig(client)

    assert antwort.status_code == 200
    assert antwort.json()["enabled"] is False


async def test_capture_now_on_a_remote_camera_asks_instead_of_triggering(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """„Jetzt aufnehmen" an einer Edge-Kamera setzt einen Zeitstempel, statt zu scheitern.

    Vorher warf der Treiber hier einen Fehler — richtig, aber ohne Ausweg: die Kamera am
    Pi liess sich aus der Oberflaeche gar nicht ausloesen. Der Wunsch geht jetzt den Weg,
    den der Node ohnehin nimmt.
    """
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.driver_type = "edge"
    await committed_session.commit()

    ausloesen = await client.post("/api/v1/cameras/brio/capture")
    assert ausloesen.status_code == 200

    antwort = await _konfig(client)
    gewuenscht = antwort.json()["capture_requested_at"]
    assert gewuenscht is not None
    # Mit Zeitzone, sonst kann der Node ihn nicht gegen seinen eigenen Stand halten (§13).
    assert datetime.fromisoformat(gewuenscht).tzinfo is not None


# ── PlantObservation: RGB-Source-Pfad (WP-245/246) ───────────────────────────────
#
# docs/KI_VISION_HARDWAREPLAN.md §6/§7: Brio/Pi und die geplante CamS3 sind zwei
# Transportwege für dieselbe `canopy_rgb`-Quelle. Der Ingest-Endpunkt hier ist bereits
# hardwareunabhängig — er entscheidet über Token → Node → Kamera → Grow, nie über
# `Node.kind`. Geprüft wird deshalb nicht ein neuer Endpunkt, sondern dass zwei
# verschiedene Node-Arten strukturgleiche `canopy_rgb`-Einträge erzeugen.

CAMS3_TOKEN = "cams3-token-geheim-0123456789"


async def test_an_upload_assigns_the_image_to_a_plant_observation(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    antwort = await _lade_hoch(client)
    assert antwort.status_code == 201, antwort.text
    bild_id = antwort.json()["image_id"]

    beobachtung = (
        await committed_session.scalars(
            select(PlantObservation).where(PlantObservation.grow_id == edge["grow_id"])
        )
    ).one()
    assert beobachtung.sources["canopy_rgb"]["ref"] == bild_id


async def test_a_duplicate_upload_does_not_create_a_second_observation(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    erste = await _lade_hoch(client, capture_id="wiederholung")
    assert erste.status_code == 201
    zweite = await _lade_hoch(client, capture_id="wiederholung")
    assert zweite.status_code == 201
    assert zweite.json()["duplicate"] is True

    beobachtungen = (
        await committed_session.scalars(
            select(PlantObservation).where(PlantObservation.grow_id == edge["grow_id"])
        )
    ).all()
    assert len(beobachtungen) == 1


async def test_pi_and_cams3_produce_the_same_shape_of_source_entry(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Zwei Quellenvarianten (WP-246), ein Vertrag.

    `pi-zelt` ist ein `raspberrypi`-Node (Fixture `edge`); hier kommt zusätzlich ein
    `cams3`-Node mit eigener Kamera dazu — derselbe Endpunkt, keine Sonderbehandlung
    nach `Node.kind`. Beide Aufnahmen müssen dieselben Schlüssel im `canopy_rgb`-Eintrag
    tragen, sonst hätte die Auswertung zwei Quellenformate zu kennen.
    """
    committed_session.add(
        Node(
            id="cams3-zelt", name="CamS3 im Zelt", kind="cams3", token_hash=hash_token(CAMS3_TOKEN)
        )
    )
    await committed_session.flush()
    committed_session.add(
        Camera(
            id="cams3-cam",
            name="CamS3",
            grow_id=edge["grow_id"],
            node_id="cams3-zelt",
            driver_type="simulation",
            driver_config={},
        )
    )
    await committed_session.commit()

    pi_antwort = await _lade_hoch(client, capture_id="pi-aufnahme")
    assert pi_antwort.status_code == 201, pi_antwort.text

    cams3_antwort = await _lade_hoch(
        client,
        kamera="cams3-cam",
        token=CAMS3_TOKEN,
        node="cams3-zelt",
        capture_id="cams3-aufnahme",
    )
    assert cams3_antwort.status_code == 201, cams3_antwort.text

    beobachtungen = (
        await committed_session.scalars(
            select(PlantObservation).where(PlantObservation.grow_id == edge["grow_id"])
        )
    ).all()
    assert len(beobachtungen) == 2
    eintraege = [b.sources["canopy_rgb"] for b in beobachtungen]
    assert all(set(eintrag) == {"captured_at", "ref", "quality"} for eintrag in eintraege)
    refs = {eintrag["ref"] for eintrag in eintraege}
    assert refs == {pi_antwort.json()["image_id"], cams3_antwort.json()["image_id"]}


# ── Live-Ansicht: ein Einzelbild pushen (WP-261, ADR-0030) ──────────────────────


async def _live_bild(
    client: AsyncClient, *, kamera: str = "brio", token: str = TOKEN, node: str = "pi-zelt"
) -> Response:
    return await client.post(
        f"/api/v1/ingest/cameras/{kamera}/stream-frame",
        files={"image": ("live.jpg", jpeg(), "image/jpeg")},
        headers={"X-Node-Id": node, "X-Node-Token": token},
    )


async def test_a_stream_frame_is_accepted_and_reaches_the_hub(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    antwort = await _live_bild(client)
    assert antwort.status_code == 204

    transport: Any = client._transport  # noqa: SLF001 — Testinfrastruktur
    context = transport.app.state.context
    assert context.stream_hub.betrachter("brio") == 0, "ohne Betrachter wird nichts aufgehoben"


async def test_a_stream_frame_never_becomes_an_image_row(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Ein Live-Bild hat keine Historie (§26) — anders als `.../images` legt dieser Weg
    nichts in der Bildtabelle ab."""
    antwort = await _live_bild(client)
    assert antwort.status_code == 204

    anzahl = await committed_session.scalar(select(func.count()).select_from(Image))
    assert anzahl == 0


async def test_a_stream_frame_for_a_foreign_camera_is_refused(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """Dieselbe Grenze wie beim Bild-Ingest (§16) — ohne zu verraten, wem die Kamera
    gehört."""
    antwort = await _live_bild(client, token=FREMD_TOKEN, node="pi-fremd")
    assert antwort.status_code == 403
    assert "pi-zelt" not in antwort.text


async def test_a_stream_frame_needs_a_node_token(client: AsyncClient, edge: dict[str, str]) -> None:
    antwort = await client.post(
        "/api/v1/ingest/cameras/brio/stream-frame",
        files={"image": ("live.jpg", jpeg(), "image/jpeg")},
    )
    assert antwort.status_code == 401


async def test_an_edge_node_reaches_stream_frame_through_a_required_login(
    locked_client: AsyncClient, edge: dict[str, str]
) -> None:
    """Dieselbe Ausnahme wie beim Bild-Ingest (`OPEN_ENDPOINT_PATTERNS`) — sonst bekäme
    jeder Node auf einer öffentlichen Instanz 401, bevor `require_node` je greift."""
    antwort = await locked_client.post(
        "/api/v1/ingest/cameras/brio/stream-frame",
        files={"image": ("live.jpg", jpeg(), "image/jpeg")},
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    assert antwort.status_code == 204


async def test_something_that_is_not_an_image_is_refused_as_a_stream_frame(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    antwort = await client.post(
        "/api/v1/ingest/cameras/brio/stream-frame",
        files={"image": ("live.jpg", b"kein-bild", "image/jpeg")},
        headers={"X-Node-Id": "pi-zelt", "X-Node-Token": TOKEN},
    )
    assert antwort.status_code == 422


async def test_the_node_reads_stream_requested_until_from_the_config(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.stream_requested_until = datetime.now(UTC) + timedelta(seconds=60)
    await committed_session.commit()

    antwort = await _konfig(client)

    assert antwort.status_code == 200
    assert antwort.json()["stream_requested_until"] is not None


async def test_an_older_config_without_the_field_answers_null(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    """Additiv: eine Kamera, an der noch nie eine Live-Ansicht angefragt wurde, meldet
    `null`, kein erfundener Zeitpunkt."""
    antwort = await _konfig(client)
    assert antwort.json()["stream_requested_until"] is None


async def test_the_node_reads_a_pending_ptz_command_from_the_config(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Dasselbe additive Muster wie `stream_requested_until` (WP-548): der Node holt den
    zuletzt angeforderten PTZ-Befehl beim naechsten Abruf ab."""
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.ptz_command = {"pan": "left", "speed": 5}
    kamera.ptz_command_requested_at = datetime.now(UTC)
    await committed_session.commit()

    antwort = await _konfig(client)

    assert antwort.status_code == 200
    inhalt = antwort.json()
    assert inhalt["ptz_command"] == {"pan": "left", "speed": 5}
    assert inhalt["ptz_command_requested_at"] is not None


async def test_a_camera_without_a_ptz_request_answers_null(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    antwort = await _konfig(client)
    assert antwort.json()["ptz_command"] is None
    assert antwort.json()["ptz_command_requested_at"] is None


# ── Der Weckruf der Live-Ansicht (WP-450, ADR-0034) ─────────────────────────────


async def _warten(
    client: AsyncClient,
    *,
    kamera: str = "brio",
    bekannt: str | None = None,
    wartezeit: float = 0.0,
    token: str = TOKEN,
    node: str = "pi-zelt",
) -> Response:
    parameter: dict[str, str | float] = {"timeout": wartezeit}
    if bekannt is not None:
        parameter["bekannt"] = bekannt
    return await client.get(
        f"/api/v1/ingest/cameras/{kamera}/stream-wait",
        params=parameter,
        headers={"X-Node-Id": node, "X-Node-Token": token},
    )


async def test_stream_wait_answers_null_when_nobody_watches(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    antwort = await _warten(client)
    assert antwort.status_code == 200
    assert antwort.json() == {"stream_requested_until": None}


async def test_stream_wait_answers_at_once_when_the_value_differs_from_the_known_one(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.stream_requested_until = datetime.now(UTC) + timedelta(seconds=60)
    await committed_session.commit()

    antwort = await asyncio.wait_for(_warten(client, wartezeit=20.0), timeout=5.0)

    assert antwort.status_code == 200
    assert antwort.json()["stream_requested_until"] is not None


async def test_stream_wait_wakes_up_at_once_when_a_viewer_opens_the_view(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Der eigentliche Zweck: der Node wartet, jemand oeffnet die Ansicht, der Node
    erfaehrt es binnen Sekunden statt beim naechsten Abruf nach bis zu 60 s. Geweckt wird
    ueber `StreamHub`, ohne dass die Datenbank in kurzem Takt gefragt wird (WP-451)."""
    transport: Any = client._transport  # noqa: SLF001 — Testinfrastruktur
    hub = transport.app.state.context.stream_hub
    aufgabe = asyncio.create_task(_warten(client, wartezeit=20.0))
    await asyncio.sleep(0.3)
    assert not aufgabe.done(), "ohne Anfrage bleibt die Antwort offen"

    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.stream_requested_until = datetime.now(UTC) + timedelta(seconds=90)
    await committed_session.commit()
    hub.anfrage_melden("brio")

    antwort = await asyncio.wait_for(aufgabe, timeout=1.5)
    assert antwort.json()["stream_requested_until"] is not None


async def test_a_waiting_node_does_not_hold_a_database_connection(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Der Pool hat nur wenige Verbindungen; eine wartende Kamera darf keine davon
    festhalten (WP-451). Die Testsitzung selbst gibt ihre Verbindung vorher frei."""
    await committed_session.rollback()

    async def _wenigste() -> int:
        """Verbindungen, die in einer offenen Transaktion stehen, ohne zu arbeiten — genau
        das, was eine wartende Anfrage mit gehaltener Sitzung erzeugte. Die
        Hintergrunddienste der App tun das nur kurz; eine wartende Anfrage dauerhaft, darum
        zaehlt das Minimum ueber mehrere Proben. (Die Test-Engine hat keinen Pool, dessen
        Zaehler man lesen koennte — darum Postgres selbst.)"""
        proben = []
        for _ in range(10):
            zeile = await committed_session.execute(
                text(
                    "select count(*) from pg_stat_activity where datname = current_database() "
                    "and state = 'idle in transaction' and pid <> pg_backend_pid()"
                )
            )
            proben.append(int(zeile.scalar_one()))
            await committed_session.rollback()
            await asyncio.sleep(0.1)
        return min(proben)

    vorher = await _wenigste()
    aufgabe = asyncio.create_task(_warten(client, wartezeit=20.0))
    await asyncio.sleep(1.5)  # bis die Anfrage sicher im Wartezustand steht
    waehrend = await _wenigste()
    aufgabe.cancel()

    assert waehrend <= vorher, "eine wartende Anfrage haelt eine Datenbankverbindung offen"


async def test_stream_wait_picks_up_a_change_without_a_wake_up_within_the_recheck(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    """Das Netz unter dem Wecken: ein anderer Prozess hat die Ansicht geoeffnet und weiss
    nichts vom Speicher dieses Prozesses — die Nachpruefung findet es trotzdem."""
    aufgabe = asyncio.create_task(_warten(client, wartezeit=20.0))
    await asyncio.sleep(0.3)
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    kamera.stream_requested_until = datetime.now(UTC) + timedelta(seconds=90)
    await committed_session.commit()

    antwort = await asyncio.wait_for(aufgabe, timeout=8.0)
    assert antwort.json()["stream_requested_until"] is not None


async def test_stream_wait_stays_quiet_while_the_known_value_is_current(
    client: AsyncClient, edge: dict[str, str], committed_session: AsyncSession
) -> None:
    kamera = await committed_session.get(Camera, "brio")
    assert kamera is not None
    bis = datetime.now(UTC) + timedelta(seconds=60)
    kamera.stream_requested_until = bis
    await committed_session.commit()

    aufgabe = asyncio.create_task(_warten(client, bekannt=bis.isoformat(), wartezeit=20.0))
    await asyncio.sleep(0.3)
    assert not aufgabe.done(), "ein bekannter Stand ist keine Neuigkeit"
    aufgabe.cancel()


async def test_stream_wait_for_a_foreign_camera_is_refused(
    client: AsyncClient, edge: dict[str, str]
) -> None:
    antwort = await _warten(client, node="anderer")
    assert antwort.status_code in (401, 403)


async def test_stream_wait_needs_a_node_token(client: AsyncClient, edge: dict[str, str]) -> None:
    antwort = await _warten(client, token="falsch")
    assert antwort.status_code in (401, 403)


async def test_an_edge_node_reaches_stream_wait_through_a_required_login(
    locked_client: AsyncClient, edge: dict[str, str]
) -> None:
    antwort = await _warten(locked_client)
    assert antwort.status_code == 200
