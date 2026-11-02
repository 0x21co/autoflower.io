"""Health-Endpunkt und Fehlerabbildung."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from api.middleware import CORRELATION_HEADER


async def test_health_ok(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["mode"] == "SIMULATION"
    assert body["uptime_seconds"] >= 0
    assert set(body["components"]) == {
        "database",
        "mqtt",
        "drivers",
        "devices",
        "alerts",
        "simulator",
        "kameras",
        "backup",
        "bilder",
    }


async def test_health_shows_whether_the_instance_is_public(client: AsyncClient) -> None:
    """Der umgekehrte Fall zu dem, den `Settings` verhindert (ADR-0025, WP-183a).

    Dass eine oeffentliche Anlage ohne Anmeldung startet, ist ausgeschlossen — sie startet
    gar nicht. Was hier ablesbar sein muss, ist der andere Fehler: eine Anlage, die im
    Internet steht und den Schalter **nicht** gesetzt hat. Den sieht man sonst nirgends.
    """
    body = (await client.get("/api/v1/health")).json()
    assert body["public_instance"] is False
    assert body["require_auth"] is False
    assert body["require_node_token"] is False


async def test_health_also_without_prefix(client: AsyncClient) -> None:
    """Container-Healthchecks erwarten /health ohne API-Prefix."""
    assert (await client.get("/health")).status_code == 200


async def test_simulator_reported_active_in_simulation_mode(client: AsyncClient) -> None:
    components = (await client.get("/api/v1/health")).json()["components"]
    assert components["simulator"]["status"] == "ok"


async def test_correlation_id_is_echoed(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health", headers={CORRELATION_HEADER: "abc123"})
    assert response.headers[CORRELATION_HEADER] == "abc123"


async def test_correlation_id_is_generated_when_absent(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert len(response.headers[CORRELATION_HEADER]) == 32


async def test_bundled_drivers_are_reported(client: AsyncClient) -> None:
    """Der Simulationstreiber muss ohne Zutun gefunden werden (Spec §49)."""
    components = (await client.get("/api/v1/health")).json()["components"]
    assert components["drivers"]["status"] == "ok"
    assert "simulation" in components["drivers"]["detail"]
    assert "mqtt" in components["drivers"]["detail"]


async def test_driver_list_endpoint(client: AsyncClient) -> None:
    response = await client.get("/api/v1/devices/drivers")
    assert response.status_code == 200
    body = response.json()
    assert {item["driver_type"] for item in body["drivers"]} >= {"mqtt", "simulation"}
    assert body["errors"] == []
    schemas = {item["driver_type"]: item["config_schema"] for item in body["drivers"]}
    assert "min_output" in schemas["simulation"]
    assert "grow" in schemas["mqtt"]


def test_all_orm_mappers_configure() -> None:
    """Sicherung gegen einen fehlenden Modellimport.

    Ohne `core.registry` in `api/main.py` scheitert die erste Abfrage, die eine
    Relationship über Paketgrenzen benutzt — und zwar erst zur Laufzeit, an einem
    einzelnen Endpunkt. Dieser Test fällt sofort.
    """
    import importlib

    from sqlalchemy.orm import clear_mappers, configure_mappers  # noqa: F401

    importlib.import_module("api.main")
    configure_mappers()


async def test_sensor_endpoint_resolves_cross_package_relationships(
    client: AsyncClient,
) -> None:
    """`Sensor.node` zeigt auf `devices.models.Node` — ein anderes Paket."""
    assert (await client.get("/api/v1/sensors")).status_code == 200


async def test_current_values_endpoint_works_on_an_empty_grow(
    client: AsyncClient,
) -> None:
    response = await client.get("/api/v1/measurements/current", params={"grow_id": "x"})
    assert response.status_code == 200


async def test_openapi_is_served(client: AsyncClient) -> None:
    schema = (await client.get("/openapi.json")).json()
    assert schema["info"]["title"] == "AutoFlower"
    assert "/api/v1/health" in schema["paths"]


# ── Ein Fehlerformat (Review P2-6) ────────────────────────────────────────────


async def test_every_error_carries_a_stable_code(client: AsyncClient) -> None:
    """**Es gab drei Fehlerformate am Draht.**

    `core/errors.py` verspricht einen stabilen `code`, damit Clients auf Zeichenketten statt
    auf HTTP-Status reagieren koennen. Daneben antworteten rund 135 `HTTPException` mit
    `{"detail": "..."}` und FastAPIs Eingabepruefung mit `{"detail": [ {...}, ... ]}` — einer
    **Liste**. Die Oberflaeche ist an dieser Uneinheitlichkeit schon einmal abgestuerzt
    (WP-074): die Liste wurde als Text weitergereicht, und React riss die ganze Seite ab.

    `detail` bleibt uebergangsweise stehen — 135 Endpuntke in einem Zug umzustellen waere
    eine Entwurfsentscheidung und kein Review-Nachtrag.
    """
    nicht_da = await client.get("/api/v1/grows/gibt-es-nicht")
    assert nicht_da.status_code == 404
    assert nicht_da.json()["code"] == "not_found"
    assert isinstance(nicht_da.json()["message"], str)
    assert "correlation_id" in nicht_da.json()

    ungueltig = await client.post("/api/v1/grows", json={"name": ""})
    assert ungueltig.status_code == 422
    koerper = ungueltig.json()
    assert koerper["code"] == "validation_error"
    assert isinstance(koerper["message"], str), "ein Satz, keine Liste"
    assert koerper["details"]["felder"], "welches Feld gemeint ist, braucht ein Formular"


# ── Gerätezustand kurz nach dem Start (Benutzerfund: „nicht erreichbar" nach jedem Neustart) ──


async def test_the_device_state_is_rechecked_shortly_after_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Statt 30 s auf die erste Periodenprüfung zu warten, laufen zwei frühe Prüfungen."""
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from api import main as api_main

    monkeypatch.setattr(api_main, "DEVICE_HEALTH_STARTUP_DELAYS_S", (0.0, 0.05))
    monkeypatch.setattr(api_main, "DEVICE_HEALTH_INTERVAL_S", 3600.0)
    devices = SimpleNamespace(check_all=AsyncMock(return_value={}))
    context = SimpleNamespace(devices=devices)

    task = asyncio.create_task(api_main._device_health_loop(context))  # type: ignore[arg-type]  # noqa: SLF001
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert devices.check_all.await_count == 2
