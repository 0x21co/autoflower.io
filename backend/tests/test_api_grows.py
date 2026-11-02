"""Grow-, Zonen-, Phasen- und Dashboard-Endpunkte (Spec §11, §12, §22, §23)."""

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


def _grow(**overrides: Any) -> dict[str, Any]:
    return {"name": "Grow Nummer eins", "plant_count": 4, "medium": "Erde", **overrides}


# ── Anlegen ─────────────────────────────────────────────────────────────────────


async def test_a_grow_can_be_created(client: AsyncClient) -> None:
    response = await client.post("/api/v1/grows", json=_grow())
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Grow Nummer eins"
    assert body["status"] == "active"
    assert body["day"] == 1
    assert body["autonomy_level"] == 0, "ein neuer Grow steuert nichts (Spec §3)"


async def test_the_number_is_assigned_automatically(client: AsyncClient) -> None:
    """Niemand soll nachsehen müssen, welche Nummer noch frei ist."""
    first = (await client.post("/api/v1/grows", json=_grow())).json()
    second = (await client.post("/api/v1/grows", json=_grow(name="Zwei"))).json()
    assert second["number"] == first["number"] + 1


async def test_a_taken_number_is_a_conflict(client: AsyncClient) -> None:
    await client.post("/api/v1/grows", json=_grow(number=7))
    response = await client.post("/api/v1/grows", json=_grow(name="Zwei", number=7))
    assert response.status_code == 409


async def test_a_new_grow_gets_a_canopy_zone(client: AsyncClient) -> None:
    """Ein Grow ohne Zone kann keine Sensoren sinnvoll zuordnen (Spec §22)."""
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    zones = (await client.get(f"/api/v1/grows/{grow['id']}/zones")).json()
    assert [zone["key"] for zone in zones] == ["canopy"]


async def test_zones_can_be_given_at_creation(client: AsyncClient) -> None:
    """Die Zonen aus dem Beispiel in Spec §22."""
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                zones=[
                    {"key": "canopy", "name": "Canopy"},
                    {"key": "root_zone", "name": "Root Zone"},
                    {"key": "room", "name": "Room"},
                ]
            ),
        )
    ).json()
    zones = (await client.get(f"/api/v1/grows/{grow['id']}/zones")).json()
    assert {zone["key"] for zone in zones} == {"canopy", "root_zone", "room"}


async def test_phases_can_be_given_at_creation(client: AsyncClient) -> None:
    """Die Phasen aus Spec §12, mit den Zielbereichen aus dem Beispiel."""
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                phases=[
                    {"name": "vegetative", "ordinal": 0, "planned_days": 28},
                    {
                        "name": "flowering",
                        "ordinal": 1,
                        "planned_days": 56,
                        "targets": {
                            "temperature": {"min": 22, "target": 25, "max": 28},
                            "humidity": {"min": 45, "target": 55, "max": 62},
                        },
                    },
                ]
            ),
        )
    ).json()
    phases = (await client.get(f"/api/v1/grows/{grow['id']}/phases")).json()
    assert [phase["name"] for phase in phases] == ["vegetative", "flowering"]
    assert phases[0]["started_at"] is not None, "die erste Phase laeuft"
    assert phases[1]["started_at"] is None, "die uebrigen warten"
    assert phases[1]["targets"]["humidity"]["max"] == 62


async def test_a_zone_key_must_be_topic_safe(client: AsyncClient) -> None:
    """Der Schlüssel steht in MQTT-Topics (Spec §45)."""
    response = await client.post(
        "/api/v1/grows", json=_grow(zones=[{"key": "Root Zone", "name": "x"}])
    )
    assert response.status_code == 422


async def test_unknown_field_is_refused(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/grows", json=_grow(plant_cout=4))).status_code == 422


# ── Lesen, Ändern, Löschen ────────────────────────────────────────────────────


async def test_grows_are_listed_newest_first(client: AsyncClient) -> None:
    await client.post("/api/v1/grows", json=_grow(name="Alt"))
    await client.post("/api/v1/grows", json=_grow(name="Neu"))
    body = (await client.get("/api/v1/grows")).json()
    assert [item["name"] for item in body] == ["Neu", "Alt"]


async def test_grows_can_be_filtered_by_status(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    await client.patch(f"/api/v1/grows/{grow['id']}", json={"status": "completed"})
    assert (await client.get("/api/v1/grows", params={"status": "active"})).json() == []
    assert (await client.get("/api/v1/grows", params={"status": "completed"})).json() != []


async def test_completing_a_grow_sets_an_end_date(client: AsyncClient) -> None:
    """Ohne Enddatum läuft der Tageszähler weiter und der Report rechnet mit einer
    falschen Dauer (Spec §41)."""
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    body = (await client.patch(f"/api/v1/grows/{grow['id']}", json={"status": "completed"})).json()
    assert body["ended_at"] is not None


async def test_the_autonomy_level_can_be_raised(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    body = (await client.patch(f"/api/v1/grows/{grow['id']}", json={"autonomy_level": 4})).json()
    assert body["autonomy_level"] == 4


async def test_an_impossible_autonomy_level_is_refused(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    response = await client.patch(f"/api/v1/grows/{grow['id']}", json={"autonomy_level": 9})
    assert response.status_code == 422


async def test_a_grow_can_be_deleted(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    assert (await client.delete(f"/api/v1/grows/{grow['id']}")).status_code == 204
    assert (await client.get(f"/api/v1/grows/{grow['id']}")).status_code == 404


async def test_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/grows/gibt-es-nicht")).status_code == 404


# ── Zonen ───────────────────────────────────────────────────────────────────────


async def test_a_zone_can_be_added(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    response = await client.post(
        f"/api/v1/grows/{grow['id']}/zones",
        json={"key": "exhaust", "name": "Exhaust"},
    )
    assert response.status_code == 201


async def test_a_duplicate_zone_key_is_a_conflict(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    response = await client.post(
        f"/api/v1/grows/{grow['id']}/zones", json={"key": "canopy", "name": "Nochmal"}
    )
    assert response.status_code == 409


async def test_a_zone_can_be_removed(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    zone = (await client.get(f"/api/v1/grows/{grow['id']}/zones")).json()[0]
    assert (
        await client.delete(f"/api/v1/grows/{grow['id']}/zones/{zone['id']}")
    ).status_code == 204


async def test_a_zone_of_another_grow_is_404(client: AsyncClient) -> None:
    first = (await client.post("/api/v1/grows", json=_grow())).json()
    second = (await client.post("/api/v1/grows", json=_grow(name="Zwei"))).json()
    zone = (await client.get(f"/api/v1/grows/{first['id']}/zones")).json()[0]
    response = await client.delete(f"/api/v1/grows/{second['id']}/zones/{zone['id']}")
    assert response.status_code == 404


# ── Phasenwechsel (Spec §12, §25) ───────────────────────────────────────────────


async def test_switching_the_phase_ends_the_previous_one(client: AsyncClient) -> None:
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                phases=[
                    {"name": "vegetative", "ordinal": 0},
                    {
                        "name": "flowering",
                        "ordinal": 1,
                        "targets": {"humidity": {"min": 45, "max": 62}},
                    },
                ]
            ),
        )
    ).json()
    phases = (await client.get(f"/api/v1/grows/{grow['id']}/phases")).json()
    flowering = next(phase for phase in phases if phase["name"] == "flowering")

    response = await client.post(
        f"/api/v1/grows/{grow['id']}/phases/activate",
        json={"phase_id": flowering["id"], "note": "Umstellung auf 12/12"},
    )
    assert response.status_code == 200
    assert response.json()["started_at"] is not None

    after = (await client.get(f"/api/v1/grows/{grow['id']}/phases")).json()
    vegetative = next(phase for phase in after if phase["name"] == "vegetative")
    assert vegetative["ended_at"] is not None


async def test_the_phase_change_appears_in_the_timeline(client: AsyncClient) -> None:
    """Spec §25: „DAY 18 — Phase changed". Ohne diesen Eintrag ist eine
    Klimaauswertung nicht interpretierbar."""
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                phases=[
                    {"name": "vegetative", "ordinal": 0},
                    {"name": "flowering", "ordinal": 1},
                ]
            ),
        )
    ).json()
    phases = (await client.get(f"/api/v1/grows/{grow['id']}/phases")).json()
    flowering = next(phase for phase in phases if phase["name"] == "flowering")
    await client.post(
        f"/api/v1/grows/{grow['id']}/phases/activate", json={"phase_id": flowering["id"]}
    )

    timeline = (await client.get(f"/api/v1/events/timeline/{grow['id']}")).json()
    assert len(timeline) == 1
    assert timeline[0]["type"] == "grow_phase_changed"
    assert "flowering" in timeline[0]["title"]
    assert timeline[0]["day"] == 1


async def test_a_duplicate_phase_position_is_a_conflict(client: AsyncClient) -> None:
    grow = (
        await client.post("/api/v1/grows", json=_grow(phases=[{"name": "veg", "ordinal": 0}]))
    ).json()
    response = await client.post(
        f"/api/v1/grows/{grow['id']}/phases", json={"name": "anders", "ordinal": 0}
    )
    assert response.status_code == 409


async def test_activating_a_phase_of_another_grow_is_404(client: AsyncClient) -> None:
    first = (
        await client.post("/api/v1/grows", json=_grow(phases=[{"name": "veg", "ordinal": 0}]))
    ).json()
    second = (await client.post("/api/v1/grows", json=_grow(name="Zwei"))).json()
    phase = (await client.get(f"/api/v1/grows/{first['id']}/phases")).json()[0]
    response = await client.post(
        f"/api/v1/grows/{second['id']}/phases/activate", json={"phase_id": phase["id"]}
    )
    assert response.status_code == 404


# ── Dashboard (Spec §23) ────────────────────────────────────────────────────────


async def test_the_dashboard_assembles_everything_in_one_call(
    client: AsyncClient, types: None
) -> None:
    """Eine Oberfläche, die dafür sechs Endpunkte abfragt, zeigt einen Zustand, den es
    nie gab."""
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                phases=[
                    {
                        "name": "flowering",
                        "ordinal": 0,
                        "targets": {
                            "temperature": {"min": 22, "target": 25, "max": 28},
                            "humidity": {"min": 45, "target": 55, "max": 62},
                        },
                    }
                ]
            ),
        )
    ).json()
    zone = (await client.get(f"/api/v1/grows/{grow['id']}/zones")).json()[0]

    sensor_ids: dict[str, str] = {}
    for quantity, value in (("temperature", 25.2), ("humidity", 57.8)):
        sensor = (
            await client.post(
                "/api/v1/sensors",
                json={
                    "name": f"Canopy {quantity}",
                    "sensor_type_id": quantity,
                    "grow_id": grow["id"],
                    "zone_id": zone["id"],
                },
            )
        ).json()
        sensor_ids[quantity] = sensor["id"]
        await client.post(
            "/api/v1/measurements",
            json={"measurements": [{"sensor_id": sensor["id"], "value": value}]},
        )

    await client.post(
        "/api/v1/devices",
        json={
            "id": "exhaust-main",
            "name": "Main Exhaust",
            "type": "exhaust",
            "driver_type": "simulation",
            "driver_config": {"initial_output": 47.0},
            "grow_id": grow["id"],
            "zone_id": zone["id"],
        },
    )

    response = await client.get(f"/api/v1/grows/{grow['id']}/dashboard")
    assert response.status_code == 200
    body = response.json()

    assert body["grow"]["day"] == 1
    assert body["phase"] == "flowering"
    readings = {item["quantity"]: item for item in body["readings"]}
    assert readings["temperature"]["value"] == pytest.approx(25.2)
    assert readings["temperature"]["target"] == 25.0
    assert readings["temperature"]["in_range"] is True
    assert readings["temperature"]["zone"] == "canopy"
    quantities = {item["quantity"]: item for item in body["zones"][0]["quantities"]}
    assert quantities["temperature"]["sensor_id"] == sensor_ids["temperature"]
    assert body["metrics"]["vpd"] == pytest.approx(1.34, abs=0.05)
    assert [device["device_id"] for device in body["devices"]] == ["exhaust-main"]
    assert body["devices"][0]["output"] == pytest.approx(47.0)
    assert body["safety_configured"] is False
    assert body["breach"] is None
    assert body["light"]["lights_on"] is False
    assert body["light"]["source"] == "dark"


async def test_the_dashboard_marks_a_value_outside_the_target(
    client: AsyncClient, types: None
) -> None:
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                phases=[
                    {
                        "name": "flowering",
                        "ordinal": 0,
                        "targets": {"humidity": {"min": 45, "target": 55, "max": 62}},
                    }
                ]
            ),
        )
    ).json()
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "RH", "sensor_type_id": "humidity", "grow_id": grow["id"]},
        )
    ).json()
    await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": sensor["id"], "value": 68.4}]},
    )

    body = (await client.get(f"/api/v1/grows/{grow['id']}/dashboard")).json()
    humidity = next(item for item in body["readings"] if item["quantity"] == "humidity")
    assert humidity["in_range"] is False


async def test_the_dashboard_reports_a_safety_breach(client: AsyncClient, types: None) -> None:
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    await client.put(f"/api/v1/safety/{grow['id']}", json={"max_temperature": 30.0})
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "T", "sensor_type_id": "temperature", "grow_id": grow["id"]},
        )
    ).json()
    await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": sensor["id"], "value": 31.4}]},
    )

    body = (await client.get(f"/api/v1/grows/{grow['id']}/dashboard")).json()
    assert body["safety_configured"] is True
    assert body["breach"] is not None
    assert "31.4" in body["breach"]


async def test_the_dashboard_of_an_empty_grow_works(client: AsyncClient) -> None:
    """Ein frischer Grow ohne Sensoren darf kein Loch in der Oberfläche erzeugen."""
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    body = (await client.get(f"/api/v1/grows/{grow['id']}/dashboard")).json()
    assert body["readings"] == []
    assert body["alerts"] == []
    assert body["climate_stability"] is None


async def test_the_dashboard_of_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/grows/gibt-es-nicht/dashboard")).status_code == 404


# ── Die laufende Phase (Regression) ─────────────────────────────────────────────


async def test_a_planned_phase_is_not_the_current_one(client: AsyncClient, types: None) -> None:
    """Der Fehler, den erst das Dashboard gezeigt hat.

    Wird die laufende Phase nur über „kein Enddatum" bestimmt, gewinnt bei absteigender
    Sortierung die **letzte geplante** Phase — und ein Grow würde von Tag eins an gegen
    die Zielwerte der Blütephase gemessen. Still und falsch: Stability Score, Alerts und
    Regeln arbeiten dann mit den falschen Zahlen.
    """
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                phases=[
                    {
                        "name": "vegetative",
                        "ordinal": 0,
                        "targets": {"humidity": {"min": 55, "target": 65, "max": 72}},
                    },
                    {
                        "name": "flowering",
                        "ordinal": 1,
                        "targets": {"humidity": {"min": 45, "target": 55, "max": 62}},
                    },
                ]
            ),
        )
    ).json()

    body = (await client.get(f"/api/v1/grows/{grow['id']}/dashboard")).json()
    assert body["phase"] == "vegetative"
    assert body["phase_day"] == 1


async def test_the_dashboard_uses_the_running_phase_targets(
    client: AsyncClient, types: None
) -> None:
    """65 % sind in der Vegetationsphase im Ziel, in der Blüte nicht."""
    grow = (
        await client.post(
            "/api/v1/grows",
            json=_grow(
                phases=[
                    {
                        "name": "vegetative",
                        "ordinal": 0,
                        "targets": {"humidity": {"min": 55, "target": 65, "max": 72}},
                    },
                    {
                        "name": "flowering",
                        "ordinal": 1,
                        "targets": {"humidity": {"min": 45, "target": 55, "max": 62}},
                    },
                ]
            ),
        )
    ).json()
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "RH", "sensor_type_id": "humidity", "grow_id": grow["id"]},
        )
    ).json()
    await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": sensor["id"], "value": 65.0}]},
    )

    body = (await client.get(f"/api/v1/grows/{grow['id']}/dashboard")).json()
    humidity = next(item for item in body["readings"] if item["quantity"] == "humidity")
    assert humidity["target"] == 65.0
    assert humidity["in_range"] is True

    # Nach dem Wechsel in die Blüte sind dieselben 65 % ausserhalb.
    phases = (await client.get(f"/api/v1/grows/{grow['id']}/phases")).json()
    flowering = next(phase for phase in phases if phase["name"] == "flowering")
    await client.post(
        f"/api/v1/grows/{grow['id']}/phases/activate", json={"phase_id": flowering["id"]}
    )

    after = (await client.get(f"/api/v1/grows/{grow['id']}/dashboard")).json()
    humidity_after = next(item for item in after["readings"] if item["quantity"] == "humidity")
    assert after["phase"] == "flowering"
    assert humidity_after["target"] == 55.0
    assert humidity_after["in_range"] is False


async def test_a_grow_without_phases_has_no_targets(client: AsyncClient, types: None) -> None:
    """Ohne Phase wird nicht gegen erfundene Werte gemessen (Spec §12)."""
    grow = (await client.post("/api/v1/grows", json=_grow())).json()
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "RH", "sensor_type_id": "humidity", "grow_id": grow["id"]},
        )
    ).json()
    await client.post(
        "/api/v1/measurements",
        json={"measurements": [{"sensor_id": sensor["id"], "value": 90.0}]},
    )

    body = (await client.get(f"/api/v1/grows/{grow['id']}/dashboard")).json()
    humidity = next(item for item in body["readings"] if item["quantity"] == "humidity")
    assert body["phase"] is None
    assert humidity["target"] is None
    assert humidity["in_range"] is None


async def test_the_dashboard_only_shows_devices_of_this_grow(
    client: AsyncClient, types: None
) -> None:
    """Der Fehler, den erst der Blick auf die Oberfläche gezeigt hat: das Dashboard
    listete alle Geräte der Anlage, auch die anderer Grows."""
    first = (await client.post("/api/v1/grows", json=_grow(name="Erster"))).json()
    second = (await client.post("/api/v1/grows", json=_grow(name="Zweiter"))).json()

    for device_id, grow in (("exhaust-a", first), ("exhaust-b", second)):
        await client.post(
            "/api/v1/devices",
            json={
                "id": device_id,
                "name": device_id,
                "type": "exhaust",
                "driver_type": "simulation",
                "driver_config": {},
                "grow_id": grow["id"],
            },
        )

    body = (await client.get(f"/api/v1/grows/{first['id']}/dashboard")).json()
    assert [device["device_id"] for device in body["devices"]] == ["exhaust-a"]


# ── Phase ändern (WP-011c) ──────────────────────────────────────────────────────


async def test_a_light_schedule_can_be_set_afterwards(client: AsyncClient, types: None) -> None:
    """Bisher liess sich ein Lichtplan nur beim Anlegen setzen — dann steht ein Grow,
    dem man ihn vergessen hat, ohne Plan da."""
    grow = (await client.post("/api/v1/grows", json={"name": "Licht"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{grow['id']}/phases",
            json={"name": "vegetative", "ordinal": 0},
        )
    ).json()
    assert phase["light_schedule"] == {}

    response = await client.patch(
        f"/api/v1/grows/{grow['id']}/phases/{phase['id']}",
        json={"light_schedule": {"on": "06:00", "off": "00:00", "ramp_min": 20}},
    )
    assert response.status_code == 200
    assert response.json()["light_schedule"]["ramp_min"] == 20


async def test_targets_can_be_changed_on_the_running_phase(
    client: AsyncClient, types: None
) -> None:
    """Ein Grow läuft Wochen — ein Zielwert, den man erst unterwegs besser weiss, soll
    nicht auf die nächste Phase warten müssen."""
    grow = (await client.post("/api/v1/grows", json={"name": "Ziele"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{grow['id']}/phases",
            json={"name": "flowering", "ordinal": 0},
        )
    ).json()
    await client.post(f"/api/v1/grows/{grow['id']}/phases/activate", json={"phase_id": phase["id"]})

    response = await client.patch(
        f"/api/v1/grows/{grow['id']}/phases/{phase['id']}",
        json={"targets": {"temperature": {"min": 20, "target": 23, "max": 26}}},
    )
    assert response.status_code == 200
    assert response.json()["targets"]["temperature"]["target"] == 23


async def test_a_contradictory_target_band_is_refused(client: AsyncClient, types: None) -> None:
    """**`min 60 / max 50` ist kein Zielbereich, sondern ein Dauer-Alarm** (WP-140).

    Seit die Zielbereiche in der Oberfläche editierbar sind, tippt sie ein Mensch — und
    zwei vertauschte Zahlen in nebeneinanderliegenden Feldern sind der wahrscheinlichste
    Fehler. Käme das durch, stünde der Alert sofort und ginge nie weg.
    """
    grow = (await client.post("/api/v1/grows", json={"name": "Widerspruch"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{grow['id']}/phases", json={"name": "flowering", "ordinal": 0}
        )
    ).json()

    response = await client.patch(
        f"/api/v1/grows/{grow['id']}/phases/{phase['id']}",
        json={"targets": {"humidity": {"min": 60, "max": 50}}},
    )
    assert response.status_code == 422
    assert "min 60" in str(response.json())


async def test_a_target_outside_its_own_band_is_refused(client: AsyncClient, types: None) -> None:
    """Ein Sollwert ausserhalb seiner eigenen Grenzen: die Anlage steuert auf einen Wert
    zu, den ihr eigener Alarm anmahnt."""
    grow = (await client.post("/api/v1/grows", json={"name": "Ausserhalb"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{grow['id']}/phases", json={"name": "flowering", "ordinal": 0}
        )
    ).json()

    response = await client.patch(
        f"/api/v1/grows/{grow['id']}/phases/{phase['id']}",
        json={"targets": {"temperature": {"min": 20, "target": 30, "max": 26}}},
    )
    assert response.status_code == 422


async def test_a_quantity_can_be_dropped_from_the_targets(client: AsyncClient, types: None) -> None:
    """**Der Weg, eine Vorschrift wieder loszuwerden.** Die Oberfläche schickt eine Größe,
    bei der alle Felder leer geblieben sind, gar nicht erst mit — `targets` ist immer der
    vollständige neue Stand, nicht ein Zusatz zum alten.
    """
    grow = (await client.post("/api/v1/grows", json={"name": "Weniger"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{grow['id']}/phases",
            json={
                "name": "flowering",
                "ordinal": 0,
                "targets": {
                    "temperature": {"min": 20, "max": 26},
                    "humidity": {"min": 45, "max": 60},
                },
            },
        )
    ).json()

    response = await client.patch(
        f"/api/v1/grows/{grow['id']}/phases/{phase['id']}",
        json={"targets": {"temperature": {"min": 20, "max": 26}}},
    )
    assert response.status_code == 200
    assert set(response.json()["targets"]) == {"temperature"}


async def test_a_broken_light_schedule_is_refused_at_the_door(
    client: AsyncClient, types: None
) -> None:
    """Sonst landet der Tippfehler in der Datenbank und fällt erst auf, wenn das Licht
    ausbleibt — und dann sucht man an der Lampe."""
    grow = (await client.post("/api/v1/grows", json={"name": "Kaputt"})).json()
    response = await client.post(
        f"/api/v1/grows/{grow['id']}/phases",
        json={
            "name": "vegetative",
            "ordinal": 0,
            "light_schedule": {"on": "06:00", "off": "06:00"},
        },
    )
    assert response.status_code == 422


async def test_a_broken_light_schedule_is_refused_on_patch_too(
    client: AsyncClient, types: None
) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Kaputt2"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{grow['id']}/phases", json={"name": "vegetative", "ordinal": 0}
        )
    ).json()
    response = await client.patch(
        f"/api/v1/grows/{grow['id']}/phases/{phase['id']}",
        json={"light_schedule": {"on": "sechs", "off": "00:00"}},
    )
    assert response.status_code == 422


async def test_patching_a_phase_of_another_grow_is_404(client: AsyncClient, types: None) -> None:
    """Sonst liesse sich über einen fremden Grow-Pfad an jeder Phase drehen."""
    first = (await client.post("/api/v1/grows", json={"name": "Eins"})).json()
    second = (await client.post("/api/v1/grows", json={"name": "Zwei"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{first['id']}/phases", json={"name": "vegetative", "ordinal": 0}
        )
    ).json()
    response = await client.patch(
        f"/api/v1/grows/{second['id']}/phases/{phase['id']}", json={"planned_days": 20}
    )
    assert response.status_code == 404


async def test_phase_name_days_and_start_can_be_edited(client: AsyncClient, types: None) -> None:
    """WP-535: Dauer, Name und Start einer Phase sind änderbar; leerer Name nicht."""
    grow = (await client.post("/api/v1/grows", json={"name": "Auto"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{grow['id']}/phases",
            json={"name": "flowering", "ordinal": 0, "planned_days": 56},
        )
    ).json()
    url = f"/api/v1/grows/{grow['id']}/phases/{phase['id']}"
    response = await client.patch(
        url,
        json={"name": "Blüte", "planned_days": 40, "started_at": "2026-09-01T08:00:00+00:00"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Blüte"
    assert body["planned_days"] == 40
    assert body["started_at"].startswith("2026-09-01T08:00:00")
    assert (await client.patch(url, json={"name": ""})).status_code == 422


async def test_phase_start_and_end_can_be_corrected_and_reset(
    client: AsyncClient, types: None
) -> None:
    """WP-537: Ende korrigieren, auf „geplant“ zurücksetzen, keine zwei laufenden Phasen."""
    grow = (await client.post("/api/v1/grows", json={"name": "Zeit"})).json()
    base = f"/api/v1/grows/{grow['id']}/phases"
    first = (await client.post(base, json={"name": "vegetative", "ordinal": 0})).json()
    second = (await client.post(base, json={"name": "flowering", "ordinal": 1})).json()
    await client.post(f"{base}/activate", json={"phase_id": first["id"]})
    await client.post(f"{base}/activate", json={"phase_id": second["id"]})

    # Ende vor Start ist unsinnig.
    bad = await client.patch(
        f"{base}/{second['id']}",
        json={"started_at": "2026-09-02T10:00:00+00:00", "ended_at": "2026-09-01T10:00:00+00:00"},
    )
    assert bad.status_code == 422

    # Die erste Phase wieder „laufend“ zu machen, während die zweite läuft, geht nicht.
    clash = await client.patch(f"{base}/{first['id']}", json={"ended_at": None})
    assert clash.status_code == 409

    # Zurücksetzen auf geplant.
    reset = await client.patch(f"{base}/{first['id']}", json={"started_at": None, "ended_at": None})
    assert reset.status_code == 200
    assert reset.json()["started_at"] is None
    assert reset.json()["ended_at"] is None


async def test_removing_a_light_schedule_works(client: AsyncClient, types: None) -> None:
    """Ein leeres Objekt heisst „kein Plan" — das muss der Weg zurück sein."""
    grow = (await client.post("/api/v1/grows", json={"name": "Weg"})).json()
    phase = (
        await client.post(
            f"/api/v1/grows/{grow['id']}/phases",
            json={
                "name": "vegetative",
                "ordinal": 0,
                "light_schedule": {"on": "06:00", "off": "00:00"},
            },
        )
    ).json()
    response = await client.patch(
        f"/api/v1/grows/{grow['id']}/phases/{phase['id']}", json={"light_schedule": {}}
    )
    assert response.json()["light_schedule"] == {}


# ── Löschen mit Historie (WP-043, Spec §41) ─────────────────────────────────────
#
# Der Docstring behauptete: „Messwerte hängen an der Grow-ID, nicht per Fremdschlüssel:
# sie bleiben stehen." Das stimmt für `measurement.grow_id` — aber `sensor.grow_id` ist
# CASCADE, und über `sensor` fällt `measurement` mit. Ein zweiter Pfad, den der erste
# Blick nicht zeigt. Empirisch geprüft: zwei Messwerte vorher, null nachher.


async def test_an_empty_grow_is_deleted_right_away(client: AsyncClient) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Leer"})).json()
    assert (await client.delete(f"/api/v1/grows/{grow['id']}")).status_code == 204


async def test_deleting_a_grow_with_history_is_refused(
    client: AsyncClient, types: None, committed_session: AsyncSession
) -> None:
    from datetime import UTC, datetime

    from sensors.models import Measurement

    grow = (await client.post("/api/v1/grows", json={"name": "Mit Historie"})).json()
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "Canopy", "sensor_type_id": "temperature", "grow_id": grow["id"]},
        )
    ).json()
    committed_session.add(
        Measurement(
            time=datetime.now(UTC),
            sensor_id=sensor["id"],
            grow_id=grow["id"],
            sensor_type_id="temperature",
            value=24.0,
            unit="celsius",
        )
    )
    await committed_session.commit()

    response = await client.delete(f"/api/v1/grows/{grow['id']}")
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "Messwerte" in detail and "Sensoren" in detail, "beide Zahlen gehören dazu"
    assert "abschliessen" in detail, "und der Weg, der die Daten behält"


async def test_a_grow_can_be_completed_instead(client: AsyncClient) -> None:
    """Der Weg, den die Fehlermeldung empfiehlt."""
    grow = (await client.post("/api/v1/grows", json={"name": "Abschliessen"})).json()
    response = await client.patch(f"/api/v1/grows/{grow['id']}", json={"status": "completed"})
    assert response.status_code == 200
    assert response.json()["status"] == "completed"


async def test_force_no_longer_bypasses_history_wp379(
    client: AsyncClient, types: None, committed_session: AsyncSession
) -> None:
    """WP-379: der frühere `force`-Parameter zerstörte Hardware statt sie zu entkoppeln
    und liess Bilddateien auf dem Storage zurück — ein zweiter, unvollständiger
    „dauerhaft löschen"-Weg neben `purge`. Er ist entfernt; `?force=true` wird jetzt als
    unbekannter Query-Parameter ignoriert, die Historiensperre bleibt bestehen.
    """
    from datetime import UTC, datetime

    from sensors.models import Measurement

    grow = (await client.post("/api/v1/grows", json={"name": "Weg damit"})).json()
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={"name": "Canopy", "sensor_type_id": "temperature", "grow_id": grow["id"]},
        )
    ).json()
    committed_session.add(
        Measurement(
            time=datetime.now(UTC),
            sensor_id=sensor["id"],
            grow_id=grow["id"],
            sensor_type_id="temperature",
            value=24.0,
            unit="celsius",
        )
    )
    await committed_session.commit()

    response = await client.delete(f"/api/v1/grows/{grow['id']}?force=true")
    assert response.status_code == 409
    assert "Messwerte" in response.json()["detail"]
