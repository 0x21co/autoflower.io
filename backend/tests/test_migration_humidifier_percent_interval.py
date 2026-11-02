"""WP-539: vorhandene Prozent-Luftbefeuchter bekommen die Mindestschaltzeit."""

from __future__ import annotations

import importlib

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from devices.models import ControlMode, Device, DeviceRole


def _device(device_id: str, role: DeviceRole, mode: ControlMode, interval: int) -> Device:
    return Device(
        id=device_id,
        name=device_id,
        type="x",
        role=role,
        driver_type="simulation",
        control_mode=mode,
        min_switch_interval_s=interval,
    )


async def test_percent_humidifiers_without_an_interval_get_one(
    committed_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    committed_session.add_all(
        [
            _device("bef-null", DeviceRole.HUMIDIFIER, ControlMode.PERCENT, 0),
            _device("bef-eigen", DeviceRole.HUMIDIFIER, ControlMode.PERCENT, 120),
            _device("abluft", DeviceRole.EXHAUST, ControlMode.PERCENT, 0),
        ]
    )
    await committed_session.commit()

    migration = importlib.import_module("migrations.versions.0076_humidifier_percent_interval")

    def migrate(sync_session: Session) -> None:
        connection = sync_session.connection()
        monkeypatch.setattr(migration.op, "execute", lambda sql: connection.execute(text(sql)))
        migration.upgrade()

    await committed_session.run_sync(migrate)
    await committed_session.commit()

    ergebnis = await committed_session.execute(
        text("SELECT id, min_switch_interval_s FROM device ORDER BY id")
    )
    rows: dict[str, int] = {str(zeile[0]): int(zeile[1]) for zeile in ergebnis.all()}
    assert rows["bef-null"] == 600
    assert rows["bef-eigen"] == 120, "ein bewusst gesetzter Wert bleibt"
    assert rows["abluft"] == 0, "andere Rollen bleiben unberührt"
