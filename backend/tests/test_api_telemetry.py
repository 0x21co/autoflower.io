"""Telemetrie-Endpunkte (Spec §44)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from api.main import create_app
from core.config import Settings
from core.database import Database
from devices.models import Node
from grow.models import Grow, Zone
from sensors.models import Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def api_fixtures(committed_session: AsyncSession) -> dict[str, str]:
    """Grow, Zone, Node und ein Sensor — committed, damit die App sie sieht."""
    session = committed_session
    await ensure_sensor_types(session)
    grow = Grow(number=600, name="API", started_at=date(2026, 8, 1))
    node = Node(id="node-api", name="Node API")
    session.add_all([grow, node])
    await session.flush()
    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    session.add(zone)
    await session.flush()
    sensor = Sensor(
        grow_id=grow.id,
        zone_id=zone.id,
        node_id=node.id,
        sensor_type_id="temperature",
        name="Canopy Temperatur",
        external_key="temperature",
    )
    session.add(sensor)
    await session.flush()
    await session.commit()
    return {"grow_id": grow.id, "zone_id": zone.id, "sensor_id": sensor.id}


# ── Ingest ──────────────────────────────────────────────────────────────────────


async def test_post_measurements_accepts_a_batch(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [
                {"sensor_id": api_fixtures["sensor_id"], "value": 25.4, "unit": "celsius"},
                {"node_id": "node-api", "type": "temperature", "value": 25.5},
            ]
        },
    )
    assert response.status_code == 202
    body = response.json()
    assert body["accepted"] == 2
    assert body["rejected"] == 0


async def test_partial_batch_returns_202_with_reasons(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    """Ein falscher Kanal darf den ganzen Stapel nicht kosten."""
    response = await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [
                {"sensor_id": api_fixtures["sensor_id"], "value": 25.0},
                {"sensor_id": "unbekannt", "value": 25.0},
            ]
        },
    )
    assert response.status_code == 202
    body = response.json()
    assert body["accepted"] == 1
    assert body["rejected"] == 1
    assert body["rejections"][0]["reason"] == "unknown_sensor"


async def test_measurement_without_an_addressable_sensor_is_422(client: AsyncClient) -> None:
    response = await client.post("/api/v1/measurements", json={"measurements": [{"value": 25.0}]})
    assert response.status_code == 422


async def test_empty_batch_is_422(client: AsyncClient) -> None:
    response = await client.post("/api/v1/measurements", json={"measurements": []})
    assert response.status_code == 422


async def test_unknown_field_is_refused(client: AsyncClient, api_fixtures: dict[str, str]) -> None:
    """`extra="forbid"`: ein Tippfehler im Node-Code soll auffallen, nicht verschwinden."""
    response = await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [{"sensor_id": api_fixtures["sensor_id"], "value": 25.0, "valeu": 1}]
        },
    )
    assert response.status_code == 422


# ── Zeitreihe ───────────────────────────────────────────────────────────────────


async def test_series_returns_the_ingested_values(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    now = datetime.now(UTC)
    await client.post(
        "/api/v1/measurements",
        json={
            "measurements": [
                {
                    "sensor_id": api_fixtures["sensor_id"],
                    "timestamp": (now - timedelta(seconds=30 * i)).isoformat(),
                    "value": 25.0 + i * 0.1,
                }
                for i in range(5)
            ]
        },
    )

    response = await client.get(
        "/api/v1/measurements/series",
        params={"sensor_id": api_fixtures["sensor_id"], "range": "1h"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["unit"] == "celsius"
    assert body["bucket_seconds"] == 10
    assert body["source"] == "raw"
    assert len(body["points"]) == 5


async def test_series_reports_which_source_it_used(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    """Der Client soll sehen können, wie stark verdichtet wurde."""
    response = await client.get(
        "/api/v1/measurements/series",
        params={"sensor_id": api_fixtures["sensor_id"], "range": "30d"},
    )
    assert response.status_code == 200
    assert response.json()["source"] == "measurement_1h"


async def test_series_by_type_needs_a_grow(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/measurements/series", params={"sensor_type_id": "temperature"}
    )
    assert response.status_code == 422


async def test_series_for_unknown_sensor_is_404(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/measurements/series", params={"sensor_id": "gibt-es-nicht"}
    )
    assert response.status_code == 404


async def test_series_by_grow_and_type(client: AsyncClient, api_fixtures: dict[str, str]) -> None:
    await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": api_fixtures["sensor_id"], "value": 25.0}]},
    )
    response = await client.get(
        "/api/v1/measurements/series",
        params={
            "grow_id": api_fixtures["grow_id"],
            "sensor_type_id": "temperature",
            "range": "1h",
        },
    )
    assert response.status_code == 200
    assert response.json()["sensor_id"] is None
    assert len(response.json()["points"]) == 1


async def test_invalid_range_is_422(client: AsyncClient, api_fixtures: dict[str, str]) -> None:
    response = await client.get(
        "/api/v1/measurements/series",
        params={"sensor_id": api_fixtures["sensor_id"], "range": "3y"},
    )
    assert response.status_code == 422


# ── Aktuelle Werte ──────────────────────────────────────────────────────────────


async def test_current_values_for_the_dashboard(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": api_fixtures["sensor_id"], "value": 25.2}]},
    )
    response = await client.get(
        "/api/v1/measurements/current", params={"grow_id": api_fixtures["grow_id"]}
    )
    assert response.status_code == 200
    values = response.json()
    assert len(values) == 1
    assert values[0]["value"] == pytest.approx(25.2)
    assert values[0]["stale"] is False
    assert values[0]["unit"] == "celsius"


async def test_current_values_of_an_unknown_grow_are_empty(client: AsyncClient) -> None:
    response = await client.get("/api/v1/measurements/current", params={"grow_id": "gibt-es-nicht"})
    assert response.status_code == 200
    assert response.json() == []


# ── Sensoren ────────────────────────────────────────────────────────────────────


async def test_sensor_types_are_served_from_the_database(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    """Die Liste ist Datenbankinhalt, keine feste Aufzählung (Spec §7)."""
    response = await client.get("/api/v1/sensors/types")
    assert response.status_code == 200
    ids = {item["id"] for item in response.json()}
    assert {"temperature", "co2"} <= ids


async def test_sensor_types_can_be_filtered_by_category(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    response = await client.get("/api/v1/sensors/types", params={"category": "environment"})
    assert response.status_code == 200
    assert all(item["category"] == "environment" for item in response.json())


async def test_sensors_can_be_filtered(client: AsyncClient, api_fixtures: dict[str, str]) -> None:
    response = await client.get(
        "/api/v1/sensors", params={"grow_id": api_fixtures["grow_id"], "enabled": True}
    )
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [api_fixtures["sensor_id"]]


async def test_single_sensor(client: AsyncClient, api_fixtures: dict[str, str]) -> None:
    response = await client.get(f"/api/v1/sensors/{api_fixtures['sensor_id']}")
    assert response.status_code == 200
    assert response.json()["name"] == "Canopy Temperatur"


async def test_unknown_sensor_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/sensors/gibt-es-nicht")).status_code == 404


async def test_stale_sensors_are_listed(client: AsyncClient, api_fixtures: dict[str, str]) -> None:
    """Ohne Messwert gilt ein Sensor als veraltet (Spec §35)."""
    response = await client.get(
        "/api/v1/sensors/stale", params={"grow_id": api_fixtures["grow_id"]}
    )
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [api_fixtures["sensor_id"]]


async def test_endpoints_appear_in_the_openapi_schema(client: AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    for path in (
        "/api/v1/measurements",
        "/api/v1/measurements/series",
        "/api/v1/measurements/current",
        "/api/v1/sensors",
        "/api/v1/sensors/types",
        "/api/v1/sensors/stale",
        "/api/v1/sensors/{sensor_id}",
    ):
        assert path in paths, path


# ── Mengenbegrenzung am Ingest (WP-183b) ──────────────────────────────────────


async def test_a_loud_node_gets_429_from_the_endpoint(
    settings: Settings, clean_database: Database, api_fixtures: dict[str, str]
) -> None:
    """Der ganze Weg, nicht nur die Klasse: Endpunkt, Fehlerformat, Statuscode.

    **Eigene App mit einer kleinen Grenze**, statt in der gemeinsamen 600 Werte zu
    schicken — das wäre ein Test, der eine halbe Sekunde Datenbank kostet, um eine Zahl
    zu prüfen.
    """
    eng = settings.model_copy(update={"ingest_max_per_minute": 3})
    application = create_app(eng, database=Database(eng, engine=clean_database.engine))
    stapel = {
        "measurements": [{"sensor_id": api_fixtures["sensor_id"], "value": 21.0} for _ in range(2)]
    }
    async with (
        AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http,
        application.router.lifespan_context(application),
    ):
        erste = await http.post("/api/v1/measurements", json=stapel)
        zweite = await http.post("/api/v1/measurements", json=stapel)

    assert erste.status_code == 202
    assert zweite.status_code == 429
    # **Ein Fehlerformat** (ADR-0021): der Code ist stabil, die Meldung ist für Menschen.
    koerper = zweite.json()
    assert koerper["code"] == "too_many"
    assert "MOTHERPLANT_INGEST_MAX_PER_MINUTE" in koerper["message"]


async def test_the_default_limit_never_bites_a_normal_batch(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    """Die Vorgabe (600) darf im Alltag nicht auffallen — sonst wird sie abgeschaltet."""
    stapel = {
        "measurements": [
            {"sensor_id": api_fixtures["sensor_id"], "value": 20.0 + i / 10} for i in range(20)
        ]
    }
    for _ in range(5):
        antwort = await client.post("/api/v1/measurements", json=stapel)
        assert antwort.status_code == 202


# ── Bindung an die authentifizierte Node, über die echte HTTP-Kette (S2) ────────


async def test_a_valid_token_cannot_write_for_another_nodes_sensor(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    """**Der Angriff aus S2, wie er tatsächlich liefe: mit gültigem Token.**

    Die Einheitentests in `test_ingest.py` prüfen die Bindung am Dienst. Dieser hier
    prüft, dass sie auf dem Weg dorthin nicht verlorengeht — Token im Kopf, fremde
    `sensor_id` im Rumpf, über denselben Endpunkt, den ein Gerät benutzt.

    Ohne die Weitergabe der Identität an den `IngestService` antwortete dieser Aufruf mit
    `202` und einer Bilanz von `accepted=1`, und der Wert stand in der Zeitreihe eines
    Sensors, der einem anderen Gerät gehört (§16).
    """
    from core.secrets import hash_token

    token = "node-a-token-geheim-0123456789"
    await ensure_sensor_types(committed_session)
    grow = Grow(number=912, name="Bindung HTTP", started_at=date(2026, 8, 1))
    committed_session.add(grow)
    committed_session.add_all(
        [
            Node(id="http-node-a", name="A", token_hash=hash_token(token)),
            Node(id="http-node-b", name="B"),
        ]
    )
    await committed_session.flush()
    fremder = Sensor(
        grow_id=grow.id,
        node_id="http-node-b",
        sensor_type_id="temperature",
        name="Sensor von B",
    )
    committed_session.add(fremder)
    await committed_session.flush()
    await committed_session.commit()

    antwort = await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": fremder.id, "value": 99.9}]},
        headers={"X-Node-Id": "http-node-a", "X-Node-Token": token},
    )

    assert antwort.status_code == 202, "die Bilanz kommt zurück, nicht ein Fehler"
    inhalt = antwort.json()
    assert inhalt["accepted"] == 0
    assert inhalt["rejected"] == 1
    assert inhalt["rejections"][0]["reason"] == "foreign_sensor"


# ── Sensoren in ein neues Grow übernehmen ──────────────────────────────────────


async def test_adopt_moves_sensors_with_their_zone_to_the_new_grow(
    client: AsyncClient, committed_session: AsyncSession, api_fixtures: dict[str, str]
) -> None:
    new_grow = Grow(number=601, name="Neu", started_at=date(2026, 11, 1))
    committed_session.add(new_grow)
    await committed_session.commit()

    response = await client.post(
        f"/api/v1/grows/{new_grow.id}/adopt", json={"from_grow_id": api_fixtures["grow_id"]}
    )
    assert response.status_code == 200
    assert response.json() == {"sensors": 1, "devices": 0, "zones_created": ["canopy"]}

    moved = (await client.get(f"/api/v1/sensors/{api_fixtures['sensor_id']}")).json()
    assert moved["grow_id"] == new_grow.id
    assert moved["zone_id"] != api_fixtures["zone_id"]
    assert moved["node_id"] == "node-api"
    zones = (await client.get(f"/api/v1/grows/{new_grow.id}/zones")).json()
    assert [zone["key"] for zone in zones] == ["canopy"]


async def test_adopt_from_the_same_grow_is_422(
    client: AsyncClient, api_fixtures: dict[str, str]
) -> None:
    response = await client.post(
        f"/api/v1/grows/{api_fixtures['grow_id']}/adopt",
        json={"from_grow_id": api_fixtures["grow_id"]},
    )
    assert response.status_code == 422
