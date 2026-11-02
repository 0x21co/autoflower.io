"""Anlegen und Ändern von Sensoren und Sensor-Typen (Spec §7)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.conftest import ensure_sensor_types


@pytest.fixture
async def types(committed_session: AsyncSession) -> None:
    await ensure_sensor_types(committed_session)
    await committed_session.commit()


@pytest.fixture
async def grow(client: AsyncClient) -> dict[str, Any]:
    body: dict[str, Any] = (await client.post("/api/v1/grows", json={"name": "Sensoren"})).json()
    return body


async def test_a_sensor_can_be_created(
    client: AsyncClient, types: None, grow: dict[str, Any]
) -> None:
    zone = (await client.get(f"/api/v1/grows/{grow['id']}/zones")).json()[0]
    response = await client.post(
        "/api/v1/sensors",
        json={
            "name": "Canopy Temperatur",
            "sensor_type_id": "temperature",
            "grow_id": grow["id"],
            "zone_id": zone["id"],
            "node_id": None,
            "offset": -1.2,
        },
    )
    assert response.status_code == 201
    body = response.json()
    assert body["external_key"] == "temperature", "Vorgabe deckt den Normalfall aus docs/MQTT.md"
    assert body["offset"] == pytest.approx(-1.2)


async def test_an_unknown_sensor_type_names_the_alternatives(
    client: AsyncClient, types: None
) -> None:
    response = await client.post(
        "/api/v1/sensors", json={"name": "x", "sensor_type_id": "temperatuer"}
    )
    assert response.status_code == 422
    assert "temperature" in response.json()["detail"]


async def test_a_zero_scale_is_refused(client: AsyncClient, types: None) -> None:
    """`scale = 0` würde jeden Messwert auf 0 setzen — das ist nie gewollt."""
    response = await client.post(
        "/api/v1/sensors",
        json={"name": "x", "sensor_type_id": "temperature", "scale": 0.0},
    )
    assert response.status_code == 422


async def test_a_sensor_can_be_calibrated_afterwards(
    client: AsyncClient, types: None, grow: dict[str, Any]
) -> None:
    """Spec §54: „Sensor #3 reads approximately 1.2 °C higher"."""
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "Sensor 3", "sensor_type_id": "temperature", "grow_id": grow["id"]},
        )
    ).json()
    response = await client.patch(f"/api/v1/sensors/{sensor['id']}", json={"offset": -1.2})
    assert response.status_code == 200
    assert response.json()["offset"] == pytest.approx(-1.2)


async def test_calibration_takes_effect_on_the_next_measurement(
    client: AsyncClient, types: None, grow: dict[str, Any]
) -> None:
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={
                "name": "Sensor 3",
                "sensor_type_id": "temperature",
                "grow_id": grow["id"],
                "offset": -1.2,
            },
        )
    ).json()
    await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": sensor["id"], "value": 26.4}]},
    )
    values = (
        await client.get("/api/v1/measurements/current", params={"grow_id": grow["id"]})
    ).json()
    assert values[0]["value"] == pytest.approx(25.2)


async def test_a_sensor_can_be_disabled(
    client: AsyncClient, types: None, grow: dict[str, Any]
) -> None:
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "x", "sensor_type_id": "temperature", "grow_id": grow["id"]},
        )
    ).json()
    await client.patch(f"/api/v1/sensors/{sensor['id']}", json={"enabled": False})
    result = (
        await client.post(
            "/api/v1/measurements",
            json={"measurements": [{"sensor_id": sensor["id"], "value": 25.0}]},
        )
    ).json()
    assert result["rejections"][0]["reason"] == "sensor_disabled"


async def test_a_sensor_can_be_deleted(client: AsyncClient, types: None) -> None:
    sensor = (
        await client.post("/api/v1/sensors", json={"name": "x", "sensor_type_id": "temperature"})
    ).json()
    assert (await client.delete(f"/api/v1/sensors/{sensor['id']}")).status_code == 204
    assert (await client.get(f"/api/v1/sensors/{sensor['id']}")).status_code == 404


async def test_changing_an_unknown_sensor_is_404(client: AsyncClient) -> None:
    response = await client.patch("/api/v1/sensors/gibt-es-nicht", json={"name": "x"})
    assert response.status_code == 404


# ── Sensor-Typen (Spec §7) ──────────────────────────────────────────────────────


async def test_a_new_sensor_type_can_be_added(client: AsyncClient) -> None:
    """Sensor-Typen sind Daten, keine feste Aufzählung im Code."""
    response = await client.post(
        "/api/v1/sensors/types",
        json={
            "id": "leaf_wetness",
            "name": "Blattnässe",
            "unit": "percent",
            "category": "environment",
            "min_value": 0,
            "max_value": 100,
        },
    )
    assert response.status_code == 201
    assert response.json()["is_builtin"] is False

    listed = (await client.get("/api/v1/sensors/types")).json()
    assert "leaf_wetness" in {item["id"] for item in listed}


async def test_a_duplicate_sensor_type_is_a_conflict(client: AsyncClient, types: None) -> None:
    response = await client.post(
        "/api/v1/sensors/types",
        json={"id": "temperature", "name": "Nochmal", "unit": "celsius"},
    )
    assert response.status_code == 409


async def test_an_inverted_range_is_refused(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/sensors/types",
        json={"id": "kaputt", "name": "x", "unit": "x", "min_value": 10, "max_value": 1},
    )
    assert response.status_code == 422


async def test_a_type_id_must_be_topic_safe(client: AsyncClient) -> None:
    """Der Typ steht in MQTT-Topics (Spec §45)."""
    response = await client.post(
        "/api/v1/sensors/types", json={"id": "Leaf Wetness", "name": "x", "unit": "x"}
    )
    assert response.status_code == 422


async def test_a_new_type_can_immediately_carry_measurements(
    client: AsyncClient, grow: dict[str, Any]
) -> None:
    """Der ganze Sinn von Spec §7: neue Messgrössen ohne Codeänderung."""
    await client.post(
        "/api/v1/sensors/types",
        json={"id": "leaf_wetness", "name": "Blattnässe", "unit": "percent"},
    )
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={
                "name": "Blattnässe Canopy",
                "sensor_type_id": "leaf_wetness",
                "grow_id": grow["id"],
            },
        )
    ).json()
    result = (
        await client.post(
            "/api/v1/measurements",
            json={"measurements": [{"sensor_id": sensor["id"], "value": 12.5}]},
        )
    ).json()
    assert result["accepted"] == 1


# ── Verweise (Grow, Zone, Node) ────────────────────────────────────────────────
#
# Vor WP-019 liefen diese Fälle in den Fremdschlüssel der Datenbank und kamen als
# 500 mit einer Postgres-Meldung zurück. Im Einrichtungsformular war das eine
# Sackgasse: "Internal Server Error" sagt nicht, welches Feld gemeint ist.


async def test_an_unknown_grow_is_refused_with_a_readable_message(
    client: AsyncClient, types: None
) -> None:
    response = await client.post(
        "/api/v1/sensors",
        json={"name": "X", "sensor_type_id": "temperature", "grow_id": "gibt-es-nicht"},
    )
    assert response.status_code == 422
    assert "gibt-es-nicht" in response.json()["detail"]


async def test_an_unknown_zone_is_refused(client: AsyncClient, types: None) -> None:
    response = await client.post(
        "/api/v1/sensors",
        json={"name": "X", "sensor_type_id": "temperature", "zone_id": "keine-zone"},
    )
    assert response.status_code == 422
    assert "keine-zone" in response.json()["detail"]


async def test_an_unknown_node_names_the_known_ones(client: AsyncClient, types: None) -> None:
    response = await client.post(
        "/api/v1/sensors",
        json={"name": "X", "sensor_type_id": "temperature", "node_id": "node-tippfehler"},
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "node-tippfehler" in detail
    assert "MQTT" in detail, "ohne bekannte Nodes muss die Meldung sagen, woher sie kommen"


async def test_two_sensors_of_one_quantity_on_one_node_are_a_conflict(
    client: AsyncClient, types: None, committed_session: AsyncSession
) -> None:
    from devices.models import Node

    committed_session.add(Node(id="node-a", name="Node A"))
    await committed_session.commit()

    first = await client.post(
        "/api/v1/sensors",
        json={"name": "Erster", "sensor_type_id": "temperature", "node_id": "node-a"},
    )
    assert first.status_code == 201

    second = await client.post(
        "/api/v1/sensors",
        json={"name": "Zweiter", "sensor_type_id": "temperature", "node_id": "node-a"},
    )
    assert second.status_code == 409
    detail = second.json()["detail"]
    assert "Erster" in detail, "die Meldung muss sagen, welcher Sensor den Schluessel schon hat"
    assert "external_key" in detail, "und wie man es trotzdem hinbekommt"


async def test_a_second_sensor_on_one_node_works_with_its_own_key(
    client: AsyncClient, types: None, committed_session: AsyncSession
) -> None:
    from devices.models import Node

    committed_session.add(Node(id="node-b", name="Node B"))
    await committed_session.commit()

    await client.post(
        "/api/v1/sensors",
        json={"name": "Oben", "sensor_type_id": "temperature", "node_id": "node-b"},
    )
    second = await client.post(
        "/api/v1/sensors",
        json={
            "name": "Unten",
            "sensor_type_id": "temperature",
            "node_id": "node-b",
            "external_key": "temperature_low",
        },
    )
    assert second.status_code == 201


async def test_moving_a_sensor_to_an_occupied_node_is_a_conflict(
    client: AsyncClient, types: None, committed_session: AsyncSession
) -> None:
    from devices.models import Node

    committed_session.add(Node(id="node-c", name="Node C"))
    await committed_session.commit()

    await client.post(
        "/api/v1/sensors",
        json={"name": "Am Node", "sensor_type_id": "temperature", "node_id": "node-c"},
    )
    loose = (
        await client.post(
            "/api/v1/sensors", json={"name": "Ohne Node", "sensor_type_id": "temperature"}
        )
    ).json()

    response = await client.patch(f"/api/v1/sensors/{loose['id']}", json={"node_id": "node-c"})
    assert response.status_code == 409


async def test_a_sensor_can_be_patched_without_touching_its_node(
    client: AsyncClient, types: None, committed_session: AsyncSession
) -> None:
    """Regression: die Prüfung darf den eigenen Datensatz nicht als Kollision sehen."""
    from devices.models import Node

    committed_session.add(Node(id="node-d", name="Node D"))
    await committed_session.commit()

    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "Bleibt", "sensor_type_id": "temperature", "node_id": "node-d"},
        )
    ).json()

    response = await client.patch(f"/api/v1/sensors/{sensor['id']}", json={"name": "Umbenannt"})
    assert response.status_code == 200
    assert response.json()["node_id"] == "node-d"


# ── Löschen mit Historie (WP-043, Spec §41) ─────────────────────────────────────
#
# Bis WP-043 stand im Docstring von `DELETE /sensors/{id}`: „Seine Messwerte bleiben
# stehen — eine Zeitreihe ist ein Beleg". Sie blieben nicht: `measurement.sensor_id` ist
# `ON DELETE CASCADE`. Empirisch geprüft am laufenden Stack, drei Messwerte vorher, null
# nachher. Diese Tests halten die Korrektur fest.


async def _with_measurements(client: AsyncClient, session: AsyncSession, count: int = 3) -> str:
    """Ein Sensor mit `count` Messwerten. Gibt die Sensor-ID zurück."""
    from datetime import UTC, datetime, timedelta

    from sensors.models import Measurement

    sensor = (
        await client.post(
            "/api/v1/sensors", json={"name": "Mit Historie", "sensor_type_id": "temperature"}
        )
    ).json()
    now = datetime.now(UTC)
    for index in range(count):
        session.add(
            Measurement(
                time=now - timedelta(minutes=index),
                sensor_id=sensor["id"],
                sensor_type_id="temperature",
                value=24.0 + index,
                unit="celsius",
            )
        )
    await session.commit()
    return str(sensor["id"])


async def test_a_sensor_without_measurements_is_deleted_right_away(
    client: AsyncClient, types: None
) -> None:
    """Ein Sensor, den man versehentlich angelegt hat, soll ohne Umstände weggehen."""
    sensor = (
        await client.post(
            "/api/v1/sensors", json={"name": "Vertippt", "sensor_type_id": "temperature"}
        )
    ).json()
    assert (await client.delete(f"/api/v1/sensors/{sensor['id']}")).status_code == 204


async def test_deleting_a_sensor_with_measurements_is_refused(
    client: AsyncClient, types: None, committed_session: AsyncSession
) -> None:
    sensor_id = await _with_measurements(client, committed_session, count=4)
    response = await client.delete(f"/api/v1/sensors/{sensor_id}")

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "4 Messwerte" in detail, "die Zahl gehört dazu — eine Warnung ohne Zahl liest man weg"
    assert "stilllegen" in detail, "und der Weg, der die Daten behält"
    assert "force" in detail, "und wie man es trotzdem loswird"


async def test_the_measurements_are_still_there_after_a_refused_delete(
    client: AsyncClient, types: None, committed_session: AsyncSession, session: AsyncSession
) -> None:
    """Der eigentliche Punkt: die Ablehnung muss vor dem Löschen greifen, nicht danach."""
    from sqlalchemy import func, select

    from sensors.models import Measurement

    sensor_id = await _with_measurements(client, committed_session, count=3)
    await client.delete(f"/api/v1/sensors/{sensor_id}")

    remaining = await session.scalar(
        select(func.count()).select_from(Measurement).where(Measurement.sensor_id == sensor_id)
    )
    assert remaining == 3


async def test_force_deletes_the_sensor_and_its_measurements(
    client: AsyncClient, types: None, committed_session: AsyncSession, session: AsyncSession
) -> None:
    """Mit `force` ist der Datenverlust gewollt — und dann soll er auch eintreten."""
    from sqlalchemy import func, select

    from sensors.models import Measurement

    sensor_id = await _with_measurements(client, committed_session, count=3)
    assert (await client.delete(f"/api/v1/sensors/{sensor_id}?force=true")).status_code == 204

    remaining = await session.scalar(
        select(func.count()).select_from(Measurement).where(Measurement.sensor_id == sensor_id)
    )
    assert remaining == 0


async def test_disabling_keeps_everything(
    client: AsyncClient, types: None, committed_session: AsyncSession, session: AsyncSession
) -> None:
    """Der Weg, den die Fehlermeldung empfiehlt, muss auch funktionieren."""
    from sqlalchemy import func, select

    from sensors.models import Measurement

    sensor_id = await _with_measurements(client, committed_session, count=2)
    response = await client.patch(f"/api/v1/sensors/{sensor_id}", json={"enabled": False})
    assert response.status_code == 200
    assert response.json()["enabled"] is False

    remaining = await session.scalar(
        select(func.count()).select_from(Measurement).where(Measurement.sensor_id == sensor_id)
    )
    assert remaining == 2
