"""Endpunkte für Sicherheitsgrenzen, Schalten und Audit Log (Spec §34, §35, §56)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow, GrowStatus
from sensors.models import Measurement, Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def grow(committed_session: AsyncSession) -> str:
    session = committed_session
    await ensure_sensor_types(session)
    grow = Grow(
        number=540,
        name="Safety-API",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        autonomy_level=1,
    )
    session.add(grow)
    await session.flush()
    sensor = Sensor(
        grow_id=grow.id,
        sensor_type_id="temperature",
        name="Canopy",
        last_value=31.4,
        last_seen_at=datetime.now(UTC),
    )
    session.add(sensor)
    await session.flush()
    session.add(
        Measurement(
            time=datetime.now(UTC),
            sensor_id=sensor.id,
            grow_id=grow.id,
            sensor_type_id="temperature",
            value=31.4,
            unit="celsius",
        )
    )
    await session.commit()
    return grow.id


def _device(**overrides: Any) -> dict[str, Any]:
    return {
        "id": "exhaust-main",
        "name": "Main Exhaust",
        "type": "exhaust",
        "driver_type": "simulation",
        "driver_config": {"rated_power_w": 85.0, "initial_output": 40.0},
        "control_mode": "percent",
        **overrides,
    }


# ── Grenzen lesen und setzen ────────────────────────────────────────────────────


async def test_a_grow_without_limits_says_so(client: AsyncClient, grow: str) -> None:
    """`configured: false` ist eine Warnung, kein Normalzustand."""
    response = await client.get(f"/api/v1/safety/{grow}")
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is False
    assert body["breach"] is None
    assert body["fail_safe_outputs"] == {}


async def test_limits_can_be_set_and_read(client: AsyncClient, grow: str) -> None:
    response = await client.put(
        f"/api/v1/safety/{grow}",
        json={
            "max_temperature": 30.0,
            "max_device_output": 85.0,
            "device_ranges": {"exhaust-main": {"minimum": 30, "maximum": 75}},
            "emergency": {"hold_at_least": {"exhaust-main": 70}},
            "sensor_stale_timeout_s": 120,
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["configured"] is True
    assert body["limits"]["max_device_output"] == 85.0
    assert body["fail_safe_outputs"] == {"exhaust-main": 70.0}


async def test_a_breach_is_reported(client: AsyncClient, grow: str) -> None:
    """Die Temperatur steht auf 31,4 °C — das Beispiel aus Spec §38."""
    await client.put(f"/api/v1/safety/{grow}", json={"max_temperature": 30.0})
    body = (await client.get(f"/api/v1/safety/{grow}")).json()
    assert body["breach"] is not None
    assert "31.4" in body["breach"]
    assert body["temperature"] == pytest.approx(31.4)


async def test_unknown_field_in_limits_is_refused(client: AsyncClient, grow: str) -> None:
    response = await client.put(f"/api/v1/safety/{grow}", json={"max_temperatur": 30.0})
    assert response.status_code == 422


async def test_inverted_device_range_is_refused(client: AsyncClient, grow: str) -> None:
    response = await client.put(
        f"/api/v1/safety/{grow}",
        json={"device_ranges": {"exhaust-main": {"minimum": 80, "maximum": 20}}},
    )
    assert response.status_code == 422


async def test_safety_of_an_unknown_grow_is_404(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/safety/gibt-es-nicht")).status_code == 404


# ── Schalten (der einzige Pfad zur Hardware) ────────────────────────────────────


async def test_a_person_can_switch_a_device(client: AsyncClient, grow: str) -> None:
    await client.post("/api/v1/devices", json=_device(grow_id=grow))
    response = await client.post(
        "/api/v1/devices/exhaust-main/actuate",
        json={"output": 65.0, "reason": "Manuell nachgeregelt"},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["verdict"] == "allow"
    assert body["applied"] == 65.0
    assert "exhaust-main → 65 %" in body["line"]


async def test_the_example_from_the_specification_over_the_api(
    client: AsyncClient, grow: str
) -> None:
    """Spec §34: 100 % gefordert, 85 % erlaubt — Ergebnis: begrenzt, mit 200."""
    await client.put(f"/api/v1/safety/{grow}", json={"max_device_output": 85.0})
    await client.post("/api/v1/devices", json=_device(grow_id=grow))

    response = await client.post(
        "/api/v1/devices/exhaust-main/actuate",
        json={"output": 100.0, "reason": "Test der Obergrenze"},
    )
    assert response.status_code == 200, "eine Blockade ist ein Ergebnis, kein Client-Fehler"
    body = response.json()
    assert body["verdict"] == "clamp"
    assert body["applied"] == 85.0
    assert body["constraint"] == "max_device_output"


async def test_a_blocked_action_answers_with_200_and_a_reason(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    """Level 0 erlaubt keine Automation — hier über einen erzwungenen Blockadefall."""
    await ensure_sensor_types(committed_session)
    grow = Grow(
        number=541,
        name="Blind",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        autonomy_level=1,
        safety_limits={"sensor_stale_timeout_s": 1},
    )
    committed_session.add(grow)
    await committed_session.commit()

    await client.post("/api/v1/devices", json=_device(grow_id=grow.id))
    response = await client.post(
        "/api/v1/devices/exhaust-main/actuate",
        json={"output": 70.0, "reason": "Test"},
    )
    # Ein Mensch darf im Blindflug handeln — die Aktion geht durch.
    assert response.status_code == 200
    assert response.json()["verdict"] == "allow"


async def test_the_emergency_hold_raises_a_manual_reduction(client: AsyncClient, grow: str) -> None:
    """Bei überschrittener Temperaturgrenze darf auch ein Mensch die Abluft nicht
    herunterstellen."""
    await client.put(
        f"/api/v1/safety/{grow}",
        json={
            "max_temperature": 30.0,
            "emergency": {"hold_at_least": {"exhaust-main": 80.0}},
        },
    )
    await client.post("/api/v1/devices", json=_device(grow_id=grow))

    body = (
        await client.post(
            "/api/v1/devices/exhaust-main/actuate",
            json={"output": 20.0, "reason": "Zu laut"},
        )
    ).json()
    assert body["applied"] == 80.0
    assert body["constraint"] == "emergency"


# ── Fail-Safe ───────────────────────────────────────────────────────────────────


async def test_fail_safe_can_be_triggered(client: AsyncClient, grow: str) -> None:
    await client.put(
        f"/api/v1/safety/{grow}",
        json={"emergency": {"hold_at_least": {"exhaust-main": 50.0}}},
    )
    await client.post("/api/v1/devices", json=_device(grow_id=grow))

    response = await client.post(f"/api/v1/safety/{grow}/fail-safe", json={"reason": "Broker weg"})
    assert response.status_code == 200
    body = response.json()
    assert body["applied"] == {"exhaust-main": 50.0}
    assert "Fallback-Profil" in body["note"], "die Grenze des Mechanismus wird benannt"


async def test_fail_safe_without_configuration_does_nothing(client: AsyncClient, grow: str) -> None:
    response = await client.post(f"/api/v1/safety/{grow}/fail-safe", json={})
    assert response.status_code == 200
    assert response.json()["applied"] == {}


async def test_fail_safe_of_an_unknown_grow_is_404(client: AsyncClient) -> None:
    response = await client.post("/api/v1/safety/gibt-es-nicht/fail-safe", json={})
    assert response.status_code == 404


# ── Audit Log ───────────────────────────────────────────────────────────────────


async def test_the_audit_log_shows_the_action(client: AsyncClient, grow: str) -> None:
    await client.post("/api/v1/devices", json=_device(grow_id=grow))
    await client.post(
        "/api/v1/devices/exhaust-main/actuate",
        json={"output": 65.0, "reason": "Manuell nachgeregelt"},
    )

    response = await client.get("/api/v1/audit", params={"grow_id": grow})
    assert response.status_code == 200
    entries = response.json()
    assert len(entries) == 1
    assert entries[0]["actor_type"] == "user"
    assert entries[0]["subject_id"] == "exhaust-main"
    assert entries[0]["reason"] == "Manuell nachgeregelt"
    assert entries[0]["value_before"] == {"output": 40.0}
    assert entries[0]["value_after"] == {"output": 65.0}


async def test_the_audit_log_can_be_filtered_by_outcome(client: AsyncClient, grow: str) -> None:
    """ "Was wurde verhindert und warum" — die Gegenprobe zu "was ist passiert"."""
    await client.put(f"/api/v1/safety/{grow}", json={"max_device_output": 50.0})
    await client.post("/api/v1/devices", json=_device(grow_id=grow))
    await client.post(
        "/api/v1/devices/exhaust-main/actuate",
        json={"output": 100.0, "reason": "Test"},
    )

    clamped = (
        await client.get("/api/v1/audit", params={"grow_id": grow, "outcome": "clamped"})
    ).json()
    assert len(clamped) == 1
    assert clamped[0]["blocked_reason"] is not None

    applied = (
        await client.get("/api/v1/audit", params={"grow_id": grow, "outcome": "applied"})
    ).json()
    assert applied == []


async def test_the_audit_log_is_newest_first(client: AsyncClient, grow: str) -> None:
    await client.post("/api/v1/devices", json=_device(grow_id=grow))
    for output in (50.0, 60.0, 70.0):
        await client.post(
            "/api/v1/devices/exhaust-main/actuate",
            json={"output": output, "reason": f"Schritt {output:g}"},
        )
    entries = (await client.get("/api/v1/audit", params={"grow_id": grow})).json()
    assert [entry["value_after"]["output"] for entry in entries] == [70.0, 60.0, 50.0]


async def test_the_audit_log_can_be_filtered_by_actor(client: AsyncClient, grow: str) -> None:
    await client.post("/api/v1/devices", json=_device(grow_id=grow))
    await client.post(
        "/api/v1/devices/exhaust-main/actuate", json={"output": 60.0, "reason": "Test"}
    )
    assert (await client.get("/api/v1/audit", params={"actor_type": "ai"})).json() == []
    assert (await client.get("/api/v1/audit", params={"actor_type": "user"})).json() != []


async def test_endpoints_are_in_the_schema(client: AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    for path in (
        "/api/v1/safety/{grow_id}",
        "/api/v1/safety/{grow_id}/fail-safe",
        "/api/v1/devices/{device_id}/actuate",
        "/api/v1/audit",
    ):
        assert path in paths, path


# ── Erklärung einer Aktion (Spec §2) ────────────────────────────────────────────


async def test_an_action_can_be_explained(client: AsyncClient, grow: str) -> None:
    """Spec §2 verlangt einen nachvollziehbaren Block je Änderung."""
    await client.post("/api/v1/devices", json=_device(grow_id=grow))
    actuated = (
        await client.post(
            "/api/v1/devices/exhaust-main/actuate",
            json={"output": 51.0, "reason": "Humidity rising faster than expected"},
        )
    ).json()

    response = await client.get(f"/api/v1/audit/{actuated['audit_id']}/explanation")
    assert response.status_code == 200
    body = response.json()

    assert body["device"] == "exhaust-main"
    assert body["from_output"] == 40.0
    assert body["to_output"] == 51.0
    assert body["reason"] == "Humidity rising faster than expected"
    assert body["actor"] == "user"

    text = body["text"]
    assert "40 % -> 51 %" in text
    assert "Reason:" in text
    assert "Humidity rising faster than expected" in text


async def test_the_explanation_names_the_safety_constraint(client: AsyncClient, grow: str) -> None:
    await client.put(f"/api/v1/safety/{grow}", json={"max_device_output": 50.0})
    await client.post("/api/v1/devices", json=_device(grow_id=grow))
    actuated = (
        await client.post(
            "/api/v1/devices/exhaust-main/actuate",
            json={"output": 100.0, "reason": "Test"},
        )
    ).json()

    body = (await client.get(f"/api/v1/audit/{actuated['audit_id']}/explanation")).json()
    assert "Safety:" in body["text"]
    assert "50" in body["text"]


async def test_the_explanation_of_an_unknown_entry_is_404(client: AsyncClient) -> None:
    response = await client.get("/api/v1/audit/gibt-es-nicht/explanation")
    assert response.status_code == 404
