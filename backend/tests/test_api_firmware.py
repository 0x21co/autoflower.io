"""Firmware-Release-Endpunkte (Spec §59, WP-039a, WP-166b1).

Was hier **nicht** getestet wird: dass ein Update tatsächlich ausgerollt wird — das gibt es
noch nicht (WP-039b). Getestet wird, dass der Katalog `Node.available_firmware` wahr macht,
und dass eine offensichtlich falsche Datei nicht durchgeht.

**Der zweite Teil ist seit WP-166b1 der wichtigere.** Ein Release trägt jetzt zwei Bilder,
beide `.bin`, beide mit demselben Magic-Byte: das OTA-Image für einen laufenden Node und das
Factory-Image für ein leeres Board. Sie zu verwechseln ist die naheliegende Handbewegung,
und beide Richtungen enden in einem Board, das nicht mehr startet. Die Tests unten prüfen
darum vor allem, dass die Verwechslung **auffällt**, und zwar mit einer Meldung, die sagt,
welche der beiden Dateien gemeint war.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

ESP32_MAGIC = bytes([0xE9]) + b"\x00" * 63  # gültiges Bootloader-Magic-Byte + Füllbytes


async def upload(
    client: AsyncClient,
    *,
    target: str = "esp32",
    version: str = "1.5.0",
    notes: str | None = None,
    data: bytes = ESP32_MAGIC,
    filename: str = "firmware.bin",
) -> Any:
    fields: dict[str, str] = {"target": target, "version": version}
    if notes is not None:
        fields["notes"] = notes
    return await client.post(
        "/api/v1/firmware/releases",
        data=fields,
        files={"file": (filename, data, "application/octet-stream")},
    )


async def test_a_release_can_be_registered(client: AsyncClient) -> None:
    response = await upload(client)
    assert response.status_code == 201
    body = response.json()
    assert body["target"] == "esp32"
    assert body["version"] == "1.5.0"
    assert body["size_bytes"] == len(ESP32_MAGIC)
    assert len(body["checksum_sha256"]) == 64


async def test_registered_releases_are_listed(client: AsyncClient) -> None:
    await upload(client, version="1.5.0")
    await upload(client, version="1.6.0")
    response = await client.get("/api/v1/firmware/releases")
    versions = [release["version"] for release in response.json()]
    assert versions == ["1.5.0", "1.6.0"]


async def test_the_list_can_be_filtered_by_target(client: AsyncClient) -> None:
    await upload(client, target="esp32", version="1.5.0")
    await upload(client, target="other-board", version="0.9.0", data=b"\x00" * 64)
    response = await client.get("/api/v1/firmware/releases", params={"target": "esp32"})
    assert [release["target"] for release in response.json()] == ["esp32"]


async def test_a_non_numeric_version_is_refused_with_reason(client: AsyncClient) -> None:
    response = await upload(client, version="1.5.0-beta")
    assert response.status_code == 422
    assert "numerisch" in response.json()["detail"]


async def test_wrong_magic_byte_is_refused_for_esp32(client: AsyncClient) -> None:
    response = await upload(client, data=b"\x00" * 64)
    assert response.status_code == 422
    assert "0xE9" in response.json()["detail"]


async def test_a_non_esp32_target_skips_the_magic_byte_check(client: AsyncClient) -> None:
    # Ein anderer Node-Typ hat ein anderes Binärformat — die Prüfung gilt nur für esp32.
    response = await upload(client, target="other-board", data=b"\x00" * 64)
    assert response.status_code == 201


async def test_an_empty_file_is_refused(client: AsyncClient) -> None:
    response = await upload(client, data=b"")
    assert response.status_code == 422


async def test_duplicate_target_and_version_is_a_conflict(client: AsyncClient) -> None:
    await upload(client, version="1.5.0")
    response = await upload(client, version="1.5.0")
    assert response.status_code == 409


async def test_a_release_can_be_removed(client: AsyncClient) -> None:
    release = (await upload(client)).json()
    response = await client.delete(f"/api/v1/firmware/releases/{release['id']}")
    assert response.status_code == 204
    assert (await client.get("/api/v1/firmware/releases")).json() == []


async def test_removing_an_unknown_release_is_404(client: AsyncClient) -> None:
    assert (await client.delete("/api/v1/firmware/releases/nirgendwo")).status_code == 404


# ── Zusammenspiel mit /nodes ─────────────────────────────────────────────────────────────


@pytest.fixture
async def node_on_old_firmware(committed_session: AsyncSession) -> None:
    from devices.models import Node

    committed_session.add(Node(id="node-zelt-a", name="Zelt A", firmware_version="1.4.3"))
    await committed_session.commit()


async def test_a_newer_release_shows_up_as_available_on_the_node(
    client: AsyncClient, node_on_old_firmware: None
) -> None:
    await upload(client, version="1.5.0")
    body = (await client.get("/api/v1/nodes/node-zelt-a")).json()
    assert body["firmware_version"] == "1.4.3"
    assert body["available_firmware"] == "1.5.0"


async def test_an_older_release_does_not_show_up_as_available(
    client: AsyncClient, node_on_old_firmware: None
) -> None:
    await upload(client, version="1.0.0")
    body = (await client.get("/api/v1/nodes/node-zelt-a")).json()
    assert body["available_firmware"] is None


@pytest.fixture
async def node_without_firmware_report(committed_session: AsyncSession) -> None:
    from devices.models import Node

    committed_session.add(Node(id="node-nie-gemeldet", name="Frisch entdeckt"))
    await committed_session.commit()


async def test_a_node_that_never_reported_has_no_available_update(
    client: AsyncClient, node_without_firmware_report: None
) -> None:
    # Ohne firmware_version gibt es nichts, wogegen ein Release verglichen werden könnte —
    # kein Vergleich, keine Vermutung.
    await upload(client, version="1.5.0")
    body = (await client.get("/api/v1/nodes/node-nie-gemeldet")).json()
    assert body["firmware_version"] is None
    assert body["available_firmware"] is None


# ── Factory-Image (WP-166b1) ─────────────────────────────────────────────────────────────
#
# Der Aufbau ist am 2026-09-05 an einem echten `esptool merge-bin --target-offset 0x0`
# nachgemessen (Kommentar in `api/v1/firmware.py`): Füllbytes, Bootloader bei 0x1000,
# Partitionstabelle bei 0x8000, Anwendung bei 0x10000.

FACTORY_SIZE = 0x11000


def factory_image(
    *, bootloader: bool = True, partitions: bool = True, app: bool = True, size: int = FACTORY_SIZE
) -> bytes:
    """Ein Factory-Image, bei dem sich einzelne Marken gezielt weglassen lassen."""
    buffer = bytearray(b"\xff" * size)
    if bootloader and size > 0x1000:
        buffer[0x1000] = 0xE9
    if partitions and size > 0x8002:
        buffer[0x8000:0x8002] = b"\xaa\x50"
    if app and size > 0x10000:
        buffer[0x10000] = 0xE9
    return bytes(buffer)


async def upload_with_factory(
    client: AsyncClient,
    *,
    target: str = "esp32",
    version: str = "1.5.0",
    data: bytes = ESP32_MAGIC,
    factory: bytes | None = None,
) -> Any:
    files: dict[str, Any] = {"file": ("firmware.bin", data, "application/octet-stream")}
    if factory is not None:
        files["factory_file"] = ("factory.bin", factory, "application/octet-stream")
    return await client.post(
        "/api/v1/firmware/releases",
        data={"target": target, "version": version},
        files=files,
    )


async def test_a_release_without_factory_image_says_so(client: AsyncClient) -> None:
    # Ein gültiges Update-Release — es taugt nur nicht zur Erstinbetriebnahme, und die
    # Oberfläche muss das sagen können, bevor jemand ein Kabel ansteckt.
    body = (await upload(client)).json()
    assert body["has_factory_image"] is False
    assert body["factory_size_bytes"] is None
    assert body["factory_checksum_sha256"] is None


async def test_a_factory_image_can_be_registered_with_the_release(client: AsyncClient) -> None:
    image = factory_image()
    body = (await upload_with_factory(client, factory=image)).json()
    assert body["has_factory_image"] is True
    assert body["factory_size_bytes"] == len(image)
    assert len(body["factory_checksum_sha256"]) == 64


async def test_a_factory_image_can_be_added_later(client: AsyncClient) -> None:
    # Es entsteht später als das Release (esptool merge-bin). Wer nachträgt, soll das
    # Release nicht löschen und neu anlegen müssen — dabei fiele die Signatur des
    # OTA-Images mit weg.
    release = (await upload(client)).json()
    response = await client.put(
        f"/api/v1/firmware/releases/{release['id']}/factory",
        files={"file": ("factory.bin", factory_image(), "application/octet-stream")},
    )
    assert response.status_code == 200
    assert response.json()["has_factory_image"] is True


async def test_the_factory_image_comes_back_unchanged(client: AsyncClient) -> None:
    image = factory_image()
    release = (await upload_with_factory(client, factory=image)).json()
    response = await client.get(f"/api/v1/firmware/releases/{release['id']}/factory")
    assert response.status_code == 200
    assert response.content == image


async def test_downloading_a_missing_factory_image_says_what_it_means(
    client: AsyncClient,
) -> None:
    release = (await upload(client)).json()
    response = await client.get(f"/api/v1/firmware/releases/{release['id']}/factory")
    assert response.status_code == 404
    # Nicht „nicht gefunden", sondern: dieses Release taugt für ein Update, nicht für ein
    # leeres Board.
    assert "Erstinbetriebnahme" in response.json()["detail"]


async def test_the_ota_image_as_factory_image_is_refused(client: AsyncClient) -> None:
    # Der wahrscheinliche Griff daneben. Ein Anwendungs-Image an Offset 0 geschrieben
    # überschreibt die Stelle, an der ein Bootloader stehen muss — das Board läuft danach
    # nicht mehr an, und es ist ein leeres, frisch ausgepacktes Board: niemand hätte einen
    # Anhaltspunkt, dass es je funktioniert hat.
    response = await upload_with_factory(client, factory=ESP32_MAGIC)
    assert response.status_code == 422
    assert "firmware.bin" in response.json()["detail"]


async def test_the_factory_image_as_ota_image_is_refused(client: AsyncClient) -> None:
    # Die Gegenrichtung, und sie ist genauso teuer: der Node nähme es an, flashte es und
    # startete danach nicht mehr.
    response = await upload_with_factory(client, data=factory_image())
    assert response.status_code == 422
    assert "Factory-Image" in response.json()["detail"]


async def test_a_factory_image_without_partition_table_is_refused(client: AsyncClient) -> None:
    response = await upload_with_factory(client, factory=factory_image(partitions=False))
    assert response.status_code == 422
    assert "0x8000" in response.json()["detail"]


async def test_a_factory_image_without_application_is_refused(client: AsyncClient) -> None:
    response = await upload_with_factory(client, factory=factory_image(app=False))
    assert response.status_code == 422
    assert "0x10000" in response.json()["detail"]


async def test_a_factory_image_without_bootloader_is_refused(client: AsyncClient) -> None:
    response = await upload_with_factory(client, factory=factory_image(bootloader=False))
    assert response.status_code == 422
    assert "Bootloader" in response.json()["detail"]


async def test_a_non_esp32_target_skips_the_factory_check(client: AsyncClient) -> None:
    # Wie beim OTA-Image: für ein unbekanntes Ziel wird die Prüfung übersprungen, nicht
    # geraten (Spec §9, hardware-agnostisch).
    response = await upload_with_factory(
        client, target="other-board", data=b"\x00" * 64, factory=b"\x00" * 64
    )
    assert response.status_code == 201
    assert response.json()["has_factory_image"] is True


async def test_the_second_build_target_is_a_release_of_its_own(client: AsyncClient) -> None:
    # Zwei Ziele, zwei Images je Version (`platformio.ini`: esp32dev und m5stack-atom).
    # Dass beide dieselbe Versionsnummer tragen, ist kein Konflikt — der Konflikt wäre
    # dasselbe Ziel zweimal.
    for board in ("esp32dev", "m5stack-atom"):
        response = await upload_with_factory(client, target=board, factory=factory_image())
        assert response.status_code == 201
    releases = (await client.get("/api/v1/firmware/releases")).json()
    assert sorted(release["target"] for release in releases) == ["esp32dev", "m5stack-atom"]


async def test_the_magic_byte_check_also_applies_to_the_new_targets(client: AsyncClient) -> None:
    # **Die Prüfung hing vorher an `target == "esp32"`.** Mit den beiden Build-Zielen aus
    # WP-166b1 wäre sie damit stillschweigend ausgefallen — genau dort, wo sie neu gebraucht
    # wird.
    response = await upload_with_factory(client, target="m5stack-atom", data=b"\x00" * 64)
    assert response.status_code == 422
    assert "0xE9" in response.json()["detail"]


async def test_uploading_a_factory_image_to_an_unknown_release_is_404(
    client: AsyncClient,
) -> None:
    response = await client.put(
        "/api/v1/firmware/releases/nirgendwo/factory",
        files={"file": ("factory.bin", factory_image(), "application/octet-stream")},
    )
    assert response.status_code == 404
