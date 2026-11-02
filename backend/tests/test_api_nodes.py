"""Node-Endpunkte (Spec §6, §59).

Nodes werden nicht angelegt, sondern entdeckt. Die Liste ist trotzdem nötig: die
Einrichtung kann einen Sensor nur dann sinnvoll an einen Node hängen, wenn sie weiss,
welche es gibt.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import ensure_sensor_types


@pytest.fixture
async def nodes(committed_session: AsyncSession) -> None:
    from devices.models import Node, NodeStatus

    await ensure_sensor_types(committed_session)
    committed_session.add(
        Node(id="node-online", name="Zelt A", status=NodeStatus.ONLINE, firmware_version="1.0.0")
    )
    committed_session.add(Node(id="node-still", name="Zelt B", status=NodeStatus.OFFLINE))
    await committed_session.commit()


async def test_nodes_are_listed(client: AsyncClient, nodes: None) -> None:
    response = await client.get("/api/v1/nodes")
    assert response.status_code == 200
    ids = [node["id"] for node in response.json()]
    assert ids == ["node-online", "node-still"], "sortiert, damit die Auswahl stabil bleibt"


async def test_the_list_can_be_filtered_by_status(client: AsyncClient, nodes: None) -> None:
    response = await client.get("/api/v1/nodes", params={"status": "online"})
    assert [node["id"] for node in response.json()] == ["node-online"]


async def test_a_node_reports_how_many_sensors_hang_on_it(client: AsyncClient, nodes: None) -> None:
    """Ohne die Zahl sieht ein frisch entdeckter Node wie ein eingerichteter aus."""
    await client.post(
        "/api/v1/sensors",
        json={"name": "Temperatur", "sensor_type_id": "temperature", "node_id": "node-online"},
    )
    by_id = {node["id"]: node for node in (await client.get("/api/v1/nodes")).json()}
    assert by_id["node-online"]["sensor_count"] == 1
    assert by_id["node-still"]["sensor_count"] == 0


async def test_a_single_node_can_be_read(client: AsyncClient, nodes: None) -> None:
    response = await client.get("/api/v1/nodes/node-online")
    assert response.status_code == 200
    assert response.json()["firmware_version"] == "1.0.0"


async def test_an_unknown_node_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/nodes/nirgendwo")).status_code == 404


# ── Entfernen (WP-168) ────────────────────────────────────────────────────────────


async def test_an_offline_node_can_be_removed(client: AsyncClient, nodes: None) -> None:
    """**Was entdeckt wird, muss auch wieder verschwinden können.** Ein Node, der einmal
    gesprochen hat, stand bisher für immer in der Liste — ein Testboard, eine vertippte
    Kennung, die beiden Nodes des Beispiel-Grows. Genau die haben auf der Produktivanlage
    wochenlang jeden Seed-Lauf zum Scheitern gebracht (WP-167)."""
    assert (await client.delete("/api/v1/nodes/node-still")).status_code == 204
    assert [node["id"] for node in (await client.get("/api/v1/nodes")).json()] == ["node-online"]


async def test_an_online_node_is_not_removed(client: AsyncClient, nodes: None) -> None:
    """Er wäre in Sekunden wieder da — ein Löschen, das nichts löscht, sieht aus wie ein
    Fehler."""
    response = await client.delete("/api/v1/nodes/node-online")
    assert response.status_code == 409
    assert "online" in response.json()["detail"]
    assert (await client.get("/api/v1/nodes/node-online")).status_code == 200


async def test_a_node_with_sensors_is_not_removed(client: AsyncClient, nodes: None) -> None:
    """Der Node ist die Herkunftsangabe dieser Einträge; ihn wegzunehmen liesse sie ohne
    Quelle zurück."""
    await client.post(
        "/api/v1/sensors",
        json={"name": "Temperatur", "sensor_type_id": "temperature", "node_id": "node-still"},
    )
    response = await client.delete("/api/v1/nodes/node-still")
    assert response.status_code == 409
    assert "1 Sensor" in response.json()["detail"], "die Zahl gehört in den Satz"
    assert (await client.get("/api/v1/nodes/node-still")).status_code == 200


async def test_after_the_sensor_moves_away_the_node_can_go(
    client: AsyncClient, nodes: None
) -> None:
    """Die Ablehnung ist keine Sackgasse: Zuordnung lösen, dann geht es."""
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={
                "name": "Temperatur",
                "sensor_type_id": "temperature",
                "node_id": "node-still",
            },
        )
    ).json()
    await client.patch(f"/api/v1/sensors/{sensor['id']}", json={"node_id": None})
    assert (await client.delete("/api/v1/nodes/node-still")).status_code == 204


async def test_removing_an_unknown_node_is_404(client: AsyncClient) -> None:
    assert (await client.delete("/api/v1/nodes/nirgendwo")).status_code == 404


# ── OTA anstossen (WP-039b) ───────────────────────────────────────────────────────


async def _upload_release(
    client: AsyncClient, *, target: str = "esp32", version: str = "1.5.0"
) -> str:
    esp32_magic = bytes([0xE9]) + b"\x00" * 63
    response = await client.post(
        "/api/v1/firmware/releases",
        data={"target": target, "version": version},
        files={"file": ("firmware.bin", esp32_magic, "application/octet-stream")},
    )
    body: dict[str, object] = response.json()
    return str(body["id"])


async def test_ota_for_an_unknown_node_is_404(client: AsyncClient) -> None:
    release_id = await _upload_release(client)
    response = await client.post(
        "/api/v1/nodes/nirgendwo/ota",
        json={"release_id": release_id, "grow": "001", "base_url": "http://hub:8000"},
    )
    assert response.status_code == 404


async def test_ota_for_an_unknown_release_is_404(client: AsyncClient, nodes: None) -> None:
    response = await client.post(
        "/api/v1/nodes/node-online/ota",
        json={"release_id": "gibt-es-nicht", "grow": "001", "base_url": "http://hub:8000"},
    )
    assert response.status_code == 404


async def test_ota_refuses_a_release_for_a_different_node_kind(
    client: AsyncClient, nodes: None
) -> None:
    """`node-online` hat die Vorgabe `kind="esp32"` — ein Release für einen anderen Typ
    darf nicht ungefragt draufgespielt werden."""
    release_id = await _upload_release(client, target="anderer-knotentyp")
    response = await client.post(
        "/api/v1/nodes/node-online/ota",
        json={"release_id": release_id, "grow": "001", "base_url": "http://hub:8000"},
    )
    assert response.status_code == 422
    assert "anderer-knotentyp" in response.json()["detail"]


async def test_ota_without_a_connected_broker_is_a_clear_503(
    client: AsyncClient, nodes: None
) -> None:
    """Kein stilles Verwerfen (Spec §2): ein nicht abgesetzter Befehl muss als Fehler
    ankommen, nicht als Erfolg protokolliert werden. In Tests ist MQTT abgeschaltet
    (`tests/conftest.py`) — genau der Fall, den diese Meldung abdeckt."""
    release_id = await _upload_release(client)
    response = await client.post(
        "/api/v1/nodes/node-online/ota",
        json={"release_id": release_id, "grow": "001", "base_url": "http://hub:8000"},
    )
    assert response.status_code == 503
    assert "MQTT" in response.json()["detail"]


# ── Öffentlicher Signierschlüssel (WP-039b) ───────────────────────────────────────


async def test_the_signing_key_endpoint_returns_a_real_p256_point(client: AsyncClient) -> None:
    response = await client.get("/api/v1/firmware/signing-key")
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] == "true"
    raw = bytes.fromhex(body["public_key_hex"])
    assert len(raw) == 65
    assert raw[0] == 0x04
    assert "BEGIN PUBLIC KEY" in body["public_key_pem"]


# ── Datenfluss (WP-131) ─────────────────────────────────────────────────────────


async def test_the_traffic_view_counts_what_a_node_actually_sent(
    client: AsyncClient, nodes: None, committed_session: AsyncSession
) -> None:
    """**Nicht der Heartbeat zählt, sondern der Messwert.**

    Ein Node, der sich meldet und nichts liefert, sieht in jeder Statusanzeige gesund aus
    — und genau der Fall ist der, den man sucht. `node-online` steht hier auf `ONLINE`
    und hat trotzdem nichts geschickt.
    """
    from datetime import UTC, datetime, timedelta

    from sensors.models import Measurement

    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "Temperatur", "sensor_type_id": "temperature", "node_id": "node-still"},
        )
    ).json()

    jetzt = datetime.now(UTC)
    committed_session.add_all(
        [
            Measurement(
                time=jetzt - timedelta(minutes=minute),
                sensor_id=sensor["id"],
                grow_id=sensor["grow_id"],
                sensor_type_id="temperature",
                value=24.0,
                unit="°C",
            )
            for minute in (1, 2, 3)
        ]
    )
    await committed_session.commit()

    body = (await client.get("/api/v1/nodes/traffic/overview")).json()
    je_node = {node["node_id"]: node for node in body["nodes"]}

    assert je_node["node-still"]["values_24h"] == 3
    assert je_node["node-still"]["last_value_at"] is not None
    assert je_node["node-still"]["sensors"][0]["values_24h"] == 3

    assert je_node["node-online"]["values_24h"] == 0
    assert (
        je_node["node-online"]["last_value_at"] is None
    ), "ONLINE heisst 'meldet sich', nicht 'liefert'"


async def test_a_quiet_window_is_a_zero_and_not_a_missing_point(
    client: AsyncClient, nodes: None
) -> None:
    """**Die Lücke ist der Zweck der Ansicht** (WP-114, WP-131).

    Eine leere Stunde muss als Null im Raster stehen. Käme sie als kürzere Liste zurück,
    wäre sie von „weniger Zeitraum" nicht zu unterscheiden — und dann verschwindet aus dem
    Diagramm genau das, wofür es gebaut wurde.
    """
    body = (await client.get("/api/v1/nodes/traffic/overview", params={"hours": 6})).json()
    node = body["nodes"][0]

    erwartet = int(6 * 3600 / node["bucket_seconds"])
    assert len(node["buckets"]) == erwartet, "feste Rasterlänge, unabhängig von den Daten"


async def test_a_sensor_carries_its_own_bucket_series(
    client: AsyncClient, nodes: None, committed_session: AsyncSession
) -> None:
    """**Ein Node kann mehrere Grössen liefern, eine Messdetails-Ansicht braucht nur

    eine davon** (WP-270, `/ueberwachung`). Die Summe der Sensor-Reihen muss die
    Node-Reihe ergeben — sonst zeigen beide Ansichten unterschiedliche Zahlen fuer
    denselben Verkehr.
    """
    from datetime import UTC, datetime, timedelta

    from sensors.models import Measurement

    zweiter = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "Feuchte", "sensor_type_id": "humidity", "node_id": "node-still"},
        )
    ).json()
    erster = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "Temperatur", "sensor_type_id": "temperature", "node_id": "node-still"},
        )
    ).json()

    jetzt = datetime.now(UTC)
    committed_session.add_all(
        [
            Measurement(
                time=jetzt - timedelta(minutes=1),
                sensor_id=erster["id"],
                grow_id=erster["grow_id"],
                sensor_type_id="temperature",
                value=24.0,
                unit="°C",
            ),
            Measurement(
                time=jetzt - timedelta(minutes=1),
                sensor_id=zweiter["id"],
                grow_id=zweiter["grow_id"],
                sensor_type_id="humidity",
                value=52.0,
                unit="%",
            ),
        ]
    )
    await committed_session.commit()

    body = (await client.get("/api/v1/nodes/traffic/overview")).json()
    node = next(n for n in body["nodes"] if n["node_id"] == "node-still")
    sensoren = {s["sensor_id"]: s for s in node["sensors"]}

    assert sensoren[erster["id"]]["bucket_seconds"] == node["bucket_seconds"]
    assert sum(sensoren[erster["id"]]["buckets"]) == 1
    assert sum(sensoren[zweiter["id"]]["buckets"]) == 1
    summe = [
        a + b
        for a, b in zip(
            sensoren[erster["id"]]["buckets"], sensoren[zweiter["id"]]["buckets"], strict=True
        )
    ]
    assert summe == node["buckets"]


# ── Anmelden ohne serielle Leitung (WP-186b, ADR-0026) ───────────────────────────────────


async def test_a_node_can_be_registered_without_a_serial_line(client: AsyncClient) -> None:
    # **Der Weg des Kunden ohne Hub.** Die serielle Seite laeuft in seinem Browser; hier
    # kommt nur das Ergebnis an. Ohne diesen Endpunkt bliebe ein frisch geflashter Node der
    # Anlage unbekannt — er waere eingerichtet und unsichtbar.
    response = await client.post(
        "/api/v1/nodes",
        json={"node_id": "node-zelt-a", "name": "Zelt A", "mac_address": "20:50:0d:d3:37:94"},
    )
    assert response.status_code == 201
    assert response.json() == {"node_id": "node-zelt-a", "kennung_beibehalten": False}

    liste = await client.get("/api/v1/nodes")
    assert "node-zelt-a" in [node["id"] for node in liste.json()]


async def test_registering_the_same_board_twice_keeps_one_entry(client: AsyncClient) -> None:
    # Gesucht wird ueber die MAC — sie ist die Eigenschaft des Geraets. Ein zweiter Durchgang
    # darf keinen zweiten Eintrag ergeben, sonst steht eine Karteileiche in der Liste, an der
    # keine Messwerte haengen.
    mac = "20:50:0d:d3:37:94"
    await client.post("/api/v1/nodes", json={"node_id": "node-zelt-a", "mac_address": mac})
    zweiter = await client.post(
        "/api/v1/nodes", json={"node_id": "node-zelt-a", "mac_address": mac}
    )
    assert zweiter.status_code == 201

    liste = await client.get("/api/v1/nodes")
    assert [node["id"] for node in liste.json()].count("node-zelt-a") == 1


async def test_a_known_board_keeps_its_identifier(client: AsyncClient) -> None:
    # **Umbenennen ist kein Teil des Einrichtens.** An einer Kennung haengen Messwerte,
    # Aktoren und MQTT-Topics. Am 2026-09-05 am Kabel beobachtet: die Firmware nahm die neue
    # Id an, die Datenbank behielt die alte, und die Antwort meldete Erfolg — zwei Wahrheiten.
    mac = "20:50:0d:d3:37:94"
    await client.post("/api/v1/nodes", json={"node_id": "node-alt", "mac_address": mac})
    antwort = await client.post("/api/v1/nodes", json={"node_id": "node-neu", "mac_address": mac})

    assert antwort.json() == {
        "node_id": "node-alt",
        "kennung_beibehalten": True,
    }, "der Aufrufer muss erfahren, dass seine Kennung nicht benutzt wurde"
    ids = [node["id"] for node in (await client.get("/api/v1/nodes")).json()]
    assert "node-neu" not in ids
