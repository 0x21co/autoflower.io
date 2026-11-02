"""Bild-Endpunkte (Spec §26, ADR-0009, WP-028a).

Die Ablage selbst steht in `test_media_storage.py`. Hier geht es um das, was nur an den
Endpunkten sichtbar wird: dass ein abgelehntes Bild einen Grund nennt, dass eine Zeile
ohne Datei ein **410** ist und nicht ein 404, und dass die Waisensuche das Problem
benennt statt es zu bestreiten.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from core.config import Settings
from media.storage import ImageStore
from tests.test_media_storage import png


@pytest.fixture
async def grow(client: AsyncClient) -> dict[str, Any]:
    response = await client.post("/api/v1/grows", json={"name": "Bilder"})
    body: dict[str, Any] = response.json()
    return body


async def upload(
    client: AsyncClient, grow_id: str, data: bytes = b"", name: str = "bild.png", **fields: str
) -> Any:
    return await client.post(
        "/api/v1/images",
        data={"grow_id": grow_id, **fields},
        files={"file": (name, data or png(64, 48), "image/png")},
    )


# ── Ablegen ───────────────────────────────────────────────────────────────────


async def test_a_picture_can_be_stored(client: AsyncClient, grow: dict[str, Any]) -> None:
    response = await upload(client, grow["id"], caption="Canopy von oben")
    assert response.status_code == 201
    body = response.json()
    assert body["image_format"] == "png"
    assert (body["width"], body["height"]) == (64, 48)
    assert body["kind"] == "manual"
    assert body["caption"] == "Canopy von oben"


async def test_the_response_does_not_leak_the_path(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Der Pfad ist eine Angelegenheit der Ablage.

    Wer ihn nach draussen gibt, lädt dazu ein, ihn irgendwo zusammenzusetzen — und dann
    gibt es zwei Wahrheiten darüber, wo ein Bild liegt (ADR-0009).
    """
    body = (await upload(client, grow["id"])).json()
    assert "path" not in body


async def test_the_filename_becomes_a_caption_never_a_path(
    client: AsyncClient, grow: dict[str, Any], settings: Settings
) -> None:
    """**Ein mitgeschickter Name ist ein Pfad-Ausbruch mit Ansage.**

    Er landet höchstens als Beschriftung; die Datei heisst nach ihrer ID. Geprüft wird
    das an der Ablage selbst: unter dem Medien-Verzeichnis darf keine Datei mit dem
    gesendeten Namen liegen, und ausserhalb erst recht keine.
    """
    body = (await upload(client, grow["id"], name="../../etc/boes.png")).json()
    assert body["caption"] == "../../etc/boes.png"

    files = ImageStore(settings).stored_files()
    assert len(files) == 1
    stored = next(iter(files))
    assert stored.endswith(f"{body['id']}.png"), "die Datei heisst nach ihrer ID"
    assert "boes" not in stored
    assert "etc" not in stored


async def test_a_text_file_is_refused_with_a_reason(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    response = await upload(client, grow["id"], data=b"kein Bild, heisst aber so")
    assert response.status_code == 422
    assert "Inhalt" in response.json()["detail"]


async def test_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await upload(client, "gibt-es-nicht")).status_code == 404


async def test_an_unknown_event_is_404(client: AsyncClient, grow: dict[str, Any]) -> None:
    response = await upload(client, grow["id"], event_id="gibt-es-nicht")
    assert response.status_code == 404


async def test_nothing_is_left_behind_when_the_row_fails(
    client: AsyncClient, grow: dict[str, Any], settings: Settings
) -> None:
    """**Erst die Datei, dann die Zeile** — und scheitert die Zeile, wird die Datei
    zurückgenommen (ADR-0009). Sonst wächst mit jedem abgelehnten Versuch das Volume.

    Hier geprüft am abgelehnten Ereignis-Bezug: die Ablehnung passiert vor dem
    Schreiben, es darf also gar keine Datei entstehen.
    """
    await upload(client, grow["id"], event_id="gibt-es-nicht")
    assert ImageStore(settings).stored_files() == set()


# ── Auflisten ─────────────────────────────────────────────────────────────────


async def test_the_list_reads_the_database_and_filters(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    await upload(client, grow["id"], kind="manual")
    await upload(client, grow["id"], kind="reference")

    alle = (await client.get(f"/api/v1/images?grow_id={grow['id']}")).json()
    assert len(alle) == 2
    nur = (await client.get(f"/api/v1/images?grow_id={grow['id']}&kind=reference")).json()
    assert [item["kind"] for item in nur] == ["reference"]


async def test_a_picture_belongs_to_an_event_and_shows_up_in_the_timeline(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Spec §25, §26: die Timeline zeigt, dass es zu einer Notiz ein Bild gibt.

    Nur die IDs — eine Liste, die Bilddaten mitschickt, ist auf einer Box in
    Raspberry-Pi-Klasse unbenutzbar (ADR-0001).
    """
    event = (
        await client.post(
            "/api/v1/events",
            json={"grow_id": grow["id"], "type": "note", "title": "Blätter hängen"},
        )
    ).json()
    image = (await upload(client, grow["id"], event_id=event["id"])).json()

    timeline = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()
    assert timeline[0]["image_ids"] == [image["id"]]


async def test_a_picture_survives_the_deletion_of_its_event(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """`SET NULL`, nicht `CASCADE`: ein Foto ist eine Aufnahme der Wirklichkeit und
    hängt nicht davon ab, dass die Notiz dazu noch existiert."""
    event = (
        await client.post("/api/v1/events", json={"grow_id": grow["id"], "type": "note"})
    ).json()
    image = (await upload(client, grow["id"], event_id=event["id"])).json()

    assert (await client.delete(f"/api/v1/events/{event['id']}")).status_code == 204
    body = (await client.get(f"/api/v1/images/{image['id']}")).json()
    assert body["event_id"] is None


# ── Ausliefern ────────────────────────────────────────────────────────────────


async def test_the_file_comes_back_unchanged(client: AsyncClient, grow: dict[str, Any]) -> None:
    image = (await upload(client, grow["id"])).json()
    response = await client.get(f"/api/v1/images/{image['id']}/file")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content == png(64, 48)


async def test_a_missing_file_is_410_not_404(
    client: AsyncClient, grow: dict[str, Any], settings: Settings
) -> None:
    """**Der Unterschied ist die ganze Aussage.** 404 hiesse „dieses Bild gab es nie" —
    eine Falschaussage, die den Fehler versteckt. 410 sagt, dass etwas verloren ist.
    """
    image = (await upload(client, grow["id"])).json()
    store = ImageStore(settings)
    for relative in store.stored_files():
        (store.root / relative).unlink()

    response = await client.get(f"/api/v1/images/{image['id']}/file")
    assert response.status_code == 410
    assert "orphans" in response.json()["detail"]


async def test_an_unknown_picture_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/images/gibt-es-nicht/file")).status_code == 404


async def test_image_ai_analysis_endpoint_is_removed(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    image = (await upload(client, grow["id"])).json()
    response = await client.post(f"/api/v1/images/{image['id']}/observations")
    assert response.status_code == 404


# ── Waisen ────────────────────────────────────────────────────────────────────


async def test_orphans_names_both_directions(
    client: AsyncClient, grow: dict[str, Any], settings: Settings
) -> None:
    """Der Endpunkt ist der bezahlte Preis der Ablage-Entscheidung (ADR-0009).

    Beide Richtungen, weil sie verschieden schwer sind: eine Datei ohne Zeile ist Müll,
    eine Zeile ohne Datei ist ein kaputtes Bild.
    """
    kaputt = (await upload(client, grow["id"])).json()
    store = ImageStore(settings)
    for relative in store.stored_files():
        (store.root / relative).unlink()
    (store.root / "2026" / "01" / "01").mkdir(parents=True, exist_ok=True)
    (store.root / "2026" / "01" / "01" / "fremd.jpeg").write_bytes(b"x")

    body = (await client.get("/api/v1/images/orphans")).json()
    assert body["zeilen_ohne_datei"] == [kaputt["id"]]
    assert body["dateien_ohne_zeile"] == ["2026/01/01/fremd.jpeg"]
    assert body["in_ordnung"] is False


async def test_orphans_on_a_fresh_installation_is_in_order(client: AsyncClient) -> None:
    """Ein frischer Clone hat kein Medien-Verzeichnis. Der erste Aufruf nach der
    Installation darf kein Fehler sein."""
    body = (await client.get("/api/v1/images/orphans")).json()
    assert body == {
        "bilder": 0,
        "dateien": 0,
        "zeilen_ohne_datei": [],
        "dateien_ohne_zeile": [],
        "in_ordnung": True,
    }


# ── Löschen ──────────────────────────────────────────────────────────────────


async def test_deleting_a_picture_removes_row_and_file(
    client: AsyncClient, grow: dict[str, Any], settings: Settings
) -> None:
    image = (await upload(client, grow["id"])).json()
    assert (await client.delete(f"/api/v1/images/{image['id']}")).status_code == 204
    assert (await client.get(f"/api/v1/images/{image['id']}")).status_code == 404
    assert ImageStore(settings).stored_files() == set(), "keine Waise zurueckgelassen"


async def test_deleting_a_grow_with_pictures_names_them(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Bilder sind Historie (§41) und in Gigabyte gerechnet der größte Teil davon.

    Sie in der Prüfung aus WP-043 nicht zu zählen hiesse, dass „Grow löschen" still
    90 Tage Aufnahmen mitnimmt.
    """
    await upload(client, grow["id"])
    response = await client.delete(f"/api/v1/grows/{grow['id']}")
    assert response.status_code == 409
    assert "1 Bilder" in response.json()["detail"]
