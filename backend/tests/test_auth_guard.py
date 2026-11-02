"""Die Sicherheitsgrenze der API — welcher Pfad ohne Anmeldung erreichbar ist (WP-224).

Der Anlass: der Endpunkt fuer die Release-Binaerdatei war als offen gedacht
(`api/v1/firmware.py`: „Bewusst ohne Zugriffsschutz") und von der Middleware geschlossen.
Aufgefallen ist es erst, als ein Node auf einer oeffentlichen Instanz sein erstes
OTA-Update laden wollte — mit `401`, **nach** bestandener Signaturpruefung.

**Geprueft wird gegen eine App mit Anmeldepflicht**, nicht gegen die Funktion darunter: der
Fehler lag genau im Zusammenspiel von Endpunkt und Middleware, und eine Pruefung an nur
einem der beiden haette ihn nicht gezeigt.
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from api.main import create_app
from core.config import Settings
from core.database import Database
from tests.test_api_firmware import factory_image

ESP32_MAGIC = bytes([0xE9]) + b"\x00" * 63


@pytest.fixture
async def offene_app(settings: Settings, clean_database: Database) -> AsyncIterator[AsyncClient]:
    """Eine App **ohne** Anmeldepflicht — nur, um das Release anzulegen."""
    application = create_app(settings, database=Database(settings, engine=clean_database.engine))
    async with (
        AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http,
        application.router.lifespan_context(application),
    ):
        yield http


@pytest.fixture
async def geschlossene_app(
    settings: Settings, clean_database: Database
) -> AsyncIterator[AsyncClient]:
    """Dieselbe Datenbank, aber mit Anmeldepflicht — die Cloud-Einstellung."""
    streng = settings.model_copy(update={"require_auth": True})
    application = create_app(streng, database=Database(streng, engine=clean_database.engine))
    async with (
        AsyncClient(transport=ASGITransport(app=application), base_url="http://test") as http,
        application.router.lifespan_context(application),
    ):
        yield http


async def _release(client: AsyncClient) -> str:
    antwort = await client.post(
        "/api/v1/firmware/releases",
        data={"target": "m5stack-atom", "version": "9.9.9"},
        files={
            "file": ("firmware.bin", ESP32_MAGIC, "application/octet-stream"),
            "factory_file": ("factory.bin", factory_image(), "application/octet-stream"),
        },
    )
    assert antwort.status_code == 201, antwort.text
    return str(antwort.json()["id"])


async def test_die_binaerdatei_kommt_ohne_anmeldung_durch(
    offene_app: AsyncClient, geschlossene_app: AsyncClient
) -> None:
    """**Die Garantie dieses Weges ist die Signatur, nicht der Transport** (ADR-0018).

    Der Node prueft sie ueber den behaupteten Digest, bevor er ein Byte anfragt; ein Image
    ohne gueltige Signatur wird verworfen, egal woher es kam.
    """
    release_id = await _release(offene_app)
    antwort = await geschlossene_app.get(f"/api/v1/firmware/releases/{release_id}/binary")
    assert antwort.status_code == 200, antwort.text
    assert antwort.content == ESP32_MAGIC


async def test_daneben_bleibt_alles_zu(
    offene_app: AsyncClient, geschlossene_app: AsyncClient
) -> None:
    """Ein Praefix haette den halben Firmware-Bereich mitgeoeffnet — der Fehler aus
    ADR-0022 P0-2, hier zum dritten Mal moeglich. Ein Segment ist ein Segment."""
    release_id = await _release(offene_app)
    for pfad in (
        "/api/v1/firmware/releases",
        f"/api/v1/firmware/releases/{release_id}",
        f"/api/v1/firmware/releases/{release_id}/factory_binary",
        "/api/v1/firmware/signing-key",
        "/api/v1/nodes",
    ):
        antwort = await geschlossene_app.get(pfad)
        assert antwort.status_code == 401, f"{pfad} ist offen: {antwort.status_code}"

    # Und die Methode zaehlt mit: derselbe Pfad schreibend ist zu.
    schreibend = await geschlossene_app.delete(f"/api/v1/firmware/releases/{release_id}")
    assert schreibend.status_code == 401
