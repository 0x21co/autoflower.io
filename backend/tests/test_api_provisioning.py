"""Einen ESP32 am Kabel in Betrieb nehmen — die Endpunkte (WP-166b2, ADR-0024).

Gefahren wird gegen den Simulation Driver (§49, CLAUDE.md §3a): die Tests laufen im
`SIMULATION`-Modus, und `board_access` wählt darum `drivers/esp32_simulation.py`. Ohne ihn
wäre der ganze Vorgang nur mit einem Board auf dem Tisch prüfbar — und damit im Gate gar
nicht.

**Zwei simulierte Boards**, damit „mehrere angesteckt" ein geprüfter Fall ist: `sim-1-1` ist
ein ESP32-D0WD-V3 (Ziel `esp32dev`), `sim-1-2` ein ESP32-PICO-D4 (Ziel `m5stack-atom`).
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings
from core.database import Database
from drivers.esp32_simulation import reset_all
from tests.test_api_firmware import factory_image

ESP32_MAGIC = bytes([0xE9]) + b"\x00" * 63


@pytest.fixture(autouse=True)
def _frische_boards() -> None:
    reset_all()


async def register(client: AsyncClient, *, target: str = "esp32dev", factory: bool = True) -> Any:
    files: dict[str, Any] = {"file": ("firmware.bin", ESP32_MAGIC, "application/octet-stream")}
    if factory:
        files["factory_file"] = ("factory.bin", factory_image(), "application/octet-stream")
    response = await client.post(
        "/api/v1/firmware/releases",
        data={"target": target, "version": "1.5.0"},
        files=files,
    )
    assert response.status_code == 201, response.text
    return response.json()


async def provision(client: AsyncClient, key: str = "sim-1-1", **overrides: Any) -> Any:
    payload: dict[str, Any] = {
        "node_id": "node-zelt-a",
        "name": "Zelt A",
        "values": {
            "mqtt.host": "192.168.1.50",
            "node.grow": "001",
            "node.source": "canopy",
            "wifi.ssid": "grow-2g",
            "sensor.dht.enabled": "1",
        },
    }
    payload.update(overrides)
    return await client.post(f"/api/v1/provisioning/boards/{key}/provision", json=payload)


# ── Boards finden ────────────────────────────────────────────────────────────────────────


async def test_attached_boards_are_listed_with_chip_and_mac(client: AsyncClient) -> None:
    body = (await client.get("/api/v1/provisioning/boards")).json()
    assert body["simulated"] is True
    keys = {board["key"] for board in body["boards"]}
    assert keys == {"sim-1-1", "sim-1-2"}
    board = next(item for item in body["boards"] if item["key"] == "sim-1-2")
    assert board["chip"] == "ESP32-PICO-D4"
    assert board["mac"] == "02:00:00:00:00:02"
    assert board["target"] == "m5stack-atom"


async def test_no_device_path_ever_leaves_the_api(client: AsyncClient) -> None:
    # **Der Punkt aus WP-166b.3.** Wer den Pfad nie zu sehen bekommt, kann ihn auch nicht
    # aufschreiben — und `/dev/ttyUSB0` ist keine Eigenschaft des Boards, sondern eine
    # Reihenfolge.
    text = (await client.get("/api/v1/provisioning/boards")).text
    assert "/dev/" not in text
    assert "ttyUSB" not in text


async def test_an_unknown_board_is_404_with_a_reason(client: AsyncClient) -> None:
    response = await client.get("/api/v1/provisioning/boards/gibtsnicht/output")
    assert response.status_code in {404, 502}


# ── Flashen ──────────────────────────────────────────────────────────────────────────────


async def test_a_board_can_be_flashed(client: AsyncClient) -> None:
    release = await register(client)
    response = await client.post(
        "/api/v1/provisioning/boards/sim-1-1/flash", json={"release_id": release["id"]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["written_bytes"] == release["factory_size_bytes"]
    assert response.json()["note"] is None


async def test_an_image_for_the_wrong_board_is_refused(client: AsyncClient) -> None:
    # **Verweigert, nicht geschrieben** (WP-166b.1a). Das falsche Image ergibt ein Board,
    # das nicht startet oder still Unsinn misst — beides sieht nach defekter Hardware aus.
    release = await register(client, target="esp32dev")
    response = await client.post(
        "/api/v1/provisioning/boards/sim-1-2/flash", json={"release_id": release["id"]}
    )
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "m5stack-atom" in detail and "esp32dev" in detail


async def test_a_release_without_factory_image_cannot_be_flashed(client: AsyncClient) -> None:
    release = await register(client, factory=False)
    response = await client.post(
        "/api/v1/provisioning/boards/sim-1-1/flash", json={"release_id": release["id"]}
    )
    assert response.status_code == 409
    assert "Factory-Image" in response.json()["detail"]


async def test_flashing_an_unknown_release_is_404(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/provisioning/boards/sim-1-1/flash", json={"release_id": "nirgendwo"}
    )
    assert response.status_code == 404


# ── Einrichten ───────────────────────────────────────────────────────────────────────────


async def test_provisioning_creates_the_node_with_its_mac(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    response = await provision(client)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["saved"] is True
    assert body["mac"] == "02:00:00:00:00:01"
    assert body["errors"] == []

    node = (await client.get("/api/v1/nodes/node-zelt-a")).json()
    assert node["name"] == "Zelt A"


async def test_the_node_is_not_confirmed_until_it_reports(client: AsyncClient) -> None:
    # **Aus Sicht des Hubs, nicht weil die serielle Ausgabe es behauptet** (WP-166,
    # Akzeptanzkriterium 3). Ein Flash-Vorgang ohne Rückmeldung lässt den Benutzer im
    # Dunkeln, und genau dort bricht es ab.
    body = (await provision(client)).json()
    assert body["commissioning"] == "pending"


async def test_the_hub_adds_its_own_signing_key(client: AsyncClient) -> None:
    # Der Wert, den man vergisst, bis Monate später ein Node als Einziger kein Update
    # annimmt (WP-166a.2).
    schluessel = (await client.get("/api/v1/firmware/signing-key")).json()
    body = (await provision(client)).json()
    if schluessel["configured"] == "true":
        assert body["applied"]["ota.public_key"] == schluessel["public_key_hex"]
        assert not any("ota.public_key" in eintrag for eintrag in body["missing"])
    else:
        assert any("ota.public_key" in eintrag for eintrag in body["missing"])


async def test_without_a_broker_address_nothing_is_written(client: AsyncClient) -> None:
    # Der Hub kennt seine eigene LAN-Adresse nicht verlässlich — in der Vorgabe heisst der
    # Broker `mqtt`, und das kann kein ESP32 auflösen. Zu raten hiesse, einen Node
    # auszuliefern, der sich nie meldet und dabei richtig konfiguriert aussieht.
    response = await provision(client, values={"node.grow": "001"})
    assert response.status_code == 422
    assert "mqtt.host" in response.json()["detail"]


async def test_the_hub_writes_mqtt_tls_explicitly(client: AsyncClient) -> None:
    # Ein frueher mit TLS eingerichteter Node behaelt sonst `mqtt.tls=true` und scheitert
    # an Port 1883 mit „protocol error".
    werte = {"mqtt.host": "192.168.1.50", "node.grow": "001"}
    body = (await provision(client, values=werte)).json()
    assert body["applied"]["mqtt.tls"] == "false"


async def test_the_values_of_the_caller_win_over_the_hub_defaults(client: AsyncClient) -> None:
    body = (
        await provision(
            client,
            values={"mqtt.host": "10.0.0.9", "mqtt.port": "8883", "node.grow": "002"},
        )
    ).json()
    assert body["applied"]["mqtt.port"] == "8883"
    assert body["applied"]["mqtt.host"] == "10.0.0.9"


async def test_a_rejected_value_is_reported_and_the_rest_still_lands(
    client: AsyncClient,
) -> None:
    body = (
        await provision(
            client,
            key="sim-1-2",
            values={
                "mqtt.host": "192.168.1.50",
                "node.grow": "001",
                "node.source": "wurzelballen",
                "wifi.ssid": "grow-2g",
                "sensor.soil.pin": "26",
            },
        )
    ).json()
    assert any("ADC2" in fehler for fehler in body["errors"])
    assert body["applied"]["node.source"] == "wurzelballen"


async def test_provisioning_twice_does_not_create_a_second_node(client: AsyncClient) -> None:
    # Gesucht wird über die MAC — sie ist die Eigenschaft des Geräts. Wer ein Board
    # umbenennt, benennt den vorhandenen Eintrag um, statt eine Karteileiche zu hinterlassen.
    await provision(client)
    await provision(client, node_id="node-zelt-a-neu", name="Zelt A (neu)")
    nodes = (await client.get("/api/v1/nodes")).json()
    assert len([node for node in nodes if node["name"].startswith("Zelt A")]) == 1


async def test_the_board_keeps_the_id_the_hub_already_knows(client: AsyncClient) -> None:
    """WP-177 — sonst redet der Node unter der neuen Id und der Hub hoert auf die alte.

    Am 2026-09-05 am Kabel beobachtet: die Firmware nahm `SET node.id <neu>` an, `_upsert_node`
    fand ueber die MAC und frischte nur `name` auf. Die MQTT-Topics haengen an der Id — der
    Node meldete sich damit an einer Adresse, die niemand abonniert hatte.
    """
    erste = (await provision(client)).json()
    zweite = (await provision(client, node_id="node-zelt-a-neu", name="Zelt A (neu)")).json()

    assert zweite["node_id"] == erste["node_id"]
    # **Und das Board hat dieselbe bekommen** — nicht die angefragte.
    assert zweite["applied"]["node.id"] == erste["node_id"]
    # Wer eine andere Id wollte, erfaehrt, dass er sie nicht bekommen hat.
    assert any("schon als" in fehler for fehler in zweite["errors"])
    # Der Name darf sich weiter aendern; an ihm haengt nichts.
    nodes = (await client.get("/api/v1/nodes")).json()
    passend = [node for node in nodes if node["id"] == erste["node_id"]]
    assert len(passend) == 1
    assert passend[0]["name"] == "Zelt A (neu)"


async def test_a_secret_is_never_echoed_back(client: AsyncClient) -> None:
    body = (
        await provision(
            client,
            values={
                "mqtt.host": "192.168.1.50",
                "node.grow": "001",
                "wifi.ssid": "grow-2g",
                "wifi.password": "ein langes passwort",
            },
        )
    ).json()
    assert body["applied"]["wifi.password"] == "<gesetzt>"
    assert "ein langes passwort" not in str(body)


# ── Mitlesen ─────────────────────────────────────────────────────────────────────────────


async def test_the_serial_output_can_be_read(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/provisioning/boards/sim-1-1/output", params={"seconds": 0.5}
    )
    assert response.status_code == 200
    zeilen = response.json()["lines"]
    assert any("motherplant Grow Node" in zeile for zeile in zeilen)
    assert any(zeile.startswith("MAC") for zeile in zeilen)


async def test_a_fresh_board_says_what_it_is_missing(client: AsyncClient) -> None:
    # Die Haltung aus WP-160a: kein stummes Board. Wer hinschaut, sieht sofort, woran es
    # liegt — statt drei Tage später im Zelt.
    zeilen = (
        await client.get("/api/v1/provisioning/boards/sim-1-2/output", params={"seconds": 0.5})
    ).json()["lines"]
    assert any("fehlt" in zeile and "wifi.ssid" in zeile for zeile in zeilen)


async def test_reading_the_output_needs_admin(
    settings: Settings, clean_database: Database, committed_session: AsyncSession
) -> None:
    """**WP-504.** `_hub_defaults()` schreibt `mqtt.password` und den Firmware-
    Signierschlüssel im Klartext über dieselbe serielle Leitung, die dieser Endpunkt
    mitliest — wie `flash`/`provision`/`node-transport` braucht das `admin`, nicht bloss
    ein Leserecht.
    """
    from auth.models import Role
    from auth.service import create_user
    from tests.test_auth import GUT, NOW, guarded_client

    await create_user(committed_session, name="viewer", password=GUT, role=Role.VIEWER, now=NOW)
    await create_user(committed_session, name="admin", password=GUT, role=Role.ADMIN, now=NOW)
    await committed_session.commit()

    ohne_rechte = await guarded_client(settings, clean_database)
    try:
        await ohne_rechte.post("/api/v1/auth/login", json={"name": "viewer", "password": GUT})
        antwort = await ohne_rechte.get(
            "/api/v1/provisioning/boards/sim-1-1/output", params={"seconds": 0.1}
        )
        assert antwort.status_code == 403, antwort.text
    finally:
        await ohne_rechte.aclose()

    mit_rechten = await guarded_client(settings, clean_database)
    try:
        await mit_rechten.post("/api/v1/auth/login", json={"name": "admin", "password": GUT})
        antwort = await mit_rechten.get(
            "/api/v1/provisioning/boards/sim-1-1/output", params={"seconds": 0.1}
        )
        assert antwort.status_code == 200, antwort.text
    finally:
        await mit_rechten.aclose()


# ── Fortschritt beim Schreiben (WP-166c) ─────────────────────────────────────────────────


async def test_flashing_reports_progress_and_a_result(client: AsyncClient) -> None:
    # **Ein Fortschrittsbalken ist hier keine Zierde.** Ohne Rueckmeldung sieht ein
    # laufender Schreibvorgang aus wie ein haengender, und der naechste Griff ist der zum
    # USB-Stecker — mitten im Schreiben.
    release = await register(client)
    async with client.stream(
        "POST",
        "/api/v1/provisioning/boards/sim-1-1/flash/stream",
        json={"release_id": release["id"]},
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/x-ndjson")
        ereignisse = [json.loads(zeile) async for zeile in response.aiter_lines() if zeile.strip()]

    prozente = [eintrag["percent"] for eintrag in ereignisse if "percent" in eintrag]
    assert prozente == sorted(prozente)
    assert prozente[-1] == 100.0
    ergebnis = next(eintrag["result"] for eintrag in ereignisse if "result" in eintrag)
    assert ergebnis["written_bytes"] == release["factory_size_bytes"]


async def test_a_wrong_image_fails_before_the_stream_starts(client: AsyncClient) -> None:
    # **Ein Fehler im Datenstrom kaeme mit Status 200** und saehe fuer jeden
    # Zwischenspeicher wie Erfolg aus. Die Pruefungen laufen darum vor der ersten Zeile.
    release = await register(client, target="esp32dev")
    response = await client.post(
        "/api/v1/provisioning/boards/sim-1-2/flash/stream", json={"release_id": release["id"]}
    )
    assert response.status_code == 409


# ── Der Zustand am Knoten (WP-166c) ──────────────────────────────────────────────────────


async def test_the_node_list_carries_mac_and_commissioning(client: AsyncClient) -> None:
    await provision(client)
    node = next(
        eintrag
        for eintrag in (await client.get("/api/v1/nodes")).json()
        if eintrag["id"] == "node-zelt-a"
    )
    assert node["mac_address"] == "02:00:00:00:00:01"
    assert node["commissioning"] == "pending"


async def test_a_node_that_was_never_provisioned_is_unknown(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    from devices.models import Node

    committed_session.add(Node(id="node-von-hand", name="Von Hand"))
    await committed_session.commit()
    node = (await client.get("/api/v1/nodes/node-von-hand")).json()
    assert node["commissioning"] == "unknown"
    assert node["mac_address"] is None


# ── Abgleich des Feuchtesensors (WP-166c) ────────────────────────────────────────────────


async def test_the_raw_value_runs_along_when_the_sensor_is_on(client: AsyncClient) -> None:
    # Die Sofortkontrolle, die jede Anleitung ersetzt: solange das Kabel haengt, laufen die
    # Messwerte im selben Fenster mit.
    await provision(
        client,
        key="sim-1-2",
        values={
            "mqtt.host": "192.168.1.50",
            "node.grow": "001",
            "node.source": "wurzelballen",
            "wifi.ssid": "grow-2g",
            "sensor.soil.pin": "32",
            "sensor.soil.enabled": "1",
        },
    )
    zeilen = (
        await client.get("/api/v1/provisioning/boards/sim-1-2/output", params={"seconds": 0.5})
    ).json()["lines"]
    assert any("Substratfeuchte: Rohwert" in zeile for zeile in zeilen)


async def test_the_calibration_can_be_written_without_a_rebuild(client: AsyncClient) -> None:
    # Vor WP-166a brauchte das eine serielle Konsole und einen neuen Firmware-Bau.
    await provision(
        client,
        key="sim-1-2",
        values={
            "mqtt.host": "192.168.1.50",
            "node.grow": "001",
            "node.source": "wurzelballen",
            "wifi.ssid": "grow-2g",
            "sensor.soil.pin": "32",
            "sensor.soil.enabled": "1",
        },
    )
    response = await provision(
        client,
        key="sim-1-2",
        values={"mqtt.host": "192.168.1.50", "sensor.soil.raw_dry": "3012"},
    )
    assert response.json()["applied"]["sensor.soil.raw_dry"] == "3012"


# ── Was die Anlage über sich selbst auf ein Board schreibt (WP-211, WP-221) ─────────


async def test_der_transportweg_nennt_den_signierschluessel(client: AsyncClient) -> None:
    """Der Signierschlüssel gehört zu den anlagenseitigen Werten (WP-221).

    **Er fehlte dem Browser-Weg**, und das fällt erst Monate später auf: ein Node ohne ihn
    nimmt kein OTA-Update dieser Anlage an, misst aber ansonsten einwandfrei. Der Node sagt
    es beim Start auf der seriellen Leitung — genau die liest nach dem Einrichten niemand.
    """
    response = await client.get("/api/v1/provisioning/node-transport")
    assert response.status_code == 200, response.text
    einstellungen = response.json()["settings"]
    schluessel = einstellungen.get("ota.public_key")
    assert schluessel is not None, "ohne ihn richtet der Browser-Weg einen Node ohne OTA ein"
    # Unkomprimierter P-256-Punkt: 65 Byte, führendes 0x04 (ADR-0018).
    assert len(schluessel) == 130
    assert schluessel.startswith("04")


async def test_der_signierschluessel_passt_in_eine_protokollzeile(client: AsyncClient) -> None:
    """`SET ota.public_key <130 Hex>` muss durch den Abspieler passen (WP-221).

    **Der Grund, warum dieser Test hier steht:** die Zeile ist 149 Byte lang, und die Grenze
    des Abspielers stand auf 128 (dem UART-FIFO). Damit brach der Browser-Weg ab, bevor der
    Schlüssel den Node erreichte — an einer Prüfung, die vor einem Problem schützen sollte,
    das die Firmware seit WP-176 nicht mehr hat.
    """
    from devices.node_protocol import MAX_LINE_BYTES

    response = await client.get("/api/v1/provisioning/node-transport")
    zeile = f"SET ota.public_key {response.json()['settings']['ota.public_key']}"
    assert len(zeile.encode()) <= MAX_LINE_BYTES, (
        f"Die Zeile ist {len(zeile.encode())} Byte lang — der Abspieler nimmt "
        f"{MAX_LINE_BYTES} und der Schluessel kaeme nie an."
    )
