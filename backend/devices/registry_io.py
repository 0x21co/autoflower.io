"""Import und Export der Device Registry als YAML (Spec §10).

Das Format ist genau das Beispiel aus Spec §10 — eine Datei, die ein Benutzer von Hand
schreiben und in ein anderes Setup übernehmen kann:

```yaml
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
```

`zone` ist der Zonen-**Schlüssel**, nicht die UUID: eine exportierte Datei soll in
einem anderen Grow einsetzbar sein. Beim Import wird der Schlüssel im Zielgrow
aufgelöst; fehlt die Zone, wird das Gerät ohne Zone angelegt und der Fall gemeldet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from devices.config_check import check_driver_config
from devices.models import ControlMode, Device, DeviceRole
from devices.models import DeviceState as DeviceStateRow
from devices.registry import DriverRegistry
from grow.models import Zone

log = get_logger(__name__)


@dataclass(slots=True)
class ImportReport:
    """Was der Import getan hat — und was nicht.

    Ein Import, der stillschweigend Geräte überspringt, ist schlimmer als einer, der
    abbricht. Deshalb wird jede Auslassung mit Grund gemeldet.
    """

    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.skipped


async def export_devices(session: AsyncSession, grow_id: str | None = None) -> str:
    """Exportiert Geräte als YAML im Format aus Spec §10."""
    query = select(Device).order_by(Device.id)
    if grow_id is not None:
        query = query.where(Device.grow_id == grow_id)
    devices = (await session.scalars(query)).all()

    zone_keys: dict[str, str] = {}
    for zone in (await session.scalars(select(Zone))).all():
        zone_keys[zone.id] = zone.key

    entries: list[dict[str, Any]] = []
    for device in devices:
        entry: dict[str, Any] = {
            "id": device.id,
            "name": device.name,
            "type": device.type,
            "driver": {"type": device.driver_type, **device.driver_config},
            "limits": {"minimum": device.min_output, "maximum": device.max_output},
        }
        if device.zone_id and device.zone_id in zone_keys:
            entry["zone"] = zone_keys[device.zone_id]
        if device.role is not None:
            # Die Rolle geht **mit**, anders als beim Grow-Profil: dort stehen keine
            # Geräte-IDs, hier ist die Datei ohnehin eine Geräteliste dieser Anlage.
            entry["role"] = device.role.value
        if device.control_mode is not ControlMode.ON_OFF:
            entry["control_mode"] = device.control_mode.value
        if device.rated_power_w is not None:
            entry["rated_power_w"] = device.rated_power_w
        if device.min_switch_interval_s:
            entry["min_switch_interval_s"] = device.min_switch_interval_s
        if device.max_runtime_s is not None:
            entry["max_runtime_s"] = device.max_runtime_s
        if not device.enabled:
            entry["enabled"] = False
        if device.description:
            entry["description"] = device.description
        entries.append(entry)

    return yaml.safe_dump(
        {"devices": entries}, sort_keys=False, allow_unicode=True, default_flow_style=False
    )


async def import_devices(
    session: AsyncSession,
    document: str,
    registry: DriverRegistry,
    grow_id: str | None = None,
    replace: bool = False,
) -> ImportReport:
    """Importiert Geräte aus YAML.

    `replace=False` lässt vorhandene Geräte unangetastet — der übliche Fall, wenn man
    eine Datei ein zweites Mal einliest. `replace=True` aktualisiert sie.
    """
    report = ImportReport()
    data = yaml.safe_load(document)
    if not isinstance(data, dict) or not isinstance(data.get("devices"), list):
        report.skipped.append(("", "erwartet ein Objekt mit der Liste 'devices'"))
        return report

    zones: dict[str, str] = {}
    zone_query = select(Zone)
    if grow_id is not None:
        zone_query = zone_query.where(Zone.grow_id == grow_id)
    for zone in (await session.scalars(zone_query)).all():
        zones[zone.key] = zone.id

    for raw in data["devices"]:
        if not isinstance(raw, dict) or "id" not in raw:
            report.skipped.append((str(raw)[:40], "kein Objekt mit 'id'"))
            continue
        device_id = str(raw["id"])

        driver = raw.get("driver")
        if not isinstance(driver, dict) or "type" not in driver:
            report.skipped.append((device_id, "'driver.type' fehlt"))
            continue
        driver_type = str(driver["type"])
        plugin = registry.get(driver_type)
        if plugin is None:
            report.skipped.append((device_id, f"Treiber '{driver_type}' nicht verfuegbar"))
            continue

        config = {key: value for key, value in driver.items() if key != "type"}
        check = check_driver_config(config, plugin.config_schema)
        if not check.ok:
            report.skipped.append((device_id, check.message()))
            continue
        config.update(check.defaults)

        zone_key = raw.get("zone")
        zone_id: str | None = None
        if isinstance(zone_key, str):
            zone_id = zones.get(zone_key)
            if zone_id is None:
                report.warnings.append(
                    f"{device_id}: Zone '{zone_key}' im Zielgrow nicht vorhanden"
                )

        raw_limits = raw.get("limits")
        limits: dict[str, Any] = raw_limits if isinstance(raw_limits, dict) else {}
        existing = await session.get(Device, device_id)
        if existing is not None and not replace:
            report.skipped.append((device_id, "existiert bereits (replace=false)"))
            continue

        device = existing or Device(id=device_id, driver_type=driver_type, name=device_id, type="")
        device.name = str(raw.get("name", device_id))
        device.type = str(raw.get("type", device.type or "unknown"))
        device.driver_type = driver_type
        device.driver_config = config
        device.zone_id = zone_id
        if grow_id is not None:
            device.grow_id = grow_id
        device.min_output = float(limits.get("minimum", 0.0))
        device.max_output = float(limits.get("maximum", 100.0))
        device.enabled = bool(raw.get("enabled", True))
        device.description = raw.get("description")
        if "role" in raw:
            try:
                device.role = DeviceRole(str(raw["role"])) if raw["role"] else None
            except ValueError:
                # Nicht still auf `None` fallen: ein Gerät ohne Rolle ist für den
                # AI-Modus unsichtbar, und „unsichtbar, weil vertippt" ist der Fehler,
                # den man erst bemerkt, wenn nicht geregelt wird.
                report.warnings.append(
                    f"{device_id}: unbekannte Rolle '{raw['role']}' — bekannt: "
                    f"{', '.join(item.value for item in DeviceRole)}"
                )
        if "control_mode" in raw:
            device.control_mode = ControlMode(str(raw["control_mode"]))
        if "rated_power_w" in raw:
            device.rated_power_w = float(raw["rated_power_w"])
        if "min_switch_interval_s" in raw:
            device.min_switch_interval_s = int(raw["min_switch_interval_s"])
        if "max_runtime_s" in raw:
            device.max_runtime_s = int(raw["max_runtime_s"])

        if existing is None:
            session.add(device)
            await session.flush()
            session.add(DeviceStateRow(device_id=device.id))
            report.created.append(device_id)
        else:
            report.updated.append(device_id)

    await session.flush()
    log.info(
        "Geraete importiert",
        extra={
            "created": len(report.created),
            "updated": len(report.updated),
            "skipped": len(report.skipped),
        },
    )
    return report
