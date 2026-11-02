"""Endpunkte des Automatisierungs-Wizards (WP-299)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import ControlMode, Device, DeviceRole
from grow.models import Grow, GrowPhase
from sensors.models import Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def ready(committed_session: AsyncSession) -> None:
    await ensure_sensor_types(committed_session)


@pytest.fixture
async def setup(committed_session: AsyncSession) -> dict[str, str]:
    """Grow mit laufender Phase (Zielwerte, Lichtplan) und den beiden Pflichtrollen."""
    session = committed_session
    await ensure_sensor_types(session)
    grow = Grow(
        number=340,
        name="Wizard",
        started_at=date(2026, 8, 1),
        safety_limits={"max_temperature": 30.0, "min_temperature": 15.0, "max_humidity": 75.0},
    )
    session.add(grow)
    await session.flush()
    for sensor_type, value in (("temperature", 24.0), ("humidity", 55.0)):
        session.add(
            Sensor(
                grow_id=grow.id,
                sensor_type_id=sensor_type,
                name=sensor_type,
                last_value=value,
                last_seen_at=datetime.now(UTC),
            )
        )
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=0,
            started_at=datetime(2026, 8, 1, tzinfo=UTC),
            targets={
                "temperature": {"min": 22, "target": 25, "max": 28},
                "humidity": {"min": 45, "target": 55, "max": 62},
            },
            light_schedule={"on": "12:00", "off": "00:00"},
        )
    )
    for device_id, role in (
        ("exhaust-main", DeviceRole.EXHAUST),
        ("circ-main", DeviceRole.CIRCULATION),
    ):
        session.add(
            Device(
                id=device_id,
                grow_id=grow.id,
                name=device_id,
                type=role.value,
                role=role,
                driver_type="simulation",
                driver_config={"rated_power_w": 60.0},
                control_mode=ControlMode.PERCENT,
            )
        )
    await session.commit()
    return {"grow_id": grow.id}


async def test_suggestions_need_a_phase_and_devices(client: AsyncClient, ready: None) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Leer", "plant_count": 1})).json()
    body = (await client.get(f"/api/v1/automation-wizard/{grow['id']}/suggestions")).json()
    assert body["ok"] is False
    assert body["rules"] == []
    assert body["problems"]


async def test_suggestions_propose_rules_from_phase_and_devices(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    body = (await client.get(f"/api/v1/automation-wizard/{setup['grow_id']}/suggestions")).json()
    assert body["ok"] is True
    assert body["phase_name"] == "flowering"
    assert len(body["rules"]) > 0
    for entry in body["rules"]:
        assert entry["rule"]["name"].startswith("vorschlag:")
        assert not entry["rule"]["name"].startswith("ai:")


async def test_applying_suggestions_creates_ordinary_automations(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    suggested = (
        await client.get(f"/api/v1/automation-wizard/{setup['grow_id']}/suggestions")
    ).json()["rules"]
    assert suggested

    applied = await client.post(
        f"/api/v1/automation-wizard/{setup['grow_id']}/apply",
        json={"rules": [entry["rule"] for entry in suggested]},
    )
    assert applied.status_code == 201, applied.text
    created = applied.json()
    assert len(created) == len(suggested)
    assert all(entry["name"].startswith("vorschlag:") for entry in created)

    listed = (await client.get(f"/api/v1/automations?grow_id={setup['grow_id']}")).json()
    assert len(listed) == len(suggested)


async def test_a_renamed_suggestion_survives_a_later_ai_mode_rebuild_and_stays_unlisted(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Der eigentliche Grund für den Präfixwechsel (siehe `automation/wizard.py`):
    Besitz prüft `ai_mode._drop_synthesized` über ein Metadatenfeld, nicht über den
    Namen — eine übernommene Vorschlags-Regel würde also auch bei `ai:`-Namen
    überleben. Aber `ai_mode.state()` listet jede Regel mit `ai:`-Namen als „das tut
    der Modus gerade" auf, unabhängig vom Besitz. Ohne den Präfixwechsel stünde eine
    übernommene Regel im AI-Modus-Bericht, obwohl der Modus sie nie erzeugt hat."""
    suggested = (
        await client.get(f"/api/v1/automation-wizard/{setup['grow_id']}/suggestions")
    ).json()["rules"]
    applied = await client.post(
        f"/api/v1/automation-wizard/{setup['grow_id']}/apply",
        json={"rules": [suggested[0]["rule"]]},
    )
    assert applied.status_code == 201, applied.text
    kept_name = applied.json()[0]["name"]

    await client.put(f"/api/v1/ai-mode/{setup['grow_id']}", json={"enabled": True})
    await client.post(f"/api/v1/ai-mode/{setup['grow_id']}/rebuild")

    listed = (await client.get(f"/api/v1/automations?grow_id={setup['grow_id']}")).json()
    assert any(automation["rule"]["name"] == kept_name for automation in listed)

    state = (await client.get(f"/api/v1/ai-mode/{setup['grow_id']}")).json()
    assert all(rule["name"] != kept_name for rule in state["rules"])


async def test_applying_the_same_suggestions_twice_does_not_duplicate_rules(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """WP-376a, Akzeptanzkriterium 1: ein zweiter Aufruf mit unverändertem Zustand legt
    keine zweite Menge Regeln an — serverseitig, nicht nur per Knopfsperre im Frontend
    (Konzept Abschnitt 9, WORKPLAN-Punkt 9)."""
    suggested = (
        await client.get(f"/api/v1/automation-wizard/{setup['grow_id']}/suggestions")
    ).json()["rules"]
    rules_payload = [entry["rule"] for entry in suggested]

    first = await client.post(
        f"/api/v1/automation-wizard/{setup['grow_id']}/apply", json={"rules": rules_payload}
    )
    assert first.status_code == 201, first.text
    first_ids = sorted(entry["id"] for entry in first.json())

    second = await client.post(
        f"/api/v1/automation-wizard/{setup['grow_id']}/apply", json={"rules": rules_payload}
    )
    assert second.status_code == 201, second.text
    second_ids = sorted(entry["id"] for entry in second.json())

    # Dieselben Zeilen wiedergegeben, keine neuen angelegt.
    assert second_ids == first_ids

    listed = (await client.get(f"/api/v1/automations?grow_id={setup['grow_id']}")).json()
    assert len(listed) == len(rules_payload)


async def test_applying_an_invalid_rule_is_refused(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    response = await client.post(
        f"/api/v1/automation-wizard/{setup['grow_id']}/apply",
        json={"rules": [{"name": "kaputt", "trigger": {}, "action": {}}]},
    )
    assert response.status_code == 422


async def test_an_unknown_grow_is_404(client: AsyncClient) -> None:
    response = await client.get("/api/v1/automation-wizard/does-not-exist/suggestions")
    assert response.status_code == 404
