"""Endpunkte des AI-Modus und der Durchlauf über mehrere Phasen (WP-085, Spec §3, §49).

Der letzte Test dieser Datei ist der eigentliche Nachweis des Pakets: ein Grow wird aus
einem mitgelieferten Template angelegt und ohne jede Hardware durch alle neun Phasen
gefahren. Er prüft nicht, dass Regeln existieren, sondern dass sie **in jeder Phase**
zusammenpassen — der Fehler, den WP-084 gefunden hat, war genau von dieser Art.
"""

from __future__ import annotations

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from core.seed import seed_phase_templates
from tests.conftest import ensure_sensor_types

YAML_HEADERS = {"Content-Type": "application/yaml"}


@pytest.fixture
async def ready(committed_session: AsyncSession) -> None:
    await ensure_sensor_types(committed_session)
    await seed_phase_templates(committed_session)
    await committed_session.commit()


async def _tent(client: AsyncClient, *, autonomy_level: int = 4) -> str:
    """Ein Zelt über die API — so, wie ein Benutzer es einrichtet."""
    grow = (
        await client.post(
            "/api/v1/grows",
            json={"name": "Zelt", "plant_count": 4, "autonomy_level": autonomy_level},
        )
    ).json()
    grow_id = str(grow["id"])

    await client.put(
        f"/api/v1/safety/{grow_id}",
        json={"max_temperature": 32.0, "min_temperature": 12.0, "max_humidity": 75.0},
    )
    for role in ("exhaust", "circulation", "light"):
        await client.post(
            "/api/v1/devices",
            json={
                "id": role,
                "name": role,
                "type": role,
                "role": role,
                "grow_id": grow_id,
                "driver_type": "simulation",
                "control_mode": "percent",
            },
        )
    for sensor_type, value in (("temperature", 24.0), ("humidity", 55.0)):
        created = await client.post(
            "/api/v1/sensors",
            json={"grow_id": grow_id, "sensor_type_id": sensor_type, "name": sensor_type},
        )
        assert created.status_code == 201, created.text
        ingested = await client.post(
            "/api/v1/measurements",
            json={"measurements": [{"sensor_id": created.json()["id"], "value": value}]},
        )
        assert ingested.status_code == 202, ingested.text
        assert ingested.json()["accepted"] == 1, ingested.text
    return grow_id


async def _apply_template(client: AsyncClient, grow_id: str, key: str) -> list[dict[str, Any]]:
    response = await client.post(
        f"/api/v1/phase-templates/{key}/apply/{grow_id}", json={"replace": True}
    )
    assert response.status_code == 200, response.text
    assert response.json()["ok"], response.json()
    return list((await client.get(f"/api/v1/grows/{grow_id}/phases")).json())


# ── Prüfung und Vorschau ────────────────────────────────────────────────────────


async def test_an_empty_grow_cannot_start_the_mode(client: AsyncClient, ready: None) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Leer", "plant_count": 1})).json()
    body = (await client.get(f"/api/v1/ai-mode/{grow['id']}/preflight")).json()
    assert body["ok"] is False
    assert body["missing_roles"] == ["exhaust", "circulation"]
    # WP-311: strukturiert statt nur als Fliesstext, damit eine Oberfläche gezielt
    # verlinken kann statt den Satz nur vorzulesen. Kein Grow ohne Phase hat schon
    # Sicherheitsgrenzen oder Sensoren — beides fehlt hier ebenfalls.
    assert body["safety_missing"] is True
    assert "temperature" in body["missing_sensor_types"]


async def test_a_ready_tent_can_start(client: AsyncClient, ready: None) -> None:
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )

    body = (await client.get(f"/api/v1/ai-mode/{grow_id}/preflight")).json()
    assert body["ok"] is True, body["problems"]
    assert body["phase"] == "Keimling"


async def test_target_usage_reflects_real_devices_and_rules(
    client: AsyncClient, ready: None
) -> None:
    """WP-376a, Akzeptanzkriterium 3: die Zielwert-Verwendung ist aus echten Geräten und
    Regeln abgeleitet, nicht aus einer festen Liste (ersetzt `GEREGELT` im Frontend,
    Konzept Abschnitt 4.1) — sie ändert sich, wenn sich Geräte oder Regeln ändern."""
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )
    await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": True})

    before = (await client.get(f"/api/v1/ai-mode/{grow_id}/target-usage")).json()
    by_quantity = {entry["quantity"]: entry for entry in before}
    assert "temperature" in by_quantity
    assert by_quantity["temperature"]["controlled"] is True
    assert "exhaust" in by_quantity["temperature"]["controlling_roles"]
    assert by_quantity["temperature"]["device_ids"]

    # Messgrössen ohne steuernde Rolle sind ehrlich als nicht gesteuert markiert.
    if "vpd" in by_quantity:
        assert by_quantity["vpd"]["controlled"] is False

    # Das Abluft-Gerät abschalten — devices_for zählt abgeschaltete Geräte nicht.
    disabled = await client.patch("/api/v1/devices/exhaust", json={"enabled": False})
    assert disabled.status_code == 200, disabled.text

    after_disable = (await client.get(f"/api/v1/ai-mode/{grow_id}/target-usage")).json()
    after_by_quantity = {entry["quantity"]: entry for entry in after_disable}
    assert after_by_quantity["temperature"]["controlled"] is False

    # Wieder einschalten und stattdessen die erzeugte Regel deaktivieren.
    await client.patch("/api/v1/devices/exhaust", json={"enabled": True})
    automations = (await client.get(f"/api/v1/automations?grow_id={grow_id}")).json()
    temperature_rules = [
        row for row in automations if row["rule"]["name"].startswith("ai:exhaust:temperatur")
    ]
    assert temperature_rules, "die Synthese hat eine Temperaturregel fuer die Abluft gebaut"
    for row in temperature_rules:
        patched = await client.patch(f"/api/v1/automations/{row['id']}", json={"enabled": False})
        assert patched.status_code == 200, patched.text

    after_rule_disabled = (await client.get(f"/api/v1/ai-mode/{grow_id}/target-usage")).json()
    after_rule_by_quantity = {entry["quantity"]: entry for entry in after_rule_disabled}
    assert after_rule_by_quantity["temperature"]["controlled"] is False


async def test_the_preview_changes_nothing(client: AsyncClient, ready: None) -> None:
    """Der Unterschied zum Trockenlauf: dort liegen die Regeln in der Datenbank und sind
    nur abgeschaltet. Die Vorschau ist folgenlos."""
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )

    preview = (await client.get(f"/api/v1/ai-mode/{grow_id}/preview")).json()
    assert preview["rules"], "die Vorschau zeigt einen Regelsatz"
    assert all("wenn" in text for text in preview["rules"]), "als Klartext"

    stored = (await client.get("/api/v1/automations", params={"grow_id": grow_id})).json()
    assert stored == [], "und legt nichts an"


# ── Ein- und Ausschalten über die API ───────────────────────────────────────────


async def test_switching_the_mode_on_and_off(client: AsyncClient, ready: None) -> None:
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )

    on = await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": True})
    assert on.status_code == 200, on.text
    assert on.json()["ok"] and on.json()["enabled"]
    assert len(on.json()["rules"]) >= 4

    state = (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()
    assert state["enabled"] and state["phase"] == "Keimling"
    assert state["dry_run"] is False
    assert all(rule["name"].startswith("ai:") for rule in state["rules"])

    off = await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": False})
    assert off.json()["ok"] and not off.json()["enabled"]
    assert (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()["rules"] == []


async def test_leading_metric_defaults_to_vpd_and_can_be_switched(
    client: AsyncClient, ready: None
) -> None:
    """WP-471: eigener Endpunkt statt `PUT /{grow_id}` — der verlangt `enabled` als
    Pflichtfeld und würde den Modus beim blossen Umstellen dieser einen Einstellung
    unnötig aus- und wieder einschalten müssen."""
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )
    assert (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()["leading_metric"] == "vpd"

    switched = await client.put(
        f"/api/v1/ai-mode/{grow_id}/leading-metric",
        json={"leading_metric": "temperature+humidity"},
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["ok"]
    assert (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()[
        "leading_metric"
    ] == "temperature+humidity"


async def test_leading_metric_rebuilds_immediately_while_the_mode_is_running(
    client: AsyncClient, ready: None
) -> None:
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )
    await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": True})

    switched = await client.put(
        f"/api/v1/ai-mode/{grow_id}/leading-metric",
        json={"leading_metric": "temperature+humidity"},
    )
    assert switched.json()["ok"] and switched.json()["enabled"], switched.text

    switched_off = await client.put(
        f"/api/v1/ai-mode/{grow_id}/leading-metric", json={"leading_metric": "vpd"}
    )
    assert switched_off.json()["ok"] and switched_off.json()["enabled"], switched_off.text


async def test_leading_metric_without_the_mode_running_only_stores_the_setting(
    client: AsyncClient, ready: None
) -> None:
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )

    switched = await client.put(
        f"/api/v1/ai-mode/{grow_id}/leading-metric",
        json={"leading_metric": "temperature+humidity"},
    )
    assert switched.json()["ok"] and switched.json()["enabled"] is False
    state = (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()
    assert state["leading_metric"] == "temperature+humidity"
    assert state["rules"] == [], "der Modus ist aus — es darf nichts entstehen"


async def test_an_unknown_leading_metric_is_refused(client: AsyncClient, ready: None) -> None:
    grow_id = await _tent(client)
    response = await client.put(
        f"/api/v1/ai-mode/{grow_id}/leading-metric", json={"leading_metric": "raten"}
    )
    assert response.status_code == 422, response.text


async def test_pid_tuning_defaults_to_synthesis_config(client: AsyncClient, ready: None) -> None:
    """WP-479: ohne je etwas geändert zu haben, zeigt das Formular trotzdem etwas
    Sinnvolles — die Vorgaben aus `SynthesisConfig`, nicht leer/null."""
    grow_id = await _tent(client)
    current = (await client.get(f"/api/v1/ai-mode/{grow_id}/pid-tuning")).json()
    assert current["temperature_kp"] == 20.0
    assert current["humidity_kp"] == 5.0


async def test_pid_tuning_changes_only_the_given_fields(client: AsyncClient, ready: None) -> None:
    grow_id = await _tent(client)
    changed = await client.put(
        f"/api/v1/ai-mode/{grow_id}/pid-tuning", json={"humidity_tolerance": 2.5}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["ok"]

    current = (await client.get(f"/api/v1/ai-mode/{grow_id}/pid-tuning")).json()
    assert current["humidity_tolerance"] == 2.5
    assert current["humidity_kp"] == 5.0, "unveränderte Felder bleiben bei der Vorgabe"
    assert current["temperature_kp"] == 20.0, "die andere Messgrösse bleibt unberührt"


async def test_pid_tuning_rebuilds_immediately_while_the_mode_is_running(
    client: AsyncClient, ready: None
) -> None:
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )
    await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": True})

    changed = await client.put(
        f"/api/v1/ai-mode/{grow_id}/pid-tuning", json={"temperature_tolerance": 1.0}
    )
    assert changed.json()["ok"] and changed.json()["enabled"], changed.text


async def test_setting_all_three_pid_gains_of_one_quantity_to_zero_is_refused(
    client: AsyncClient, ready: None
) -> None:
    """Ein Regler ohne P-, I- und D-Anteil würde den Ausgang nie ändern
    (`automation.pid.PidConfig`) — dieselbe Prüfung greift schon hier, nicht erst beim
    nächsten Regelzyklus als kryptischer Absturz."""
    grow_id = await _tent(client)
    response = await client.put(
        f"/api/v1/ai-mode/{grow_id}/pid-tuning",
        json={"humidity_kp": 0.0, "humidity_ki": 0.0, "humidity_kd": 0.0},
    )
    assert response.status_code == 422, response.text


async def test_pid_tuning_rejects_a_negative_gain(client: AsyncClient, ready: None) -> None:
    grow_id = await _tent(client)
    response = await client.put(
        f"/api/v1/ai-mode/{grow_id}/pid-tuning", json={"temperature_kp": -1.0}
    )
    assert response.status_code == 422, response.text


async def test_a_refused_start_answers_with_the_report_not_an_error_code(
    client: AsyncClient, ready: None
) -> None:
    """Ein 409 mit einer Liste im `detail` zwingt die Oberfläche, den Fehlerfall anders
    zu lesen als den Erfolgsfall — für dieselbe Auskunft."""
    grow = (await client.post("/api/v1/grows", json={"name": "Leer", "plant_count": 1})).json()
    response = await client.put(f"/api/v1/ai-mode/{grow['id']}", json={"enabled": True})
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False and body["enabled"] is False
    assert body["problems"]


async def test_the_dry_run_stores_disabled_rules(client: AsyncClient, ready: None) -> None:
    grow_id = await _tent(client, autonomy_level=1)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )

    body = (await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": True})).json()
    assert body["ok"] and body["dry_run"]
    state = (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()
    assert state["rules"] and all(not rule["enabled"] for rule in state["rules"])


async def test_changing_the_level_syncs_the_stored_rules(client: AsyncClient, ready: None) -> None:
    """WP-374b: Trockenlauf-Anzeige und gespeicherte Regeln dürfen nicht auseinanderlaufen."""
    grow_id = await _tent(client, autonomy_level=1)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )
    assert (await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": True})).json()["ok"]

    await client.patch(f"/api/v1/grows/{grow_id}", json={"autonomy_level": 4})
    state = (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()
    assert not state["dry_run"]
    assert state["rules"] and all(rule["enabled"] for rule in state["rules"])

    await client.patch(f"/api/v1/grows/{grow_id}", json={"autonomy_level": 2})
    state = (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()
    assert state["dry_run"]
    assert state["rules"] and all(not rule["enabled"] for rule in state["rules"])


# ── Phasenwechsel ───────────────────────────────────────────────────────────────


async def test_changing_the_phase_rebuilds_the_rule_set(client: AsyncClient, ready: None) -> None:
    """Der Regelsatz gilt nur für seine Phase — sonst liefe eine Regel aus der Blüte im
    Trocknungsraum weiter."""
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, "photoperiod-soil-standard")
    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[1]["id"]}
    )
    await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": True})

    drying = next(phase for phase in phases if phase["name"] == "Trocknung")
    await client.post(f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": drying["id"]})

    state = (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()
    assert state["phase"] == "Trocknung"
    names = {rule["name"] for rule in state["rules"]}
    assert "ai:light:dunkel" in names, "die Trocknung ist dunkel, und zwar aktiv"
    assert "ai:light:plan" not in names


# ── Simulationslauf über alle Phasen (§49) ──────────────────────────────────────


@pytest.mark.parametrize("template_key", ["photoperiod-soil-standard", "autoflower-standard"])
async def test_a_whole_grow_runs_through_every_phase_without_hardware(
    client: AsyncClient, ready: None, template_key: str
) -> None:
    """**Der Nachweis des Pakets** (§49): ein Grow von der Keimung bis zur Fermentation.

    Ohne Hardware, ohne Handgriff — und in **jeder** Phase muss ein vollständiger,
    widerspruchsfreier Regelsatz entstehen. Der Fehler, den WP-084 gefunden hat (eine
    Rampe, die auf der Bandgrenze endet und der Heizung die Regel nimmt), war genau von
    dieser Art: in keinem einzelnen Zielwert zu sehen, nur im Zusammenspiel.
    """
    grow_id = await _tent(client)
    phases = await _apply_template(client, grow_id, template_key)
    assert phases

    await client.post(
        f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phases[0]["id"]}
    )
    enabled = (await client.put(f"/api/v1/ai-mode/{grow_id}", json={"enabled": True})).json()
    assert enabled["ok"], enabled["problems"]

    seen: list[str] = []
    for phase in phases:
        response = await client.post(
            f"/api/v1/grows/{grow_id}/phases/activate", json={"phase_id": phase["id"]}
        )
        assert response.status_code == 200, response.text

        state = (await client.get(f"/api/v1/ai-mode/{grow_id}")).json()
        assert state["enabled"], f"{phase['name']}: der Modus hat sich abgeschaltet"
        assert state["phase"] == phase["name"]
        assert state["rules"], f"{phase['name']}: kein Regelsatz"

        rebuilt = (await client.post(f"/api/v1/ai-mode/{grow_id}/rebuild")).json()
        assert rebuilt["ok"], f"{phase['name']}: {rebuilt['problems']}"
        assert rebuilt["skipped"] == [], f"{phase['name']}: {rebuilt['skipped']}"
        seen.append(phase["name"])

    assert seen == [phase["name"] for phase in phases]

    events = (await client.get("/api/v1/events", params={"grow_id": grow_id})).json()
    types = [event["type"] for event in events]
    assert types.count("grow_phase_changed") == len(phases) + 1, "einmal vorab, dann je Phase"
    assert "ai_mode_stalled" not in types, "in keiner Phase ist der Modus stehengeblieben"
