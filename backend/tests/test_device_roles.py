"""Geräterollen und Rollenlage (WP-083, Spec §12).

Die Rolle ist das Bindeglied zwischen Rezept und Anlage: ein Template sagt „senke die
Feuchte", die Rolle sagt, **welches Gerät** in dieser Box das kann.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import Device, DeviceRole
from devices.roles import REQUIRED_ROLES, devices_for, report_for
from grow.models import Grow, GrowStatus


async def _grow(session: AsyncSession) -> Grow:
    grow = Grow(number=1, name="Testgrow", status=GrowStatus.ACTIVE, started_at=date(2026, 1, 1))
    session.add(grow)
    await session.flush()
    return grow


def _device(grow_id: str, device_id: str, role: DeviceRole | None, **over: Any) -> Device:
    return Device(
        id=device_id,
        grow_id=grow_id,
        name=device_id,
        type="irgendwas",
        role=role,
        driver_type="simulation",
        **over,
    )


# ── Rollenlage ──────────────────────────────────────────────────────────────────


async def test_a_grow_without_devices_misses_every_required_role(session: AsyncSession) -> None:
    grow = await _grow(session)
    report = await report_for(session, grow.id)
    assert not report.ok
    assert set(report.missing_required) == set(REQUIRED_ROLES)


async def test_the_two_required_roles_are_exhaust_and_circulation(session: AsyncSession) -> None:
    """Die Abluft ist das einzige Stellmittel, das Temperatur **und** Feuchte senkt.

    Die Umluft wirkt nicht auf einen Messwert, sondern auf die Grenzschicht am Blatt —
    ohne sie ist die gemessene Feuchte nicht die, die die Pflanze erlebt, und die
    VPD-Rechnung steht auf Sand.
    """
    grow = await _grow(session)
    session.add(_device(grow.id, "abluft", DeviceRole.EXHAUST))
    session.add(_device(grow.id, "umluft", DeviceRole.CIRCULATION))
    await session.flush()

    report = await report_for(session, grow.id)
    assert report.ok
    assert set(report.assigned) == {DeviceRole.EXHAUST, DeviceRole.CIRCULATION}


async def test_heating_and_humidifying_are_optional(session: AsyncSession) -> None:
    """Viele Zelte haben sie nicht. Ohne sie regelt der Modus nur in eine Richtung —
    eine Einbusse, kein Fehler. Gemeldet wird sie trotzdem."""
    grow = await _grow(session)
    session.add(_device(grow.id, "abluft", DeviceRole.EXHAUST))
    session.add(_device(grow.id, "umluft", DeviceRole.CIRCULATION))
    await session.flush()

    report = await report_for(session, grow.id)
    assert report.ok
    assert DeviceRole.HEATER in report.missing_optional
    assert DeviceRole.DEHUMIDIFIER in report.missing_optional


async def test_a_disabled_device_does_not_fill_its_role(session: AsyncSession) -> None:
    """**Sonst startet der AI-Modus in einer Lage, in der er nichts erreichen kann.**

    Ein abgeschaltetes Gerät regelt nicht. Es als besetzte Rolle zu führen hiesse, den
    Start zu erlauben und den Grund dafür nirgends zu nennen.
    """
    grow = await _grow(session)
    session.add(_device(grow.id, "abluft", DeviceRole.EXHAUST, enabled=False))
    session.add(_device(grow.id, "umluft", DeviceRole.CIRCULATION))
    await session.flush()

    report = await report_for(session, grow.id)
    assert not report.ok
    assert report.missing_required == [DeviceRole.EXHAUST]


async def test_devices_without_a_role_are_named_not_ignored(session: AsyncSession) -> None:
    """Für den AI-Modus sind sie unsichtbar — und „unsichtbar, weil niemand eine Rolle
    vergeben hat" ist der Fehler, den man erst bemerkt, wenn nicht geregelt wird."""
    grow = await _grow(session)
    session.add(_device(grow.id, "namenlos", None))
    await session.flush()

    report = await report_for(session, grow.id)
    assert report.unassigned_devices == ["namenlos"]


async def test_several_devices_may_share_a_role(session: AsyncSession) -> None:
    """Zwei Umluftventilatoren sind der Normalfall, nicht die Ausnahme."""
    grow = await _grow(session)
    session.add(_device(grow.id, "umluft-a", DeviceRole.CIRCULATION))
    session.add(_device(grow.id, "umluft-b", DeviceRole.CIRCULATION))
    await session.flush()

    report = await report_for(session, grow.id)
    assert report.assigned[DeviceRole.CIRCULATION] == ["umluft-a", "umluft-b"]


async def test_the_grouping_is_stable_across_calls(session: AsyncSession) -> None:
    """Eine Synthese, die je nach Zeilenreihenfolge der Datenbank anders ausfällt, wäre
    nicht mehr nachrechenbar (§17)."""
    grow = await _grow(session)
    for device_id in ("umluft-z", "umluft-a", "umluft-m"):
        session.add(_device(grow.id, device_id, DeviceRole.CIRCULATION))
    await session.flush()

    grouped = await devices_for(session, grow.id)
    assert [device.id for device in grouped[DeviceRole.CIRCULATION]] == [
        "umluft-a",
        "umluft-m",
        "umluft-z",
    ]


# ── Endpunkte ───────────────────────────────────────────────────────────────────


@pytest.fixture
async def grow_id(client: AsyncClient) -> str:
    response = await client.post("/api/v1/grows", json={"name": "Testgrow", "plant_count": 1})
    return str(response.json()["id"])


async def _create(client: AsyncClient, grow: str, device_id: str, **over: Any) -> Any:
    payload = {
        "id": device_id,
        "name": device_id,
        "type": "irgendwas",
        "grow_id": grow,
        "driver_type": "simulation",
        **over,
    }
    return await client.post("/api/v1/devices", json=payload)


async def test_a_role_can_be_set_and_read_back(client: AsyncClient, grow_id: str) -> None:
    response = await _create(client, grow_id, "abluft", role="exhaust")
    assert response.status_code == 201, response.text
    assert response.json()["role"] == "exhaust"


async def test_an_unknown_role_is_rejected(client: AsyncClient, grow_id: str) -> None:
    """**Der Grund, aus dem die Liste geschlossen ist.**

    Die Regelsynthese leitet aus der Rolle die Wirkrichtung ab. Bei freiem Text stünden
    „Abluft", „abluft" und `exhaust-main` als drei Rollen nebeneinander, und die Anlage
    müsste raten, welche davon kühlt. Eine Anlage, die dabei danebenliegt, heizt.
    """
    response = await _create(client, grow_id, "abluft", role="Abluft")
    assert response.status_code == 422


async def test_a_role_can_be_removed_again(client: AsyncClient, grow_id: str) -> None:
    await _create(client, grow_id, "abluft", role="exhaust")
    response = await client.patch("/api/v1/devices/abluft", json={"role": None})
    assert response.status_code == 200
    assert response.json()["role"] is None


async def test_the_role_report_is_readable(client: AsyncClient, grow_id: str) -> None:
    await _create(client, grow_id, "abluft", role="exhaust")
    await _create(client, grow_id, "ohne-rolle")

    body = (await client.get(f"/api/v1/devices/roles/{grow_id}")).json()
    assert body["ok"] is False
    assert body["missing_required"] == ["circulation"]
    assert body["assigned"] == {"exhaust": ["abluft"]}
    assert body["unassigned_devices"] == ["ohne-rolle"]


async def test_the_role_travels_with_the_device_export(client: AsyncClient, grow_id: str) -> None:
    """Anders als beim Grow-Profil: dort stehen keine Geräte-IDs, hier ist die Datei
    ohnehin die Geräteliste dieser Anlage."""
    await _create(client, grow_id, "abluft", role="exhaust")
    exported = await client.get("/api/v1/devices/export", params={"grow_id": grow_id})
    assert "role: exhaust" in exported.text

    await client.delete("/api/v1/devices/abluft")
    back = await client.post(
        "/api/v1/devices/import",
        content=exported.text,
        headers={"Content-Type": "application/yaml"},
        params={"grow_id": grow_id},
    )
    assert back.status_code == 200, back.text
    assert (await client.get("/api/v1/devices/abluft")).json()["role"] == "exhaust"


async def test_a_misspelled_role_in_an_import_is_warned_about(
    client: AsyncClient, grow_id: str
) -> None:
    """Nicht still auf „keine Rolle" fallen — das merkt man erst, wenn nicht geregelt wird."""
    document = (
        "devices:\n"
        "  - id: abluft\n"
        "    name: Abluft\n"
        "    type: exhaust\n"
        "    role: Abluft\n"
        "    driver: {type: simulation}\n"
    )
    response = await client.post(
        "/api/v1/devices/import",
        content=document,
        headers={"Content-Type": "application/yaml"},
        params={"grow_id": grow_id},
    )
    assert response.status_code == 200, response.text
    assert any("unbekannte Rolle" in warning for warning in response.json()["warnings"])
