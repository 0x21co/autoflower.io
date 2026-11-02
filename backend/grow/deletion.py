"""Explicit full deletion, including non-FK history and retryable media cleanup."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from uuid import UUID

from sqlalchemy import Column, String, Table, delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.database import Base
from devices.models import Device
from grow.models import Grow
from media.models import Camera, Image
from media.storage import ImageStore
from sensors.models import Sensor

HARDWARE = {"sensor", "device", "camera"}

KEPT = {"ai_usage"}
"""Tables that survive a grow deletion, with grow_id set to NULL instead (WP-152).

`ai_usage` records that a model call happened - surface, provider, model, time. No
question, no answer, no measurement: nothing of the grow itself. It stays for two
reasons. The call cost money, and a cost record that disappears with its subject is
not one. And the daily limit counts these rows: purging them would let anyone reset
the limit by deleting a grow.
"""


def grow_tables() -> list[Table]:
    # All registered models, including history deliberately stored without a FK.
    return [
        t
        for t in Base.metadata.sorted_tables
        if "grow_id" in t.c and t.name not in HARDWARE and t.name not in KEPT
    ]


async def aggregate_tables(session: AsyncSession) -> list[Table]:
    # Target only this grow in the materialization tables. A full refresh would
    # erase other grows' aggregates whose raw data has already expired (5 years).
    rows = await session.execute(
        text("""
        SELECT materialization_hypertable_schema, materialization_hypertable_name
        FROM timescaledb_information.continuous_aggregates
        WHERE view_schema = 'public'
          AND view_name IN ('measurement_1m', 'measurement_5m', 'measurement_1h',
                            'derived_metric_1m', 'derived_metric_5m', 'derived_metric_1h')
    """)
    )
    from sqlalchemy import MetaData

    return [
        Table(name, MetaData(), Column("grow_id", String), schema=schema) for schema, name in rows
    ]


async def inventory(session: AsyncSession, grow_id: str) -> dict[str, int]:
    return {
        table.name: await session.scalar(
            select(func.count()).select_from(table).where(table.c.grow_id == grow_id)
        )
        or 0
        for table in grow_tables()
    }


def _manifest(store: ImageStore, grow_id: str) -> Path:
    return store.root / ".grow-deletions" / f"{UUID(grow_id)}.json"


def _safe_path(store: ImageStore, relative: str) -> Path:
    root = store.root.resolve()
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or target == root:
        raise ValueError("Ungültiger Medienpfad")
    return target


def prepare_files(store: ImageStore, grow_id: str, paths: list[str]) -> None:
    for path in paths:
        _safe_path(store, path)
    manifest = _manifest(store, grow_id)
    manifest.parent.mkdir(parents=True, exist_ok=True)
    temporary = manifest.with_suffix(".tmp")
    temporary.write_text(json.dumps(paths))
    temporary.replace(manifest)


def remove_files(store: ImageStore, grow_id: str) -> bool:
    """Keep the manifest on failure; retry also after a process restart."""
    manifest = _manifest(store, grow_id)
    if not manifest.exists():
        return True
    try:
        for relative in json.loads(manifest.read_text()):
            target = _safe_path(store, relative)
            target.unlink(missing_ok=True)
            parent = target.parent
            while parent != store.root.resolve():
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
        manifest.unlink(missing_ok=True)
    except (OSError, ValueError):
        return False
    return True


async def retry_cleanup(session: AsyncSession, store: ImageStore) -> None:
    for manifest in (store.root / ".grow-deletions").glob("*.json"):
        # Never remove media if the DB transaction rolled back or is still running.
        if await session.get(Grow, manifest.stem) is None:
            await asyncio.to_thread(remove_files, store, manifest.stem)


async def purge(session: AsyncSession, grow: Grow, store: ImageStore) -> tuple[list[str], bool]:
    grow_id = grow.id
    paths = list(await session.scalars(select(Image.path).where(Image.grow_id == grow_id)))
    await asyncio.to_thread(prepare_files, store, grow_id, paths)
    devices = list(await session.scalars(select(Device.id).where(Device.grow_id == grow_id)))
    # Reusable hardware must not cascade-delete history belonging to another grow.
    for model in (Sensor, Device, Camera):
        await session.execute(
            update(model)
            .where(model.grow_id == grow_id)
            .values(
                grow_id=None,
                zone_id=None,
                enabled=False,
            )
        )
    for table in reversed(grow_tables()):
        await session.execute(delete(table).where(table.c.grow_id == grow_id))
    for table in await aggregate_tables(session):
        await session.execute(delete(table).where(table.c.grow_id == grow_id))
    await session.execute(delete(Grow).where(Grow.id == grow_id))
    await session.commit()
    return devices, await asyncio.to_thread(remove_files, store, grow_id)
