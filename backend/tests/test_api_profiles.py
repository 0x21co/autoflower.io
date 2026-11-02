"""Profil-Endpunkte (Spec §13).

Die Regeln der Domäne stehen in `test_profiles.py`. Hier geht es um die Endpunkte: dass
ein Grow festgehalten werden kann, dass ein Import eine neue **Version** ergibt und
nichts überschreibt, und dass ein Anwenden mit Bericht antwortet statt mit einem
Fehlercode ohne Einzelheiten.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient

from tests.conftest import ensure_sensor_types

PROFILE_YAML = """
profile:
  name: Geteiltes Rezept
  kind: complete
  description: aus dem Netz
zones:
- key: canopy
  name: Canopy
phases:
- name: vegetative
  ordinal: 0
  planned_days: 28
  targets:
    temperature: {min: 22, target: 25, max: 28}
  light_schedule: {'on': '18:00', 'off': '12:00', ramp_min: 15}
safety:
  max_temperature: 30.0
"""


@pytest.fixture
async def grow_with_phases(client: AsyncClient) -> dict[str, Any]:
    """Ein Grow mit Phasen — die Voraussetzung dafür, ihn festhalten zu können."""
    grow: dict[str, Any] = (
        await client.post(
            "/api/v1/grows",
            json={
                "name": "Vorlage",
                "phases": [
                    {
                        "name": "vegetative",
                        "ordinal": 0,
                        "planned_days": 28,
                        "targets": {"temperature": {"min": 22, "target": 25, "max": 28}},
                        "light_schedule": {"on": "18:00", "off": "12:00", "ramp_min": 20},
                    }
                ],
            },
        )
    ).json()
    return grow


# ── Festhalten ────────────────────────────────────────────────────────────────


async def test_a_grow_can_be_captured_as_a_profile(
    client: AsyncClient, grow_with_phases: dict[str, Any]
) -> None:
    """Der wichtigste Weg, wie ein Profil entsteht: „der lief gut, mach mir daraus ein
    Rezept"."""
    response = await client.post(
        f"/api/v1/profiles/from-grow/{grow_with_phases['id']}",
        json={"name": "Indoor Soil 60x60", "is_template": True},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["version"] == 1
    assert body["source"] == f"grow:{grow_with_phases['number']}"
    assert body["data"]["phases"][0]["light_schedule"]["on"] == "18:00"


async def test_a_grow_without_phases_cannot_be_captured(client: AsyncClient) -> None:
    """Ein Profil ohne Phasen enthält keine Zielbereiche und damit kein Rezept (§12)."""
    grow = (await client.post("/api/v1/grows", json={"name": "Ohne Phasen"})).json()
    response = await client.post(f"/api/v1/profiles/from-grow/{grow['id']}", json={"name": "Leer"})
    assert response.status_code == 422
    assert "Phasen" in response.json()["detail"]


async def test_capturing_an_unknown_grow_is_404(client: AsyncClient) -> None:
    response = await client.post("/api/v1/profiles/from-grow/gibt-es-nicht", json={"name": "X"})
    assert response.status_code == 404


# ── Versionierung ─────────────────────────────────────────────────────────────


async def test_a_second_profile_with_the_same_name_becomes_version_two(
    client: AsyncClient, grow_with_phases: dict[str, Any]
) -> None:
    """Die Tabelle ist seit WP-003 auf `(name, version)` eindeutig — Profile sind von
    Anfang an versioniert gedacht. Ein Import soll nichts überschreiben, was jemand
    behalten wollte."""
    for expected in (1, 2, 3):
        response = await client.post(
            f"/api/v1/profiles/from-grow/{grow_with_phases['id']}", json={"name": "Gleich"}
        )
        assert response.status_code == 201
        assert response.json()["version"] == expected


async def test_the_list_shows_the_newest_version_first(
    client: AsyncClient, grow_with_phases: dict[str, Any]
) -> None:
    for _ in range(2):
        await client.post(
            f"/api/v1/profiles/from-grow/{grow_with_phases['id']}", json={"name": "Gleich"}
        )
    versions = [item["version"] for item in (await client.get("/api/v1/profiles")).json()]
    assert versions == [2, 1]


# ── Anlegen von Hand ──────────────────────────────────────────────────────────


async def test_a_broken_profile_is_refused_with_all_problems(client: AsyncClient) -> None:
    """Wer ein Profil schreibt, will nicht fünfmal senden, um fünf Fehler zu finden."""
    response = await client.post(
        "/api/v1/profiles",
        json={
            "name": "Kaputt",
            "data": {
                "phases": [{"name": "a", "ordinal": 0}, {"name": "b", "ordinal": 0}],
                "safety": {"device_ranges": {}},
            },
        },
    )
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert "ordinal" in detail
    assert "device_ranges" in detail


# ── Export und Import ─────────────────────────────────────────────────────────


async def test_export_and_import_round_trip(
    client: AsyncClient, grow_with_phases: dict[str, Any]
) -> None:
    created = (
        await client.post(
            f"/api/v1/profiles/from-grow/{grow_with_phases['id']}", json={"name": "Rundlauf"}
        )
    ).json()

    exported = await client.get(f"/api/v1/profiles/{created['id']}/export")
    assert exported.status_code == 200
    assert "application/yaml" in exported.headers["content-type"]
    # Die Uhrzeit muss quotiert sein, sonst liest YAML 1.1 `18:00` als 1080.
    assert "'18:00'" in exported.text

    imported = await client.post(
        "/api/v1/profiles/import",
        content=exported.text,
        headers={"Content-Type": "application/yaml"},
    )
    assert imported.status_code == 201
    body = imported.json()
    assert body["version"] == 2, "ein Import überschreibt nicht"
    assert body["data"]["phases"][0]["light_schedule"]["on"] == "18:00"


async def test_a_foreign_profile_can_be_imported(client: AsyncClient) -> None:
    """Spec §13: Profile sollen zwischen Benutzern teilbar sein."""
    response = await client.post(
        "/api/v1/profiles/import?source=community",
        content=PROFILE_YAML,
        headers={"Content-Type": "application/yaml"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Geteiltes Rezept"
    assert body["source"] == "community"
    assert body["data"]["safety"] == {"max_temperature": 30.0}


async def test_an_unreadable_import_names_the_problems(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/profiles/import",
        content="phases: []\n",
        headers={"Content-Type": "application/yaml"},
    )
    assert response.status_code == 422
    assert "profile" in response.json()["detail"]


# ── Anwenden ──────────────────────────────────────────────────────────────────


async def test_applying_a_profile_reports_what_it_did(
    client: AsyncClient, types: None, grow_with_phases: dict[str, Any]
) -> None:
    profile = (
        await client.post(
            f"/api/v1/profiles/from-grow/{grow_with_phases['id']}", json={"name": "Anwenden"}
        )
    ).json()
    target = (await client.post("/api/v1/grows", json={"name": "Ziel"})).json()

    response = await client.post(f"/api/v1/profiles/{profile['id']}/apply/{target['id']}")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["phases"] == ["vegetative"]
    assert "max_temperature" not in body["safety"], "der Quell-Grow hatte keine Grenzen"

    phases = (await client.get(f"/api/v1/grows/{target['id']}/phases")).json()
    assert phases[0]["light_schedule"]["on"] == "18:00"


async def test_applying_to_a_grow_with_phases_answers_with_a_report_not_an_error(
    client: AsyncClient, types: None, grow_with_phases: dict[str, Any]
) -> None:
    """**200 mit Bericht, nicht 4xx.** Dieselbe Haltung wie beim Ingest und beim
    Geräte-Import: was nicht passiert ist, steht mit Grund da."""
    profile = (
        await client.post(
            f"/api/v1/profiles/from-grow/{grow_with_phases['id']}", json={"name": "Zweimal"}
        )
    ).json()

    response = await client.post(f"/api/v1/profiles/{profile['id']}/apply/{grow_with_phases['id']}")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["skipped"][0]["was"] == "Phasen"
    assert "replace" in body["skipped"][0]["grund"]


async def test_replace_applies_anyway(
    client: AsyncClient, types: None, grow_with_phases: dict[str, Any]
) -> None:
    profile = (
        await client.post(
            f"/api/v1/profiles/from-grow/{grow_with_phases['id']}", json={"name": "Ersetzen"}
        )
    ).json()
    response = await client.post(
        f"/api/v1/profiles/{profile['id']}/apply/{grow_with_phases['id']}?replace=true"
    )
    assert response.json()["ok"] is True

    phases = (await client.get(f"/api/v1/grows/{grow_with_phases['id']}/phases")).json()
    assert len(phases) == 1, "ersetzt, nicht verdoppelt"


async def test_applying_an_unknown_profile_is_404(
    client: AsyncClient, grow_with_phases: dict[str, Any]
) -> None:
    response = await client.post(f"/api/v1/profiles/gibt-es-nicht/apply/{grow_with_phases['id']}")
    assert response.status_code == 404


# ── Löschen ───────────────────────────────────────────────────────────────────


async def test_a_profile_can_be_deleted_without_a_question(
    client: AsyncClient, grow_with_phases: dict[str, Any]
) -> None:
    """Ein Profil ist ein Rezept, keine Historie. Was daraus entstanden ist, bleibt —
    dafür gibt es die Prüfung aus WP-043 an den anderen Endpunkten."""
    profile = (
        await client.post(
            f"/api/v1/profiles/from-grow/{grow_with_phases['id']}", json={"name": "Weg"}
        )
    ).json()
    assert (await client.delete(f"/api/v1/profiles/{profile['id']}")).status_code == 204

    grow = await client.get(f"/api/v1/grows/{grow_with_phases['id']}")
    assert grow.status_code == 200, "der Grow bleibt"


@pytest.fixture
async def types(committed_session: object) -> None:
    await ensure_sensor_types(committed_session)  # type: ignore[arg-type]
