"""Endpunkte der Phasen-Template-Bibliothek (Spec §12, WP-082)."""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.seed import seed_phase_templates

DOCUMENT = """
format_version: 1
kind: phase_template
key: eigenes-rezept
name: Eigenes Rezept
medium: coco
cultivar_type: photoperiod
phases:
  - key: seedling
    name: Keimling
    ordinal: 0
    planned_days: 14
    light_schedule: {'on': '06:00', 'off': '00:00', ramp_min: 15}
    targets:
      temperature: {min: 22.0, target: 24.0, max: 27.0}
  - key: flowering
    name: Bluete
    ordinal: 1
    planned_days: 21
    light_schedule: {'on': '08:00', 'off': '20:00', ramp_min: 15}
    targets:
      temperature: {min: 20.0, target: 24.0, max: 27.0}
    ramps:
      temperature: [{day: 0, target: 26.0}, {day: 21, target: 21.0}]
"""


YAML_HEADERS = {"Content-Type": "application/yaml"}
"""Ohne diesen Kopf liest FastAPI den Rumpf als JSON und meldet 422."""


async def _import(client: AsyncClient, document: str = "", **params: Any) -> Any:
    return await client.post(
        "/api/v1/phase-templates/import",
        content=document or DOCUMENT,
        headers=YAML_HEADERS,
        params=params,
    )


@pytest.fixture
async def bundled(committed_session: AsyncSession) -> None:
    """Die mitgelieferten Templates, wie sie nach einem Seed dastehen."""
    await seed_phase_templates(committed_session)
    await committed_session.commit()


async def _grow(client: AsyncClient, **overrides: Any) -> dict[str, Any]:
    payload = {"name": "Testgrow", "plant_count": 2, **overrides}
    response = await client.post("/api/v1/grows", json=payload)
    assert response.status_code == 201, response.text
    return dict(response.json())


# ── Katalog ─────────────────────────────────────────────────────────────────────


async def test_the_bundled_templates_are_listed(client: AsyncClient, bundled: None) -> None:
    body = (await client.get("/api/v1/phase-templates")).json()
    keys = {item["key"] for item in body}
    assert keys == {"photoperiod-soil-standard", "autoflower-standard"}
    assert all(item["is_system"] for item in body)


async def test_templates_can_be_filtered_by_cultivar_type(
    client: AsyncClient, bundled: None
) -> None:
    body = (
        await client.get("/api/v1/phase-templates", params={"cultivar_type": "autoflower"})
    ).json()
    assert [item["key"] for item in body] == ["autoflower-standard"]


async def test_only_the_newest_version_is_listed_by_default(
    client: AsyncClient, bundled: None
) -> None:
    """Ältere Fassungen sind für die Nachvollziehbarkeit da, nicht für die Auswahl.

    Wer einen Grow anlegt, soll nicht zwischen fünf Versionen desselben Rezepts raten.
    """
    await _import(client, DOCUMENT)
    await _import(client, DOCUMENT)

    default = (await client.get("/api/v1/phase-templates")).json()
    versions = [item["version"] for item in default if item["key"] == "eigenes-rezept"]
    assert versions == [2]

    everything = (await client.get("/api/v1/phase-templates", params={"all_versions": True})).json()
    versions = sorted(item["version"] for item in everything if item["key"] == "eigenes-rezept")
    assert versions == [1, 2]


# ── Import und Export ───────────────────────────────────────────────────────────


async def test_a_template_can_be_imported(client: AsyncClient) -> None:
    response = await _import(client, DOCUMENT)
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["key"] == "eigenes-rezept"
    assert body["medium"] == "coco"
    assert body["is_system"] is False
    assert len(body["data"]["phases"]) == 2


async def test_an_imported_template_is_never_marked_as_bundled(client: AsyncClient) -> None:
    """Sonst liesse sich die Startausstattung durch einen Import ersetzen — und danach
    nicht mehr löschen, weil mitgelieferte Templates geschützt sind."""
    body = (await _import(client)).json()
    assert body["is_system"] is False


async def test_a_broken_file_reports_every_problem_at_once(client: AsyncClient) -> None:
    """Wer eine Datei korrigiert, will sie einmal korrigieren und nicht fünfmal einspielen."""
    broken = DOCUMENT.replace("ordinal: 1", "ordinal: 0").replace("min: 20.0", "min: 40.0")
    response = await _import(client, broken)
    assert response.status_code == 422
    problems = response.json()["detail"]["probleme"]
    assert len(problems) >= 2


async def test_a_profile_file_is_rejected(client: AsyncClient) -> None:
    """Beide sind YAML mit Phasen darin — ohne die `kind`-Prüfung ginge die Hälfte
    still verloren."""
    response = await _import(client, "profile:\n  name: X\nphases: []\n")
    assert response.status_code == 422


async def test_the_export_can_be_imported_again(client: AsyncClient, bundled: None) -> None:
    exported = await client.get("/api/v1/phase-templates/photoperiod-soil-standard/export")
    assert exported.status_code == 200
    assert "attachment" in exported.headers["content-disposition"]

    back = await _import(client, exported.text)
    assert back.status_code == 201, back.text
    assert len(back.json()["data"]["phases"]) == 9


# ── Löschen ─────────────────────────────────────────────────────────────────────


async def test_a_bundled_template_is_not_deleted(client: AsyncClient, bundled: None) -> None:
    """Ein Fehlgriff liesse sich sonst nur über einen erneuten Seed rückgängig machen."""
    response = await client.delete("/api/v1/phase-templates/autoflower-standard")
    assert response.status_code == 409
    assert "Kopie" in response.json()["detail"]


async def test_an_own_template_is_deleted_with_all_its_versions(client: AsyncClient) -> None:
    await _import(client, DOCUMENT)
    await _import(client, DOCUMENT)

    assert (await client.delete("/api/v1/phase-templates/eigenes-rezept")).status_code == 204
    assert (await client.get("/api/v1/phase-templates/eigenes-rezept")).status_code == 404


# ── Anwenden ────────────────────────────────────────────────────────────────────


async def test_applying_a_template_gives_the_grow_its_phases(
    client: AsyncClient, bundled: None
) -> None:
    grow = await _grow(client)
    response = await client.post(
        f"/api/v1/phase-templates/photoperiod-soil-standard/apply/{grow['id']}",
        json={"replace": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True

    phases = (await client.get(f"/api/v1/grows/{grow['id']}/phases")).json()
    assert [phase["name"] for phase in phases][:2] == ["Keimung", "Keimling"]
    assert len(phases) == 9


async def test_applying_reports_what_it_did_not_do(client: AsyncClient, bundled: None) -> None:
    """Eine Auslassung wird gemeldet, nicht verschwiegen — wie beim Profil-Import."""
    grow = await _grow(client)
    await client.post(
        f"/api/v1/phase-templates/autoflower-standard/apply/{grow['id']}", json={"replace": True}
    )
    again = await client.post(
        f"/api/v1/phase-templates/autoflower-standard/apply/{grow['id']}", json={"replace": False}
    )
    body = again.json()
    assert body["ok"] is False
    assert body["skipped"] and "replace" in body["skipped"][0]["grund"]


async def test_the_applied_phases_carry_ramps_and_origin(client: AsyncClient) -> None:
    grow = await _grow(client)
    await _import(client, DOCUMENT)
    await client.post(
        f"/api/v1/phase-templates/eigenes-rezept/apply/{grow['id']}", json={"replace": True}
    )

    phases = (await client.get(f"/api/v1/grows/{grow['id']}/phases")).json()
    flowering = next(phase for phase in phases if phase["name"] == "Bluete")
    assert flowering["light_schedule"] == {"on": "08:00", "off": "20:00", "ramp_min": 15}


async def test_applying_an_unknown_template_is_a_404(client: AsyncClient) -> None:
    grow = await _grow(client)
    response = await client.post(f"/api/v1/phase-templates/gibtsnicht/apply/{grow['id']}")
    assert response.status_code == 404
