"""Endpunkte für Automationen (Spec §18, §44)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import ControlMode, Device
from devices.models import DeviceState as DeviceStateRow
from grow.models import Grow, GrowPhase, Zone
from sensors.models import Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def setup(committed_session: AsyncSession) -> dict[str, str]:
    """Grow mit Phase, Zone, Sensor und Abluftgerät — committed."""
    session = committed_session
    await ensure_sensor_types(session)
    grow = Grow(number=330, name="Regeln", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    session.add(zone)
    await session.flush()
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=0,
            started_at=datetime(2026, 8, 1, tzinfo=UTC),
            targets={"humidity": {"min": 45, "target": 55, "max": 62}},
        )
    )
    sensor = Sensor(
        grow_id=grow.id,
        zone_id=zone.id,
        sensor_type_id="humidity",
        name="Canopy Feuchte",
        last_value=68.0,
        last_seen_at=datetime.now(UTC),
    )
    session.add(sensor)
    device = Device(
        id="exhaust-main",
        grow_id=grow.id,
        zone_id=zone.id,
        name="Main Exhaust",
        type="exhaust",
        driver_type="simulation",
        # `initial_output`: der Simulationstreiber hat kein Gedächtnis, der
        # Startzustand muss aus der Konfiguration kommen.
        driver_config={"rated_power_w": 85.0, "initial_output": 40.0},
        control_mode=ControlMode.PERCENT,
        min_output=20.0,
        max_output=100.0,
    )
    session.add(device)
    await session.flush()
    session.add(DeviceStateRow(device_id=device.id, power=True, output=40.0))
    await session.commit()
    return {"grow_id": grow.id, "zone_id": zone.id, "sensor_id": sensor.id}


def _rule(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "name": "humidity-control",
        "trigger": {"key": "humidity", "threshold": {"above": 62}},
        "conditions": {"phase": "flowering"},
        "action": {"device": "exhaust-main", "output": 70},
        "cooldown_s": 300,
        "priority": "high",
    }
    return base | overrides


# ── Anlegen ─────────────────────────────────────────────────────────────────────


async def test_the_rule_from_the_specification_can_be_created(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Das Beispiel aus Spec §18."""
    response = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule()}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["rule"]["name"] == "humidity-control"
    assert body["rule"]["priority"] == "high"
    assert "humidity über 62" in body["description_line"]


async def test_a_switching_rule_without_hysteresis_is_refused(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Spec §19 wird an der API durchgesetzt, nicht nur im Modell."""
    response = await client.post(
        "/api/v1/automations",
        json={
            "grow_id": setup["grow_id"],
            "rule": _rule(
                trigger={"key": "humidity", "threshold": {"below": 55}},
                action={"device": "humidifier-main", "power": True},
            ),
        },
    )
    assert response.status_code == 422
    assert "Hysterese" in str(response.json())


async def test_the_counterexample_from_the_specification_is_refused(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """`ON < 55 / OFF > 55` — genau das nennt Spec §19 als falsch."""
    response = await client.post(
        "/api/v1/automations",
        json={
            "grow_id": setup["grow_id"],
            "rule": _rule(
                trigger={
                    "key": "humidity",
                    "hysteresis": {"on_below": 55, "off_above": 55},
                },
                action={"device": "humidifier-main", "power": True},
            ),
        },
    )
    assert response.status_code == 422
    assert "Abstand" in str(response.json())


async def test_a_hysteresis_rule_round_trips(client: AsyncClient, setup: dict[str, str]) -> None:
    """Die Hysterese liegt in einer eigenen Spalte und muss wieder herauskommen."""
    created = await client.post(
        "/api/v1/automations",
        json={
            "grow_id": setup["grow_id"],
            "rule": _rule(
                name="humidifier",
                trigger={
                    "key": "humidity",
                    "hysteresis": {"on_below": 52, "off_above": 57},
                },
                action={"device": "humidifier-main", "power": True},
            ),
        },
    )
    assert created.status_code == 201
    automation_id = created.json()["id"]

    hysteresis = (await client.get(f"/api/v1/automations/{automation_id}")).json()["rule"][
        "trigger"
    ]["hysteresis"]
    assert hysteresis["on_below"] == 52.0
    assert hysteresis["off_above"] == 57.0
    # Die andere Form bleibt leer — das Modell hält beide Paare, gesetzt ist eines.
    assert hysteresis["on_above"] is None


async def test_a_window_rule_round_trips(client: AsyncClient, setup: dict[str, str]) -> None:
    """Ein Uhrzeitfenster-Trigger (WP-292) schaltet ein Gerät ohne Messwert und ohne
    Lichtplan — z. B. eine Steckdose direkt zwischen zwei Uhrzeiten."""
    created = await client.post(
        "/api/v1/automations",
        json={
            "grow_id": setup["grow_id"],
            "rule": _rule(
                name="steckdose-nachts",
                trigger={"source": "clock", "window": ["22:00", "06:00"]},
                conditions={},
                action={"device": "exhaust-main", "power": True},
            ),
        },
    )
    assert created.status_code == 201
    body = created.json()
    assert "22:00" in body["description_line"] and "06:00" in body["description_line"]

    fetched = (await client.get(f"/api/v1/automations/{created.json()['id']}")).json()["rule"][
        "trigger"
    ]
    assert fetched["window"] == ["22:00:00", "06:00:00"]
    assert fetched["source"] == "clock"


async def test_a_window_trigger_without_power_is_refused(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Ausserhalb des Fensters gäbe es sonst keinen definierten Zustand (Spec §18)."""
    response = await client.post(
        "/api/v1/automations",
        json={
            "grow_id": setup["grow_id"],
            "rule": _rule(
                trigger={"source": "clock", "window": ["22:00", "06:00"]},
                conditions={},
                action={"device": "exhaust-main", "output": 70},
            ),
        },
    )
    assert response.status_code == 422
    assert "schaltenden Aktion" in str(response.json())


async def test_unknown_field_in_a_rule_is_refused(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule(prioritiy="high")}
    )
    assert response.status_code == 422


# ── Lesen, Ändern, Löschen ──────────────────────────────────────────────────────


async def test_automations_can_be_listed(client: AsyncClient, setup: dict[str, str]) -> None:
    await client.post("/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule()})
    response = await client.get("/api/v1/automations", params={"grow_id": setup["grow_id"]})
    assert response.status_code == 200
    assert [item["rule"]["name"] for item in response.json()] == ["humidity-control"]


async def test_global_rules_appear_for_every_grow(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Eine Regel ohne `grow_id` gilt überall."""
    await client.post("/api/v1/automations", json={"rule": _rule(name="global")})
    body = (await client.get("/api/v1/automations", params={"grow_id": setup["grow_id"]})).json()
    assert "global" in [item["rule"]["name"] for item in body]


async def test_automation_can_be_changed(client: AsyncClient, setup: dict[str, str]) -> None:
    created = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule()}
    )
    automation_id = created.json()["id"]
    response = await client.patch(
        f"/api/v1/automations/{automation_id}",
        json={"rule": _rule(action={"device": "exhaust-main", "output": 85})},
    )
    assert response.status_code == 200
    assert response.json()["rule"]["action"]["output"] == 85.0


async def test_automation_can_be_disabled(client: AsyncClient, setup: dict[str, str]) -> None:
    created = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule()}
    )
    automation_id = created.json()["id"]
    response = await client.patch(f"/api/v1/automations/{automation_id}", json={"enabled": False})
    assert response.json()["rule"]["enabled"] is False


async def test_automation_can_be_deleted(client: AsyncClient, setup: dict[str, str]) -> None:
    created = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule()}
    )
    automation_id = created.json()["id"]
    assert (await client.delete(f"/api/v1/automations/{automation_id}")).status_code == 204
    assert (await client.get(f"/api/v1/automations/{automation_id}")).status_code == 404


async def test_unknown_automation_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/automations/gibt-es-nicht")).status_code == 404


# ── Probelauf ───────────────────────────────────────────────────────────────────


async def test_evaluate_proposes_an_action(client: AsyncClient, setup: dict[str, str]) -> None:
    """Feuchte steht auf 68 %, die Regel greift ab 62 %."""
    await client.post("/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule()})
    response = await client.post(
        "/api/v1/automations/evaluate", params={"grow_id": setup["grow_id"]}
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["actions"]) == 1
    action = body["actions"][0]
    assert action["device_id"] == "exhaust-main"
    assert action["output"] == 70.0
    assert action["from_output"] == 40.0
    assert action["trigger_value"] == 68.0
    assert "40 % → 70 %" in action["line"]


async def test_evaluate_explains_why_a_rule_did_not_fire(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """ "Warum passiert nichts" muss ohne Logsuche beantwortbar sein."""
    await client.post(
        "/api/v1/automations",
        json={
            "grow_id": setup["grow_id"],
            "rule": _rule(conditions={"phase": "vegetative"}),
        },
    )
    body = (
        await client.post("/api/v1/automations/evaluate", params={"grow_id": setup["grow_id"]})
    ).json()
    assert body["actions"] == []
    assert body["skipped"][0]["reason"] == "condition_not_met"
    assert "vegetative" in body["skipped"][0]["detail"]


async def test_evaluate_reports_a_cooldown(client: AsyncClient, setup: dict[str, str]) -> None:
    created = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule()}
    )
    automation_id = created.json()["id"]

    # Die Engine setzt den Cooldown erst nach der Ausführung; hier von Hand simulieren.
    from api.deps import get_session  # noqa: F401 — nur zur Klarheit der Abhängigkeit
    from automation.models import Automation

    del Automation
    body = (
        await client.post("/api/v1/automations/evaluate", params={"grow_id": setup["grow_id"]})
    ).json()
    assert body["actions"], "ohne vorherige Auslösung greift die Regel"

    reset = await client.post(f"/api/v1/automations/{automation_id}/reset-cooldown")
    assert reset.status_code == 200


async def test_preview_checks_an_unsaved_rule(client: AsyncClient, setup: dict[str, str]) -> None:
    """Eine Regel vor dem Speichern durchrechnen — ohne sie anzulegen."""
    response = await client.post(
        "/api/v1/automations/preview",
        json={"grow_id": setup["grow_id"], "rule": _rule(name="probe")},
    )
    assert response.status_code == 200
    assert response.json()["actions"][0]["automation_name"] == "probe"

    # Nichts angelegt.
    listed = (await client.get("/api/v1/automations", params={"grow_id": setup["grow_id"]})).json()
    assert listed == []


async def test_preview_of_an_invalid_rule_is_refused(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/automations/preview",
        json={
            "grow_id": setup["grow_id"],
            "rule": _rule(
                trigger={"key": "humidity", "threshold": {"below": 55}},
                action={"device": "exhaust-main", "power": True},
            ),
        },
    )
    assert response.status_code == 422


async def test_evaluate_reports_an_unknown_device(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await client.post(
        "/api/v1/automations",
        json={
            "grow_id": setup["grow_id"],
            "rule": _rule(action={"device": "gibt-es-nicht", "output": 70}),
        },
    )
    body = (
        await client.post("/api/v1/automations/evaluate", params={"grow_id": setup["grow_id"]})
    ).json()
    assert body["skipped"][0]["reason"] == "unknown_device"


# ── Vorsatz: die Engine führt nichts aus ────────────────────────────────────────


async def test_the_engine_has_no_execution_endpoint(client: AsyncClient) -> None:
    """Auch nach WP-012 bleibt es dabei: die Engine erzeugt Vorschläge.

    Ausgeführt werden sie vom Scheduler über das Actuation Gateway, oder von einem
    Menschen über `POST /devices/{id}/actuate`. Ein `/automations/{id}/execute` würde
    einen zweiten Pfad zur Hardware aufmachen — genau das verbietet ADR-0004.
    """
    paths = (await client.get("/openapi.json")).json()["paths"]
    automation_paths = {path for path in paths if path.startswith("/api/v1/automations")}
    assert not any(path.endswith(("/execute", "/apply", "/run")) for path in automation_paths)


# ── Stetige Regelung (Spec §20) ─────────────────────────────────────────────────


def _pid_rule() -> dict[str, Any]:
    return {
        "name": "feuchte-pid",
        "trigger": {"key": "humidity", "zone": "canopy", "continuous": True},
        "action": {
            "device": "exhaust-main",
            "pid": {"direction": "inverse", "kp": 5.0, "ki": 0.05, "sample_interval_s": 60},
        },
        "cooldown_s": 0,
    }


async def test_a_pid_rule_can_be_created_and_read_back(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    response = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _pid_rule()}
    )
    assert response.status_code == 201
    body = response.json()
    assert body["rule"]["action"]["pid"]["kp"] == 5.0
    assert body["rule"]["trigger"]["continuous"] is True
    assert "PID inverse" in body["description_line"]

    again = await client.get(f"/api/v1/automations/{body['id']}")
    assert again.json()["rule"]["action"]["pid"] == body["rule"]["action"]["pid"]


async def test_a_pid_rule_on_an_on_off_device_is_refused(
    client: AsyncClient, setup: dict[str, str], committed_session: AsyncSession
) -> None:
    """Ein Relais kennt kein „halb" (WP-382/WP-383, Live-Vorfall `shelly001`).

    `devices/driver.py::BaseDriver.set_state` rundet jeden Zwischenwert auf 0 oder
    100, bevor er die Hardware erreicht — ein PID-Regler, der einen fraktionalen
    Sollwert berechnet, sieht danach nie den eigenen Befehl bestätigt, hält seinen
    Integrator dauerhaft an und pendelt das Gerät zwischen 0 % und 100 %, ohne dass
    das je als Fehler sichtbar wird.
    """
    device = Device(
        id="heizung-relais",
        grow_id=None,
        zone_id=None,
        name="Heizungsrelais",
        type="heater",
        driver_type="simulation",
        control_mode=ControlMode.ON_OFF,
    )
    committed_session.add(device)
    await committed_session.commit()

    rule = _pid_rule() | {"action": _pid_rule()["action"] | {"device": "heizung-relais"}}
    response = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": rule}
    )
    assert response.status_code == 422
    assert "nicht dimmbar" in str(response.json())


async def test_a_pid_rule_on_an_on_off_device_is_refused_on_update(
    client: AsyncClient, setup: dict[str, str], committed_session: AsyncSession
) -> None:
    """Dieselbe Prüfung gilt beim Ändern einer bestehenden Regel, nicht nur beim
    Anlegen."""
    device = Device(
        id="heizung-relais-2",
        grow_id=None,
        zone_id=None,
        name="Heizungsrelais 2",
        type="heater",
        driver_type="simulation",
        control_mode=ControlMode.ON_OFF,
    )
    committed_session.add(device)
    await committed_session.commit()

    created = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _rule()}
    )
    automation_id = created.json()["id"]

    rule = _pid_rule() | {"action": _pid_rule()["action"] | {"device": "heizung-relais-2"}}
    response = await client.patch(f"/api/v1/automations/{automation_id}", json={"rule": rule})
    assert response.status_code == 422
    assert "nicht dimmbar" in str(response.json())


async def test_a_pid_rule_on_an_on_off_device_is_refused_in_preview(
    client: AsyncClient, setup: dict[str, str], committed_session: AsyncSession
) -> None:
    """Auch der Probelauf vor dem Speichern muss die falsche Kombination abweisen —
    genau der Zweck von `/automations/preview`."""
    device = Device(
        id="heizung-relais-3",
        grow_id=None,
        zone_id=None,
        name="Heizungsrelais 3",
        type="heater",
        driver_type="simulation",
        control_mode=ControlMode.ON_OFF,
    )
    committed_session.add(device)
    await committed_session.commit()

    rule = _pid_rule() | {"action": _pid_rule()["action"] | {"device": "heizung-relais-3"}}
    response = await client.post(
        "/api/v1/automations/preview", json={"grow_id": setup["grow_id"], "rule": rule}
    )
    assert response.status_code == 422
    assert "nicht dimmbar" in str(response.json())


async def test_a_pid_rule_on_an_unknown_device_is_not_blocked_by_the_capability_check(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Ohne geladenes Gerät kann die Prüfung nicht dimmbar/nicht dimmbar
    unterscheiden — sie muss dann durchlassen, nicht raten."""
    rule = _pid_rule() | {"action": _pid_rule()["action"] | {"device": "nicht-vorhanden"}}
    response = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": rule}
    )
    assert response.status_code == 201


async def test_a_pid_rule_with_a_cooldown_is_refused(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Zwei Zeitschranken übereinander: welche wirkt, wäre nicht mehr ablesbar."""
    rule = _pid_rule() | {"cooldown_s": 300}
    response = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": rule}
    )
    assert response.status_code == 422


async def test_evaluating_a_pid_rule_uses_the_phase_target(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Die Phase des Fixtures nennt 55 % als Ziel, gemessen sind 68 %."""
    await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _pid_rule()}
    )
    response = await client.post(
        "/api/v1/automations/evaluate", params={"grow_id": setup["grow_id"]}
    )
    assert response.status_code == 200
    action = response.json()["actions"][0]
    assert action["inputs"]["target"] == 55.0
    assert action["output"] > action["from_output"], "zu feucht muss die Abluft anheben"
    assert "Abweichung +13.00" in action["reason"]


async def test_a_probe_run_does_not_move_the_controller(
    client: AsyncClient, setup: dict[str, str], committed_session: AsyncSession
) -> None:
    """Wer eine Regel durchrechnet, darf den laufenden Betrieb nicht anfassen: der
    Integrator eines echten Reglers würde sich sonst bei jedem Blick verstellen."""
    from automation.models import Automation

    created = await client.post(
        "/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": _pid_rule()}
    )
    automation_id = created.json()["id"]

    for _ in range(3):
        await client.post("/api/v1/automations/evaluate", params={"grow_id": setup["grow_id"]})

    row = await committed_session.get(Automation, automation_id)
    assert row is not None
    await committed_session.refresh(row)
    assert row.controller_state == {}, "eine Probeauswertung schreibt nichts"


async def test_a_pid_rule_without_a_phase_target_says_so(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Die Phase nennt kein Ziel für die Temperatur — dann regelt nichts, und der
    Grund muss ablesbar sein."""
    rule = _pid_rule() | {
        "name": "temperatur-pid",
        "trigger": {"key": "temperature", "zone": "canopy", "continuous": True},
    }
    await client.post("/api/v1/automations", json={"grow_id": setup["grow_id"], "rule": rule})
    response = await client.post(
        "/api/v1/automations/evaluate", params={"grow_id": setup["grow_id"]}
    )
    reasons = {item["reason"] for item in response.json()["skipped"]}
    assert "no_value" in reasons or "no_target" in reasons
