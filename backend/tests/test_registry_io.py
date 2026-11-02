"""Import und Export der Device Registry (Spec §10)."""

from __future__ import annotations

from datetime import date

import pytest
import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from devices.models import ControlMode, Device
from devices.models import DeviceState as DeviceStateRow
from devices.registry import DriverRegistry
from devices.registry_io import export_devices, import_devices
from grow.models import Grow, Zone

DOCUMENT = """
devices:
  - id: exhaust-main
    name: Main Exhaust
    type: exhaust
    zone: canopy
    driver:
      type: mqtt
      grow: "001"
      node: node-01
      channel: 2
    limits:
      minimum: 20
      maximum: 100
    rated_power_w: 85
  - id: light-main
    name: Main Light
    type: light
    zone: canopy
    driver:
      type: simulation
      rated_power_w: 200
    limits:
      minimum: 60
      maximum: 100
"""


@pytest.fixture
def registry() -> DriverRegistry:
    instance = DriverRegistry()
    instance.discover()
    return instance


@pytest.fixture
async def grow(session: AsyncSession) -> Grow:
    grow = Grow(number=300, name="Registry", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    session.add(Zone(grow_id=grow.id, key="canopy", name="Canopy"))
    await session.flush()
    return grow


# ── Import ──────────────────────────────────────────────────────────────────────


async def test_import_creates_devices(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    report = await import_devices(session, DOCUMENT, registry, grow_id=grow.id)

    assert report.ok
    assert set(report.created) == {"exhaust-main", "light-main"}

    device = await session.get(Device, "exhaust-main")
    assert device is not None
    assert device.name == "Main Exhaust"
    assert device.driver_type == "mqtt"
    assert device.driver_config["grow"] == "001"
    assert device.driver_config["channel"] == 2
    assert device.min_output == 20.0
    assert device.rated_power_w == 85.0


async def test_zone_is_resolved_by_key_not_by_uuid(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    """Eine exportierte Datei soll in einem anderen Grow einsetzbar sein."""
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    device = await session.get(Device, "exhaust-main")
    assert device is not None
    zone = await session.get(Zone, device.zone_id)
    assert zone is not None
    assert zone.key == "canopy"


async def test_missing_zone_is_a_warning_not_a_failure(
    session: AsyncSession, registry: DriverRegistry
) -> None:
    """Ein Import in ein Setup ohne diese Zone soll durchlaufen und es sagen."""
    grow = Grow(number=301, name="Ohne Zone", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()

    report = await import_devices(session, DOCUMENT, registry, grow_id=grow.id)

    assert report.created
    assert any("canopy" in warning for warning in report.warnings)
    device = await session.get(Device, "exhaust-main")
    assert device is not None
    assert device.zone_id is None


async def test_defaults_from_the_driver_schema_are_filled_in(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    device = await session.get(Device, "light-main")
    assert device is not None
    assert device.driver_config["dimming"] is True


async def test_state_row_is_created_with_the_device(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    assert await session.get(DeviceStateRow, "light-main") is not None


async def test_unknown_driver_is_skipped_with_a_reason(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    document = "devices:\n  - id: x\n    driver:\n      type: gibt-es-nicht\n"
    report = await import_devices(session, document, registry, grow_id=grow.id)
    assert not report.ok
    assert report.skipped[0][0] == "x"
    assert "gibt-es-nicht" in report.skipped[0][1]


async def test_invalid_driver_config_is_skipped_with_a_reason(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    """Ohne diese Prüfung fiele ein Tippfehler erst beim Betrieb auf."""
    document = "devices:\n  - id: x\n    driver:\n      type: simulation\n      min_ouput: 20\n"
    report = await import_devices(session, document, registry, grow_id=grow.id)
    assert not report.ok
    assert "min_ouput" in report.skipped[0][1]


async def test_missing_driver_section_is_skipped(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    report = await import_devices(session, "devices:\n  - id: x\n", registry, grow_id=grow.id)
    assert report.skipped[0][1] == "'driver.type' fehlt"


async def test_wrong_top_level_shape_is_reported(
    session: AsyncSession, registry: DriverRegistry
) -> None:
    report = await import_devices(session, "- eine Liste\n", registry)
    assert not report.ok
    assert "devices" in report.skipped[0][1]


async def test_existing_device_is_left_alone_by_default(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    """Der übliche Fall, wenn man eine Datei ein zweites Mal einliest."""
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    report = await import_devices(session, DOCUMENT, registry, grow_id=grow.id)

    assert report.created == []
    assert not report.ok
    assert "existiert bereits" in report.skipped[0][1]


async def test_existing_device_can_be_replaced(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    changed = DOCUMENT.replace("minimum: 20", "minimum: 35")
    report = await import_devices(session, changed, registry, grow_id=grow.id, replace=True)

    assert set(report.updated) == {"exhaust-main", "light-main"}
    device = await session.get(Device, "exhaust-main")
    assert device is not None
    assert device.min_output == 35.0


# ── Export ──────────────────────────────────────────────────────────────────────


async def test_export_produces_the_format_from_the_specification(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    document = await export_devices(session, grow_id=grow.id)
    data = yaml.safe_load(document)

    entry = next(item for item in data["devices"] if item["id"] == "exhaust-main")
    assert entry["name"] == "Main Exhaust"
    assert entry["type"] == "exhaust"
    assert entry["zone"] == "canopy"
    assert entry["driver"]["type"] == "mqtt"
    assert entry["driver"]["channel"] == 2
    assert entry["limits"] == {"minimum": 20.0, "maximum": 100.0}


async def test_export_and_import_round_trip(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    """Was exportiert wurde, muss wieder einlesbar sein — sonst ist der Export
    höchstens Dekoration."""
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    document = await export_devices(session, grow_id=grow.id)

    other = Grow(number=302, name="Ziel", started_at=date(2026, 8, 1))
    session.add(other)
    await session.flush()
    session.add(Zone(grow_id=other.id, key="canopy", name="Canopy"))
    await session.flush()

    for device_id in ("exhaust-main", "light-main"):
        device = await session.get(Device, device_id)
        assert device is not None
        await session.delete(device)
    await session.flush()

    report = await import_devices(session, document, registry, grow_id=other.id)
    assert report.ok
    assert set(report.created) == {"exhaust-main", "light-main"}

    device = await session.get(Device, "exhaust-main")
    assert device is not None
    assert device.grow_id == other.id
    assert device.driver_config["channel"] == 2


async def test_export_omits_defaults_to_stay_readable(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    """Eine Datei voller Vorgabewerte ist von Hand nicht mehr lesbar."""
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    entry = yaml.safe_load(await export_devices(session, grow_id=grow.id))["devices"][0]
    assert "enabled" not in entry
    assert "max_runtime_s" not in entry


async def test_export_includes_disabled_state(
    session: AsyncSession, registry: DriverRegistry, grow: Grow
) -> None:
    await import_devices(session, DOCUMENT, registry, grow_id=grow.id)
    device = await session.get(Device, "light-main")
    assert device is not None
    device.enabled = False
    device.control_mode = ControlMode.PERCENT
    await session.flush()

    entry = next(
        item
        for item in yaml.safe_load(await export_devices(session, grow_id=grow.id))["devices"]
        if item["id"] == "light-main"
    )
    assert entry["enabled"] is False
    assert entry["control_mode"] == "percent"


async def test_export_of_an_empty_registry_is_valid_yaml(session: AsyncSession) -> None:
    assert yaml.safe_load(await export_devices(session)) == {"devices": []}
