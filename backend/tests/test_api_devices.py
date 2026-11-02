"""Geräte-Endpunkte (Spec §10, §44)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow, Zone


@pytest.fixture
async def grow(committed_session: AsyncSession) -> dict[str, str]:
    grow = Grow(number=310, name="API Geräte", started_at=date(2026, 8, 1))
    committed_session.add(grow)
    await committed_session.flush()
    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    committed_session.add(zone)
    await committed_session.flush()
    await committed_session.commit()
    return {"grow_id": grow.id, "zone_id": zone.id}


def _payload(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "exhaust-main",
        "name": "Main Exhaust",
        "type": "exhaust",
        "driver_type": "simulation",
        "driver_config": {"rated_power_w": 85.0},
        "control_mode": "percent",
        "min_output": 20.0,
        "max_output": 100.0,
        "rated_power_w": 85.0,
        **overrides,
    }


# ── Anlegen ─────────────────────────────────────────────────────────────────────


async def test_device_can_be_registered(client: AsyncClient, grow: dict[str, str]) -> None:
    response = await client.post(
        "/api/v1/devices", json=_payload(grow_id=grow["grow_id"], zone_id=grow["zone_id"])
    )
    assert response.status_code == 201
    body = response.json()
    assert body["id"] == "exhaust-main"
    assert body["driver_config"]["dimming"] is True, "Vorgabe aus dem Treiber-Schema"


async def test_duplicate_id_is_a_conflict(client: AsyncClient, grow: dict[str, str]) -> None:
    await client.post("/api/v1/devices", json=_payload())
    response = await client.post("/api/v1/devices", json=_payload())
    assert response.status_code == 409


async def test_unknown_driver_names_the_alternatives(client: AsyncClient) -> None:
    response = await client.post("/api/v1/devices", json=_payload(driver_type="shellyy"))
    assert response.status_code == 422
    assert "simulation" in response.json()["detail"]


async def test_invalid_driver_config_is_refused(client: AsyncClient) -> None:
    """Ein Tippfehler soll beim Anlegen auffallen, nicht im Betrieb."""
    response = await client.post("/api/v1/devices", json=_payload(driver_config={"min_ouput": 20}))
    assert response.status_code == 422
    assert "min_ouput" in response.json()["detail"]


async def test_missing_required_driver_field_is_refused(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/devices", json=_payload(driver_type="mqtt", driver_config={})
    )
    assert response.status_code == 422
    assert "grow" in response.json()["detail"]


async def test_shelly_driver_needs_a_topic_prefix(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/devices", json=_payload(driver_type="shelly", driver_config={})
    )
    assert response.status_code == 422
    assert "topic_prefix" in response.json()["detail"]


async def test_shelly_device_can_be_registered_with_a_role(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """Vorbefund WP-263: `/devices` und `Device.role` (WP-083) kennen einen neuen
    Treiber automatisch — nur der Treiber selbst musste dazukommen."""
    response = await client.post(
        "/api/v1/devices",
        json=_payload(
            id="steckdose-licht",
            driver_type="shelly",
            driver_config={"topic_prefix": "shellyplusplug-s-abc123"},
            control_mode="on_off",
            role="light",
            grow_id=grow["grow_id"],
            zone_id=grow["zone_id"],
        ),
    )
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "light"
    assert body["driver_config"]["topic_prefix"] == "shellyplusplug-s-abc123"


async def test_role_and_exclusion_together_are_refused(client: AsyncClient) -> None:
    """WP-376a: die Kombination ist ein Fehler, kein stiller Vorrang (Konzept Abschnitt
    6, `devices/models.py` `Device.excluded_from_automation`)."""
    response = await client.post(
        "/api/v1/devices", json=_payload(role="exhaust", excluded_from_automation=True)
    )
    assert response.status_code == 422
    assert "excluded_from_automation" in response.json()["detail"]


async def test_excluding_a_device_persists_across_a_fresh_request(client: AsyncClient) -> None:
    """WP-376a, Akzeptanzkriterium 2: kein reiner Client-State — „nicht verwenden" bleibt
    nach einer neuen Anfrage bestehen (Konzept Abschnitt 6)."""
    created = await client.post("/api/v1/devices", json=_payload())
    assert created.status_code == 201, created.text
    assert created.json()["excluded_from_automation"] is False

    updated = await client.patch(
        "/api/v1/devices/exhaust-main", json={"excluded_from_automation": True}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["excluded_from_automation"] is True

    # Neue, unabhängige Anfrage — keine In-Request-Kopie.
    fetched = await client.get("/api/v1/devices/exhaust-main")
    assert fetched.status_code == 200
    assert fetched.json()["excluded_from_automation"] is True

    listed = await client.get("/api/v1/devices")
    assert (
        next(d for d in listed.json() if d["id"] == "exhaust-main")["excluded_from_automation"]
        is True
    )


async def test_setting_role_clears_conflicting_exclusion_must_be_explicit(
    client: AsyncClient,
) -> None:
    """Rolle setzen, während das Gerät als 'nicht verwenden' markiert ist, wird
    zurückgewiesen — die Rolle allein zu vergeben nimmt die Markierung nicht
    stillschweigend zurück."""
    created = await client.post("/api/v1/devices", json=_payload())
    assert created.status_code == 201
    await client.patch("/api/v1/devices/exhaust-main", json={"excluded_from_automation": True})

    response = await client.patch("/api/v1/devices/exhaust-main", json={"role": "exhaust"})
    assert response.status_code == 422

    # Erst die Markierung ausdrücklich zurücknehmen, dann die Rolle setzen.
    cleared = await client.patch(
        "/api/v1/devices/exhaust-main", json={"excluded_from_automation": False}
    )
    assert cleared.status_code == 200
    with_role = await client.patch("/api/v1/devices/exhaust-main", json={"role": "exhaust"})
    assert with_role.status_code == 200, with_role.text
    assert with_role.json()["role"] == "exhaust"


async def test_needs_role_decision_filter_excludes_deliberately_unused_devices(
    client: AsyncClient,
) -> None:
    """WP-376a Punkt 2: unzugeordnete Geräte strukturiert liefern — aber Geräte, die
    schon bewusst ausgeschlossen wurden, gehören nicht in die 'muss entschieden werden'
    Liste (Konzept Abschnitt 6)."""
    await client.post("/api/v1/devices", json=_payload(id="undecided-1"))
    await client.post("/api/v1/devices", json=_payload(id="excluded-1"))
    await client.patch("/api/v1/devices/excluded-1", json={"excluded_from_automation": True})

    undecided = (await client.get("/api/v1/devices?needs_role_decision=true")).json()
    ids = {d["id"] for d in undecided}
    assert "undecided-1" in ids
    assert "excluded-1" not in ids

    excluded_only = (await client.get("/api/v1/devices?excluded_from_automation=true")).json()
    assert {d["id"] for d in excluded_only} == {"excluded-1"}


async def test_inverted_limits_are_refused(client: AsyncClient) -> None:
    response = await client.post("/api/v1/devices", json=_payload(min_output=80.0, max_output=20.0))
    assert response.status_code == 422


async def test_device_id_must_be_topic_safe(client: AsyncClient) -> None:
    """Die ID steht in MQTT-Topics und soll dort nicht kodiert werden müssen."""
    for bad in ("Exhaust Main", "exhaust/main", "-exhaust", "exhaust_main"):
        response = await client.post("/api/v1/devices", json=_payload(id=bad))
        assert response.status_code == 422, bad


async def test_unknown_field_is_refused(client: AsyncClient) -> None:
    response = await client.post("/api/v1/devices", json=_payload(farbe="rot"))
    assert response.status_code == 422


# ── Lesen ───────────────────────────────────────────────────────────────────────


async def test_devices_can_be_filtered(client: AsyncClient, grow: dict[str, str]) -> None:
    await client.post("/api/v1/devices", json=_payload(grow_id=grow["grow_id"]))
    await client.post(
        "/api/v1/devices",
        json=_payload(id="light-main", type="light", grow_id=grow["grow_id"]),
    )

    all_devices = (await client.get("/api/v1/devices")).json()
    assert {item["id"] for item in all_devices} == {"exhaust-main", "light-main"}

    lights = (await client.get("/api/v1/devices", params={"type": "light"})).json()
    assert [item["id"] for item in lights] == ["light-main"]


async def test_single_device(client: AsyncClient) -> None:
    await client.post("/api/v1/devices", json=_payload())
    response = await client.get("/api/v1/devices/exhaust-main")
    assert response.status_code == 200
    assert response.json()["name"] == "Main Exhaust"


async def test_unknown_device_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/devices/gibt-es-nicht")).status_code == 404


# ── Zustand ─────────────────────────────────────────────────────────────────────


async def test_status_reports_state_capabilities_and_health(client: AsyncClient) -> None:
    """Grundlage des Dashboards (Spec §23) — aus dem Cache, ohne die Geräte zu fragen."""
    await client.post("/api/v1/devices", json=_payload())
    response = await client.get("/api/v1/devices/exhaust-main/status")
    assert response.status_code == 200
    body = response.json()

    assert body["usable"] is True
    assert body["state"]["power"] is False
    assert body["capabilities"]["dimming"] is True
    assert body["health"]["status"] == "ok"


async def test_status_reports_the_assigned_role(client: AsyncClient) -> None:
    """WP-266: die Geräte-Übersicht gruppiert nach Rolle — dafür muss sie im
    Status-Cache stehen, nicht nur in `GET /devices/{id}` (Spec §12)."""
    await client.post("/api/v1/devices", json=_payload(role="exhaust"))
    body = (await client.get("/api/v1/devices/exhaust-main/status")).json()
    assert body["role"] == "exhaust"

    listed = await client.get("/api/v1/devices/status")
    assert next(d for d in listed.json() if d["device_id"] == "exhaust-main")["role"] == "exhaust"


async def test_status_reports_no_role_as_null(client: AsyncClient) -> None:
    await client.post("/api/v1/devices", json=_payload())
    body = (await client.get("/api/v1/devices/exhaust-main/status")).json()
    assert body["role"] is None


async def test_role_change_is_reflected_in_status_after_reload(client: AsyncClient) -> None:
    """`PATCH` baut den Treiber neu auf (§9) — dabei darf die Rolle nicht verloren
    gehen, sie ist keine Treibereigenschaft."""
    await client.post("/api/v1/devices", json=_payload())
    await client.patch("/api/v1/devices/exhaust-main", json={"role": "circulation"})
    body = (await client.get("/api/v1/devices/exhaust-main/status")).json()
    assert body["role"] == "circulation"


async def test_effective_limits_take_the_narrower_pair(client: AsyncClient) -> None:
    """Konfigurierte Grenzen (§10) und technische des Treibers (§9) werden geschnitten."""
    await client.post(
        "/api/v1/devices",
        json=_payload(
            min_output=20.0,
            max_output=100.0,
            driver_config={"min_output": 10.0, "max_output": 90.0},
        ),
    )
    body = (await client.get("/api/v1/devices/exhaust-main/status")).json()
    assert body["effective_min_output"] == 20.0
    assert body["effective_max_output"] == 90.0


async def test_status_list_covers_all_devices(client: AsyncClient) -> None:
    await client.post("/api/v1/devices", json=_payload())
    await client.post("/api/v1/devices", json=_payload(id="light-main", type="light"))
    body = (await client.get("/api/v1/devices/status")).json()
    assert {item["device_id"] for item in body} == {"exhaust-main", "light-main"}


async def test_status_of_an_unknown_device_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/devices/gibt-es-nicht/status")).status_code == 404


async def test_broken_device_is_visible_with_its_reason(client: AsyncClient) -> None:
    """Ein Gerät mit fehlerhafter Konfiguration verschwindet nicht — es ist sichtbar
    und begründet unbenutzbar (Spec §60)."""
    await client.post("/api/v1/devices", json=_payload(driver_type="simulation"))
    # Nachträglich auf einen Treiber umstellen, dessen Pflichtfeld fehlt: das lehnt
    # die API ab. Deshalb hier über einen Treiber, der beim Verbinden scheitert.
    response = await client.patch(
        "/api/v1/devices/exhaust-main", json={"driver_config": {"fail": True}}
    )
    assert response.status_code == 200

    body = (await client.get("/api/v1/devices/exhaust-main/status")).json()
    assert body["health"]["status"] in ("unreachable", "failed")
    assert body["usable"] is False


async def test_health_check_can_be_triggered(client: AsyncClient) -> None:
    await client.post("/api/v1/devices", json=_payload())
    response = await client.post("/api/v1/devices/exhaust-main/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


async def test_health_check_of_an_unknown_device_is_404(client: AsyncClient) -> None:
    assert (await client.post("/api/v1/devices/gibt-es-nicht/health")).status_code == 404


# ── Ändern und Löschen ──────────────────────────────────────────────────────────


async def test_device_can_be_changed(client: AsyncClient) -> None:
    await client.post("/api/v1/devices", json=_payload())
    response = await client.patch(
        "/api/v1/devices/exhaust-main", json={"name": "Abluft", "max_output": 75.0}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Abluft"
    assert response.json()["max_output"] == 75.0


async def test_changing_the_driver_config_rebuilds_the_driver(client: AsyncClient) -> None:
    """Ohne Neuaufbau arbeitete der Hub mit der alten Konfiguration weiter."""
    await client.post("/api/v1/devices", json=_payload())
    before = (await client.get("/api/v1/devices/exhaust-main/status")).json()
    assert before["capabilities"]["min_output"] == 0.0

    await client.patch("/api/v1/devices/exhaust-main", json={"driver_config": {"min_output": 30.0}})
    after = (await client.get("/api/v1/devices/exhaust-main/status")).json()
    assert after["capabilities"]["min_output"] == 30.0


async def test_change_with_an_invalid_config_is_refused(client: AsyncClient) -> None:
    await client.post("/api/v1/devices", json=_payload())
    response = await client.patch(
        "/api/v1/devices/exhaust-main", json={"driver_config": {"quatsch": 1}}
    )
    assert response.status_code == 422


async def test_change_with_inverted_limits_is_refused(client: AsyncClient) -> None:
    await client.post("/api/v1/devices", json=_payload())
    response = await client.patch("/api/v1/devices/exhaust-main", json={"max_output": 10.0})
    assert response.status_code == 422


async def test_change_of_an_unknown_device_is_404(client: AsyncClient) -> None:
    response = await client.patch("/api/v1/devices/gibt-es-nicht", json={"name": "x"})
    assert response.status_code == 404


async def test_device_can_be_deleted(client: AsyncClient) -> None:
    await client.post("/api/v1/devices", json=_payload())
    assert (await client.delete("/api/v1/devices/exhaust-main")).status_code == 204
    assert (await client.get("/api/v1/devices/exhaust-main")).status_code == 404
    assert (await client.get("/api/v1/devices/exhaust-main/status")).status_code == 404


async def test_deleting_an_unknown_device_is_404(client: AsyncClient) -> None:
    assert (await client.delete("/api/v1/devices/gibt-es-nicht")).status_code == 404


# ── Import und Export ───────────────────────────────────────────────────────────


DOCUMENT = """
devices:
  - id: exhaust-main
    name: Main Exhaust
    type: exhaust
    zone: canopy
    driver:
      type: simulation
      rated_power_w: 85
    limits:
      minimum: 20
      maximum: 100
"""


async def test_registry_can_be_imported(client: AsyncClient, grow: dict[str, str]) -> None:
    response = await client.post(
        "/api/v1/devices/import",
        params={"grow_id": grow["grow_id"]},
        content=DOCUMENT,
        headers={"Content-Type": "application/yaml"},
    )
    assert response.status_code == 200
    assert response.json()["created"] == ["exhaust-main"]
    assert (await client.get("/api/v1/devices/exhaust-main")).status_code == 200


async def test_import_reports_skipped_devices_instead_of_failing(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """Ein Import, der stillschweigend Geräte auslässt, wäre schlimmer als einer, der
    jede Auslassung mit Grund nennt."""
    document = "devices:\n  - id: x\n    driver:\n      type: gibt-es-nicht\n"
    response = await client.post(
        "/api/v1/devices/import",
        content=document,
        headers={"Content-Type": "application/yaml"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["created"] == []
    assert body["skipped"][0][0] == "x"


async def test_imported_device_is_immediately_usable(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """Nach dem Import muss der Treiber stehen, nicht erst nach einem Neustart."""
    await client.post(
        "/api/v1/devices/import",
        params={"grow_id": grow["grow_id"]},
        content=DOCUMENT,
        headers={"Content-Type": "application/yaml"},
    )
    body = (await client.get("/api/v1/devices/exhaust-main/status")).json()
    assert body["usable"] is True


async def test_registry_can_be_exported(client: AsyncClient, grow: dict[str, str]) -> None:
    await client.post(
        "/api/v1/devices", json=_payload(grow_id=grow["grow_id"], zone_id=grow["zone_id"])
    )
    response = await client.get("/api/v1/devices/export")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/yaml")
    assert "exhaust-main" in response.text
    assert "zone: canopy" in response.text


async def test_export_import_round_trip_over_the_api(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    await client.post(
        "/api/v1/devices", json=_payload(grow_id=grow["grow_id"], zone_id=grow["zone_id"])
    )
    document = (await client.get("/api/v1/devices/export")).text
    await client.delete("/api/v1/devices/exhaust-main")

    response = await client.post(
        "/api/v1/devices/import",
        params={"grow_id": grow["grow_id"]},
        content=document,
        headers={"Content-Type": "application/yaml"},
    )
    assert response.json()["created"] == ["exhaust-main"]


# ── Der einzige Schaltpfad ──────────────────────────────────────────────────────


async def test_there_is_exactly_one_switching_path(client: AsyncClient) -> None:
    """Seit WP-012 gibt es genau einen Weg zur Hardware: `POST /devices/{id}/actuate`.

    Er geht durch das Actuation Gateway und damit durch die Safety Policy Engine
    (ADR-0004). Bewusst **kein** `PUT /devices/{id}/state`: ein Setter auf dem Zustand
    liest sich wie ein Direktpfad und würde als solcher benutzt.
    """
    paths = (await client.get("/openapi.json")).json()["paths"]
    device_paths = {path for path in paths if path.startswith("/api/v1/devices")}

    assert "/api/v1/devices/{device_id}/actuate" in device_paths
    for path in device_paths:
        assert "put" not in set(paths[path]), f"{path}: kein PUT auf Geräten"
    assert not any(path.endswith("/state") for path in device_paths)


async def test_actuate_requires_a_reason(client: AsyncClient, grow: dict[str, str]) -> None:
    """Eine Änderung ohne Grund ist nicht erklärbar und damit nicht erlaubt (§2, §56) —
    auch dann nicht, wenn ein Mensch sie auslöst."""
    await client.post("/api/v1/devices", json=_payload(grow_id=grow["grow_id"]))
    response = await client.post("/api/v1/devices/exhaust-main/actuate", json={"output": 60.0})
    assert response.status_code == 422


async def test_actuate_of_an_unknown_device_is_404(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/devices/gibt-es-nicht/actuate",
        json={"output": 60.0, "reason": "Test"},
    )
    assert response.status_code == 404


async def test_status_can_be_filtered_by_grow(client: AsyncClient) -> None:
    """Eine Anlage kann mehrere Grows haben — eine Ansicht, die fremde Geräte zeigt,
    ist irreführend."""
    first = (await client.post("/api/v1/grows", json={"name": "Erster"})).json()
    second = (await client.post("/api/v1/grows", json={"name": "Zweiter"})).json()
    await client.post("/api/v1/devices", json=_payload(id="a-device", grow_id=first["id"]))
    await client.post("/api/v1/devices", json=_payload(id="b-device", grow_id=second["id"]))

    everything = (await client.get("/api/v1/devices/status")).json()
    assert {item["device_id"] for item in everything} == {"a-device", "b-device"}

    only_first = (
        await client.get("/api/v1/devices/status", params={"grow_id": first["id"]})
    ).json()
    assert [item["device_id"] for item in only_first] == ["a-device"]


# ── Verweise ──────────────────────────────────────────────────────────────────


async def test_a_device_with_an_unknown_grow_is_refused(client: AsyncClient) -> None:
    """Vorher lief der Fall in den Fremdschlüssel und kam als 500 zurück."""
    response = await client.post(
        "/api/v1/devices",
        json={
            "id": "fk-grow",
            "name": "Test",
            "type": "exhaust",
            "driver_type": "simulation",
            "control_mode": "percent",
            "grow_id": "gibt-es-nicht",
        },
    )
    assert response.status_code == 422
    assert "gibt-es-nicht" in response.json()["detail"]


async def test_a_device_with_an_unknown_node_is_refused(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/devices",
        json={
            "id": "fk-node",
            "name": "Test",
            "type": "exhaust",
            "driver_type": "simulation",
            "control_mode": "percent",
            "node_id": "node-tippfehler",
        },
    )
    assert response.status_code == 422
    assert "node-tippfehler" in response.json()["detail"]


async def test_moving_a_device_to_an_unknown_zone_is_refused(client: AsyncClient) -> None:
    await client.post(
        "/api/v1/devices",
        json={
            "id": "fk-patch",
            "name": "Test",
            "type": "exhaust",
            "driver_type": "simulation",
            "control_mode": "percent",
        },
    )
    response = await client.patch("/api/v1/devices/fk-patch", json={"zone_id": "keine-zone"})
    assert response.status_code == 422


# ── Löschen mit Historie (WP-043, Spec §29, §41, §51) ───────────────────────────
#
# `device_output` ist die Grundlage der Energie- und Laufzeitrechnung. Vor WP-043 stand am
# Endpunkt gar nichts dazu, und die Historie ging mit; seit WP-446 hat die Tabelle keinen
# Fremdschlüssel mehr, die Historie bleibt.


async def _device_with_history(client: AsyncClient, session: AsyncSession, count: int = 3) -> str:
    from datetime import UTC, datetime, timedelta

    from devices.models import DeviceOutput

    await client.post(
        "/api/v1/devices",
        json={
            "id": "mit-historie",
            "name": "Abluft",
            "type": "exhaust",
            "driver_type": "simulation",
            "control_mode": "percent",
        },
    )
    now = datetime.now(UTC)
    for index in range(count):
        session.add(
            DeviceOutput(
                time=now - timedelta(minutes=index),
                device_id="mit-historie",
                power=True,
                output=50.0,
                energy_wh=1.0,
            )
        )
    await session.commit()
    return "mit-historie"


async def test_a_device_without_history_is_deleted_right_away(client: AsyncClient) -> None:
    await client.post(
        "/api/v1/devices",
        json={
            "id": "frisch",
            "name": "Frisch",
            "type": "exhaust",
            "driver_type": "simulation",
            "control_mode": "percent",
        },
    )
    assert (await client.delete("/api/v1/devices/frisch")).status_code == 204


async def test_deleting_a_device_with_history_is_refused(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    device_id = await _device_with_history(client, committed_session, count=5)
    response = await client.delete(f"/api/v1/devices/{device_id}")

    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "5 Ausgangswerte" in detail
    assert "stilllegen" in detail, "der Weg, der die Daten behält"


async def test_force_deletes_the_device_but_keeps_its_history(
    client: AsyncClient, committed_session: AsyncSession, session: AsyncSession
) -> None:
    from sqlalchemy import func, select

    from devices.models import DeviceOutput

    device_id = await _device_with_history(client, committed_session, count=2)
    assert (await client.delete(f"/api/v1/devices/{device_id}?force=true")).status_code == 204

    remaining = await session.scalar(
        select(func.count()).select_from(DeviceOutput).where(DeviceOutput.device_id == device_id)
    )
    assert remaining == 2, "WP-446: die Energiehistorie überlebt das Löschen des Geräts"


async def test_the_audit_log_survives_a_forced_delete(
    client: AsyncClient, committed_session: AsyncSession, session: AsyncSession
) -> None:
    """Spec §56: das Audit Log hängt bewusst **nicht** per Fremdschlüssel am Gerät. Wer
    ein Gerät löscht, löscht nicht die Belege darüber, was es getan hat."""
    from datetime import UTC, datetime

    from sqlalchemy import func, select

    from automation.models import ActorType, AuditEntry, SubjectType

    device_id = await _device_with_history(client, committed_session, count=1)
    committed_session.add(
        AuditEntry(
            occurred_at=datetime.now(UTC),
            actor_type=ActorType.USER,
            subject_type=SubjectType.DEVICE,
            subject_id=device_id,
            action="set_output",
            reason="Test",
        )
    )
    await committed_session.commit()

    await client.delete(f"/api/v1/devices/{device_id}?force=true")

    entries = await session.scalar(
        select(func.count()).select_from(AuditEntry).where(AuditEntry.subject_id == device_id)
    )
    assert entries == 1


async def test_the_status_reports_the_configured_limits_not_just_the_capabilities(
    client: AsyncClient,
) -> None:
    """Regression für WP-041a.

    Bis dahin gab `GET /devices/status` nur `capabilities` (die Fähigkeiten des
    **Treibers**) und `effective_*` aus. Das Bearbeitungsformular füllte sich daraus —
    und zeigte bei einem Gerät mit `max_output = 80` an einem Treiber, der 100 kann, die
    100. Speichern hob die Grenze dann still auf 100. Ein angezeigter Wert, der nicht der
    bearbeitete ist, ist schlimmer als ein fehlender.
    """
    await client.post(
        "/api/v1/devices",
        json={
            "id": "grenzen",
            "name": "Mit Grenzen",
            "type": "exhaust",
            "driver_type": "simulation",
            "control_mode": "percent",
            "min_output": 10.0,
            "max_output": 80.0,
        },
    )
    body = (await client.get("/api/v1/devices/status")).json()
    device = next(item for item in body if item["device_id"] == "grenzen")

    assert device["min_output"] == 10.0
    assert device["max_output"] == 80.0
    assert device["capabilities"]["max_output"] == 100.0, "der Treiber kann mehr"
    assert device["effective_max_output"] == 80.0, "wirksam ist der Schnitt"


async def test_the_single_device_view_reports_them_too(client: AsyncClient) -> None:
    """Beide Wege müssen dasselbe liefern — sonst hängt es davon ab, wie die Oberfläche
    geladen hat."""
    await client.post(
        "/api/v1/devices",
        json={
            "id": "grenzen-einzeln",
            "name": "Einzeln",
            "type": "exhaust",
            "driver_type": "simulation",
            "control_mode": "percent",
            "max_output": 70.0,
        },
    )
    body = (await client.get("/api/v1/devices/grenzen-einzeln")).json()
    assert body["max_output"] == 70.0


async def test_neuer_luftbefeuchter_bekommt_die_vorgabe_der_mindestschaltzeit(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """WP-444: ohne Angabe 600 s; ausdrücklich 0 schaltet die Sperre ab."""
    basis = _payload(
        grow_id=grow["grow_id"],
        type="humidifier",
        role="humidifier",
        control_mode="on_off",
        driver_config={},
    )
    vorgabe = await client.post("/api/v1/devices", json={**basis, "id": "bef-vorgabe"})
    aus = await client.post(
        "/api/v1/devices", json={**basis, "id": "bef-null", "min_switch_interval_s": 0}
    )
    assert vorgabe.status_code == 201, vorgabe.text
    assert vorgabe.json()["min_switch_interval_s"] == 600
    assert aus.json()["min_switch_interval_s"] == 0


async def test_neuer_prozent_luftbefeuchter_bekommt_ebenfalls_die_mindestschaltzeit(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    """WP-539: ein AC-Infinity-Befeuchter im Prozent-Modus flatterte ohne Sperre im
    Minutentakt zwischen 0 und Stufe 1."""
    basis = _payload(
        grow_id=grow["grow_id"],
        type="humidifier",
        role="humidifier",
        control_mode="percent",
        driver_config={},
    )
    vorgabe = await client.post("/api/v1/devices", json={**basis, "id": "bef-prozent"})
    assert vorgabe.status_code == 201, vorgabe.text
    assert vorgabe.json()["min_switch_interval_s"] == 600


async def test_andere_rollen_im_prozent_modus_bekommen_keine_vorgabe(
    client: AsyncClient, grow: dict[str, str]
) -> None:
    basis = _payload(
        grow_id=grow["grow_id"],
        type="exhaust",
        role="exhaust",
        control_mode="percent",
        driver_config={},
    )
    antwort = await client.post("/api/v1/devices", json={**basis, "id": "abl-prozent"})
    assert antwort.json()["min_switch_interval_s"] == 0
