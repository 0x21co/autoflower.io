"""Alert-Endpunkte (Spec §38)."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from grow.models import Grow, GrowStatus
from sensors.models import Sensor
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def grow(committed_session: AsyncSession) -> str:
    session = committed_session
    await ensure_sensor_types(session)
    grow = Grow(
        number=590,
        name="Alert-API",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        safety_limits={
            "max_temperature": 30.0,
            "alerts": {"critical_min_duration_s": 0, "min_duration_s": 0},
        },
    )
    session.add(grow)
    await session.flush()
    session.add(
        Sensor(
            grow_id=grow.id,
            sensor_type_id="temperature",
            name="Canopy",
            last_value=31.4,
            last_seen_at=datetime.now(UTC),
        )
    )
    await session.commit()
    return grow.id


async def test_evaluation_raises_an_alert(client: AsyncClient, grow: str) -> None:
    response = await client.post("/api/v1/alerts/evaluate", params={"grow_id": grow})
    assert response.status_code == 200
    assert len(response.json()["raised"]) == 1


async def test_open_alerts_are_listed(client: AsyncClient, grow: str) -> None:
    await client.post("/api/v1/alerts/evaluate", params={"grow_id": grow})
    response = await client.get("/api/v1/alerts", params={"grow_id": grow})
    assert response.status_code == 200
    alerts = response.json()
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "critical"
    assert alerts[0]["code"] == "temperature_high"
    assert alerts[0]["value"] == pytest.approx(31.4)
    assert alerts[0]["limit_value"] == pytest.approx(30.0)
    assert "local" in alerts[0]["notified_channels"]


async def test_alerts_can_be_filtered_by_severity(client: AsyncClient, grow: str) -> None:
    await client.post("/api/v1/alerts/evaluate", params={"grow_id": grow})
    assert (
        await client.get("/api/v1/alerts", params={"grow_id": grow, "severity": "info"})
    ).json() == []
    assert (
        await client.get("/api/v1/alerts", params={"grow_id": grow, "severity": "critical"})
    ).json() != []


async def test_health_reports_open_critical_alerts(client: AsyncClient, grow: str) -> None:
    """Der Hub arbeitet, aber der Grow hat ein Problem — das soll man an einer Stelle
    sehen."""
    before = (await client.get("/api/v1/health")).json()
    assert before["components"]["alerts"]["status"] == "ok"

    await client.post("/api/v1/alerts/evaluate", params={"grow_id": grow})

    after = (await client.get("/api/v1/health")).json()
    assert after["components"]["alerts"]["status"] == "degraded"
    assert "kritische" in after["components"]["alerts"]["detail"]
    assert after["status"] == "ok", "der Hub selbst laeuft"


async def test_endpoints_are_in_the_schema(client: AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    for path in (
        "/api/v1/alerts",
        "/api/v1/alerts/evaluate",
    ):
        assert path in paths, path
