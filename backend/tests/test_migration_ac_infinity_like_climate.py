"""WP-546: Migration 0077 ergänzt `ai_mode_config` und senkt die Abluft-Obergrenze."""

from __future__ import annotations

import importlib
from datetime import date

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from devices.models import ControlMode, Device, DeviceRole
from grow.models import Grow, GrowStatus


async def test_config_is_added_but_existing_keys_and_limits_stay(
    committed_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    highest = await committed_session.scalar(select(func.max(Grow.number)))
    committed_session.add(
        Grow(
            number=int(highest or 0) + 1,
            name="Migration",
            status=GrowStatus.ACTIVE,
            started_at=date(2026, 6, 1),
            ai_mode_config={"exhaust_base_output": 45.0, "leading_metric": "vpd"},
        )
    )
    committed_session.add_all(
        [
            Device(
                id="m-abluft90",
                name="a",
                type="x",
                role=DeviceRole.EXHAUST,
                driver_type="simulation",
                control_mode=ControlMode.PERCENT,
                max_output=90.0,
            ),
            Device(
                id="m-abluft70",
                name="b",
                type="x",
                role=DeviceRole.EXHAUST,
                driver_type="simulation",
                control_mode=ControlMode.PERCENT,
                max_output=70.0,
            ),
        ]
    )
    await committed_session.commit()

    migration = importlib.import_module("migrations.versions.0077_ac_infinity_like_climate")

    def migrate(sync_session: Session) -> None:
        connection = sync_session.connection()
        monkeypatch.setattr(migration.op, "execute", lambda sql: connection.execute(text(sql)))
        migration.upgrade()

    await committed_session.run_sync(migrate)
    await committed_session.commit()

    config = (
        await committed_session.execute(
            text("SELECT ai_mode_config FROM grow WHERE name = 'Migration'")
        )
    ).scalar_one()
    assert config["exhaust_base_output"] == 45.0, "bewusst gesetzter Wert bleibt"
    assert config["humidifier_mode"] == "stage"
    assert config["temperature_tolerance"] == 1.0
    limits = {
        str(r[0]): float(r[1])
        for r in (
            await committed_session.execute(
                text("SELECT id, max_output FROM device WHERE id LIKE 'm-abluft%'")
            )
        ).all()
    }
    assert limits == {"m-abluft90": 80.0, "m-abluft70": 70.0}


async def test_vpd_boost_is_added_without_overwriting(
    committed_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WP-546b: Migration 0078 setzt `vpd_boost_output`, ein eigener Wert bleibt."""
    highest = await committed_session.scalar(select(func.max(Grow.number)))
    committed_session.add_all(
        [
            Grow(
                number=int(highest or 0) + 10,
                name="VpdNeu",
                status=GrowStatus.ACTIVE,
                started_at=date(2026, 6, 1),
            ),
            Grow(
                number=int(highest or 0) + 11,
                name="VpdEigen",
                status=GrowStatus.ACTIVE,
                started_at=date(2026, 6, 1),
                ai_mode_config={"vpd_boost_output": 40.0},
            ),
        ]
    )
    await committed_session.commit()

    migration = importlib.import_module("migrations.versions.0078_vpd_exhaust_boost")

    def migrate(sync_session: Session) -> None:
        connection = sync_session.connection()
        monkeypatch.setattr(migration.op, "execute", lambda sql: connection.execute(text(sql)))
        migration.upgrade()

    await committed_session.run_sync(migrate)
    await committed_session.commit()

    rows = {
        str(r[0]): r[1]["vpd_boost_output"]
        for r in (
            await committed_session.execute(
                text("SELECT name, ai_mode_config FROM grow WHERE name LIKE 'Vpd%'")
            )
        ).all()
    }
    assert rows == {"VpdNeu": 60.0, "VpdEigen": 40.0}


async def test_stage_humidifier_becomes_vpd_stage(
    committed_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WP-546c: Migration 0079 stellt `stage` auf `vpd_stage`, andere Werte bleiben."""
    highest = await committed_session.scalar(select(func.max(Grow.number)))
    committed_session.add_all(
        [
            Grow(
                number=int(highest or 0) + 20,
                name="StageAlt",
                status=GrowStatus.ACTIVE,
                started_at=date(2026, 6, 1),
                ai_mode_config={"humidifier_mode": "stage"},
            ),
            Grow(
                number=int(highest or 0) + 21,
                name="PidAlt",
                status=GrowStatus.ACTIVE,
                started_at=date(2026, 6, 1),
                ai_mode_config={"humidifier_mode": "pid"},
            ),
        ]
    )
    await committed_session.commit()

    migration = importlib.import_module("migrations.versions.0079_humidifier_vpd_stage")

    def migrate(sync_session: Session) -> None:
        connection = sync_session.connection()
        monkeypatch.setattr(migration.op, "execute", lambda sql: connection.execute(text(sql)))
        migration.upgrade()

    await committed_session.run_sync(migrate)
    await committed_session.commit()

    rows = {
        str(r[0]): r[1]["humidifier_mode"]
        for r in (
            await committed_session.execute(
                text("SELECT name, ai_mode_config FROM grow WHERE name IN ('StageAlt', 'PidAlt')")
            )
        ).all()
    }
    assert rows == {"StageAlt": "vpd_stage", "PidAlt": "pid"}
