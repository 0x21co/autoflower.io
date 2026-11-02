"""Logikprüfung über den Regelsatz eines Grows (WP-298)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import Device, DeviceRole
from grow.models import Grow, GrowPhase
from tests.conftest import ensure_sensor_types


@pytest.fixture
async def setup(committed_session: AsyncSession) -> dict[str, str]:
    """Grow mit Sicherheitsgrenzen und einer Phase mit Zielband und Lichtplan."""
    session = committed_session
    await ensure_sensor_types(session)
    grow = Grow(
        number=331,
        name="Logikprüfung",
        started_at=date(2026, 8, 1),
        safety_limits={"max_temperature": 27.0, "min_humidity": 40.0},
    )
    session.add(grow)
    await session.flush()
    session.add(
        GrowPhase(
            grow_id=grow.id,
            name="flowering",
            ordinal=0,
            started_at=datetime(2026, 8, 1, tzinfo=UTC),
            targets={"humidity": {"min": 45, "target": 55, "max": 62}},
            light_schedule={"on": "06:00", "off": "00:00"},
        )
    )
    await session.commit()
    return {"grow_id": grow.id}


async def _add_rule(client: AsyncClient, grow_id: str, **overrides: Any) -> None:
    base: dict[str, Any] = {
        "name": "regel",
        "trigger": {"key": "humidity", "hysteresis": {"on_above": 65, "off_below": 60}},
        "action": {"device": "exhaust-main", "power": True},
        "cooldown_s": 300,
    }
    rule = base | overrides
    response = await client.post("/api/v1/automations", json={"grow_id": grow_id, "rule": rule})
    assert response.status_code == 201, response.json()


async def _check(client: AsyncClient, grow_id: str) -> dict[str, Any]:
    response = await client.get(
        "/api/v1/automations/consistency-check", params={"grow_id": grow_id}
    )
    assert response.status_code == 200
    return dict(response.json())


def _codes(body: dict[str, Any]) -> list[str]:
    return [finding["code"] for finding in body["findings"]]


async def test_an_empty_rule_set_has_no_findings(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    body = await _check(client, setup["grow_id"])
    assert body["findings"] == []
    assert body["checked_rules"] == 0
    assert body["phase_name"] == "flowering"


async def test_two_switching_rules_on_the_same_device_are_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await _add_rule(
        client,
        setup["grow_id"],
        name="feuchte-hoch",
        trigger={"key": "humidity", "hysteresis": {"on_above": 65, "off_below": 60}},
    )
    await _add_rule(
        client,
        setup["grow_id"],
        name="temperatur-hoch",
        trigger={"key": "temperature", "hysteresis": {"on_above": 26, "off_below": 24}},
    )
    body = await _check(client, setup["grow_id"])
    assert "same_device_multiple_rules" in _codes(body)
    finding = next(f for f in body["findings"] if f["code"] == "same_device_multiple_rules")
    assert set(finding["rule_names"]) == {"feuchte-hoch", "temperatur-hoch"}
    assert finding["severity"] == "warning"


async def test_one_switching_rule_alone_is_not_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await _add_rule(client, setup["grow_id"])
    body = await _check(client, setup["grow_id"])
    assert "same_device_multiple_rules" not in _codes(body)


async def test_a_threshold_rule_next_to_a_pid_controller_on_the_same_device_is_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """WP-364: der ursprüngliche Check verlangte `action.power` und
    `trigger.hysteresis` und war damit blind für jede Kombination mit einem
    PID-Regler (`action.pid`, `trigger.continuous`) — genau der Vorfall auf
    `site-001`, der diesen Test ausgelöst hat: eine Schwellwertregel für die Feuchte
    neben einem PID-Regler für die Temperatur, beide auf derselben Abluft."""
    await _add_rule(
        client,
        setup["grow_id"],
        name="feuchte-hoch",
        trigger={"key": "humidity", "hysteresis": {"on_above": 65, "off_below": 60}},
    )
    await _add_rule(
        client,
        setup["grow_id"],
        name="temperatur-pid",
        trigger={"key": "temperature", "continuous": True},
        action={
            "device": "exhaust-main",
            "pid": {"direction": "inverse", "kp": 20.0, "ki": 0.4, "sample_interval_s": 60},
        },
        cooldown_s=0,
    )
    body = await _check(client, setup["grow_id"])
    assert "same_device_multiple_rules" in _codes(body)
    finding = next(f for f in body["findings"] if f["code"] == "same_device_multiple_rules")
    assert set(finding["rule_names"]) == {"feuchte-hoch", "temperatur-pid"}


async def test_a_role_rule_next_to_a_device_rule_on_one_of_its_devices_is_flagged(
    committed_session: AsyncSession, client: AsyncClient, setup: dict[str, str]
) -> None:
    """WP-456a: dieselbe Lücke wie WP-364, eine Ebene weiter — eine Rollen-Regel
    ("Abluft" schaltet alle Abluft-Geräte) und eine direkt adressierte Regel auf
    einem dieser Geräte konkurrieren um denselben Ausgang, ohne dass die reine
    `Action.device`-Prüfung das je gesehen hätte."""
    committed_session.add(
        Device(
            id="exhaust-main",
            grow_id=setup["grow_id"],
            name="Main Exhaust",
            type="exhaust",
            role=DeviceRole.EXHAUST,
            driver_type="simulation",
            driver_config={},
        )
    )
    await committed_session.commit()

    await _add_rule(
        client,
        setup["grow_id"],
        name="abluft-rolle",
        trigger={"key": "humidity", "hysteresis": {"on_above": 65, "off_below": 60}},
        action={"role": "exhaust", "power": True},
    )
    await _add_rule(
        client,
        setup["grow_id"],
        name="abluft-geraet",
        trigger={"key": "temperature", "hysteresis": {"on_above": 26, "off_below": 24}},
    )
    body = await _check(client, setup["grow_id"])
    assert "same_device_multiple_rules" in _codes(body)
    finding = next(f for f in body["findings"] if f["code"] == "same_device_multiple_rules")
    assert set(finding["rule_names"]) == {"abluft-rolle", "abluft-geraet"}


async def test_a_role_rule_without_a_matching_device_is_not_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """Ohne ein Gerät dieser Rolle im Grow gibt es nichts, das kollidieren könnte —
    und ohne Gerätezuordnung (`ai_mode.py`) bleibt die Prüfung unverändert."""
    await _add_rule(
        client,
        setup["grow_id"],
        name="abluft-rolle",
        trigger={"key": "humidity", "hysteresis": {"on_above": 65, "off_below": 60}},
        action={"role": "exhaust", "power": True},
    )
    await _add_rule(
        client,
        setup["grow_id"],
        name="abluft-geraet",
        trigger={"key": "temperature", "hysteresis": {"on_above": 26, "off_below": 24}},
    )
    body = await _check(client, setup["grow_id"])
    assert "same_device_multiple_rules" not in _codes(body)


async def test_a_target_beyond_the_safety_temperature_limit_is_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await _add_rule(
        client,
        setup["grow_id"],
        name="ueberhitzt",
        trigger={"key": "temperature", "hysteresis": {"on_above": 30, "off_below": 28}},
    )
    body = await _check(client, setup["grow_id"])
    assert "target_exceeds_safety_limit" in _codes(body)


async def test_a_target_below_the_safety_humidity_limit_is_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await _add_rule(
        client,
        setup["grow_id"],
        name="zu-trocken",
        trigger={"key": "humidity", "hysteresis": {"on_below": 35, "off_above": 39}},
    )
    body = await _check(client, setup["grow_id"])
    assert "target_below_safety_limit" in _codes(body)


async def test_an_action_output_outside_the_configured_device_range_is_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    response = await client.put(
        f"/api/v1/safety/{setup['grow_id']}",
        json={"device_ranges": {"exhaust-main": {"minimum": 30, "maximum": 75}}},
    )
    assert response.status_code == 200, response.json()
    await _add_rule(
        client,
        setup["grow_id"],
        name="volle-power",
        trigger={"key": "humidity", "threshold": {"above": 62}},
        action={"device": "exhaust-main", "output": 90},
    )
    body = await _check(client, setup["grow_id"])
    assert "action_outside_device_range" in _codes(body)


async def test_a_narrow_hysteresis_gap_is_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await _add_rule(
        client,
        setup["grow_id"],
        name="knapp",
        trigger={"key": "humidity", "hysteresis": {"on_above": 61, "off_below": 60}},
    )
    body = await _check(client, setup["grow_id"])
    assert "narrow_hysteresis_gap" in _codes(body)


async def test_a_short_cooldown_is_flagged(client: AsyncClient, setup: dict[str, str]) -> None:
    await _add_rule(
        client,
        setup["grow_id"],
        name="hektisch",
        trigger={"key": "humidity", "hysteresis": {"on_above": 65, "off_below": 60}},
        cooldown_s=30,
    )
    body = await _check(client, setup["grow_id"])
    assert "short_cooldown" in _codes(body)


async def test_a_target_far_from_the_phase_band_is_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await _add_rule(
        client,
        setup["grow_id"],
        name="voellig-daneben",
        trigger={"key": "humidity", "hysteresis": {"on_above": 95, "off_below": 90}},
    )
    body = await _check(client, setup["grow_id"])
    assert "target_far_from_phase_band" in _codes(body)


async def test_a_target_inside_the_phase_band_is_not_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await _add_rule(
        client,
        setup["grow_id"],
        name="im-band",
        trigger={"key": "humidity", "hysteresis": {"on_above": 63, "off_below": 58}},
    )
    body = await _check(client, setup["grow_id"])
    assert "target_far_from_phase_band" not in _codes(body)


async def test_a_light_rule_referencing_a_phase_without_a_schedule_is_flagged(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    session_grow_id = setup["grow_id"]
    await _add_rule(
        client,
        session_grow_id,
        name="lichtplan-vegi",
        trigger={"source": "clock", "continuous": True},
        conditions={"phase": "vegetative"},
        action={"device": "light-main", "light": {}},
        cooldown_s=0,
    )
    body = await _check(client, session_grow_id)
    assert "light_rule_without_schedule" in _codes(body)


async def test_an_unreadable_light_schedule_does_not_crash_the_check(
    client: AsyncClient, setup: dict[str, str], committed_session: AsyncSession
) -> None:
    """**Der Fund auf `site-001`, direkt nach dem ersten echten Aufruf dieses Knopfs.**

    Eine ältere Phase (Trocknung/Fermentation, vor der heutigen Validierung angelegt)
    trug `{"on": "off", "off": "off"}` als Lichtplan — kein echter Zeitplan, sondern ein
    Vermerk "dauerhaft dunkel". `schedule_from` wirft hier absichtlich (siehe dessen
    Docstring), und das war beim Aufbau von `phases_with_light_schedule` nicht
    abgefangen: der Endpunkt antwortete mit 500, statt die Phase einfach als "kein
    Lichtplan" zu zählen — wie jeder andere Aufrufer von `schedule_from` es tut.
    """
    session_grow_id = setup["grow_id"]
    committed_session.add(
        GrowPhase(
            grow_id=session_grow_id,
            name="drying",
            ordinal=1,
            targets={},
            light_schedule={"on": "off", "off": "off"},
        )
    )
    await committed_session.commit()

    body = await _check(client, session_grow_id)
    assert body["findings"] == []


async def test_a_disabled_rule_does_not_trigger_a_same_device_conflict(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    await _add_rule(
        client,
        setup["grow_id"],
        name="aktiv",
        trigger={"key": "humidity", "hysteresis": {"on_above": 65, "off_below": 60}},
    )
    await _add_rule(
        client,
        setup["grow_id"],
        name="abgeschaltet",
        trigger={"key": "temperature", "hysteresis": {"on_above": 26, "off_below": 24}},
        enabled=False,
    )
    body = await _check(client, setup["grow_id"])
    assert "same_device_multiple_rules" not in _codes(body)


async def test_duplicate_rule_names_are_flagged(client: AsyncClient, setup: dict[str, str]) -> None:
    await _add_rule(
        client, setup["grow_id"], name="zwilling", action={"device": "a", "power": True}
    )
    await _add_rule(
        client, setup["grow_id"], name="zwilling", action={"device": "b", "power": True}
    )
    body = await _check(client, setup["grow_id"])
    assert "duplicate_rule_name" in _codes(body)


async def test_an_unknown_grow_is_404(client: AsyncClient) -> None:
    response = await client.get(
        "/api/v1/automations/consistency-check", params={"grow_id": "does-not-exist"}
    )
    assert response.status_code == 404


async def test_a_threshold_rule_with_release_next_to_a_pid_is_only_informational(
    client: AsyncClient, setup: dict[str, str]
) -> None:
    """WP-433: mit Freigabeschwelle hält die Schwellwertregel ihren Ausgang — das ist der
    abgesicherte Fall und keine Warnung mehr."""
    await _add_rule(
        client,
        setup["grow_id"],
        name="feuchte-hoch",
        trigger={"key": "humidity", "threshold": {"above": 66, "release": 63}},
        action={"device": "exhaust-main", "output": 90},
        priority="high",
    )
    await _add_rule(
        client,
        setup["grow_id"],
        name="temperatur-pid",
        trigger={"key": "temperature", "continuous": True},
        action={
            "device": "exhaust-main",
            "pid": {"direction": "inverse", "kp": 20.0, "ki": 0.4, "sample_interval_s": 60},
        },
        cooldown_s=0,
    )
    body = await _check(client, setup["grow_id"])
    assert "same_device_multiple_rules" not in _codes(body)
    finding = next(f for f in body["findings"] if f["code"] == "same_device_arbitrated")
    assert finding["severity"] == "info"
