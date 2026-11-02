"""Full deletion is isolated, confirmed and cleans up actual media files."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import Settings
from core.database import Database
from grow.deletion import aggregate_tables, inventory, retry_cleanup
from media.storage import ImageStore
from sensors.models import DerivedMetric, Measurement, Sensor
from tests.conftest import ensure_sensor_types
from tests.test_api_images import upload


async def test_full_purge_and_sensor_reuse(
    client: AsyncClient, committed_session: AsyncSession, settings: Settings
) -> None:
    await ensure_sensor_types(committed_session)
    await committed_session.commit()
    old = (await client.post("/api/v1/grows", json={"name": "Alt"})).json()
    other = (await client.post("/api/v1/grows", json={"name": "Bleibt"})).json()
    sensor = (
        await client.post(
            "/api/v1/sensors",
            json={
                "name": "Wiederverwendbar",
                "sensor_type_id": "temperature",
                "grow_id": old["id"],
                "offset": 1.5,
            },
        )
    ).json()
    now = datetime.now(UTC) - timedelta(days=10)
    for grow in (old, other):
        committed_session.add(
            Measurement(
                time=now if grow == old else now.replace(microsecond=0),
                sensor_id=sensor["id"],
                grow_id=grow["id"],
                sensor_type_id="temperature",
                value=24,
                unit="celsius",
            )
        )
        committed_session.add(
            DerivedMetric(time=now, grow_id=grow["id"], metric="vpd", value=1, unit="kPa")
        )
    await committed_session.commit()
    for name in (
        "measurement_1m",
        "measurement_5m",
        "measurement_1h",
        "derived_metric_1m",
        "derived_metric_5m",
        "derived_metric_1h",
    ):
        connection = await committed_session.connection(
            execution_options={"isolation_level": "AUTOCOMMIT"}
        )
        await connection.execute(text(f"CALL refresh_continuous_aggregate('{name}', NULL, NULL)"))
        await committed_session.commit()
    tables = ["public.measurement", "public.derived_metric"] + [
        f"{table.schema}.{table.name}" for table in await aggregate_tables(committed_session)
    ]
    await committed_session.commit()
    for table in tables:
        connection = await committed_session.connection(
            execution_options={"isolation_level": "AUTOCOMMIT"}
        )
        await connection.execute(
            text(
                "SELECT compress_chunk(c, if_not_compressed => true) "
                "FROM show_chunks(CAST(:table AS regclass)) c"
            ),
            {"table": table},
        )
        await committed_session.commit()
    image = (await upload(client, old["id"])).json()
    from automation.models import ActorType, Alert, AuditEntry, Severity, SubjectType

    for grow in (old, other):
        committed_session.add(
            Alert(
                grow_id=grow["id"],
                severity=Severity.WARNING,
                code="test",
                message="Test",
                raised_at=now,
            )
        )
        committed_session.add(
            AuditEntry(
                grow_id=grow["id"],
                actor_type=ActorType.USER,
                subject_type=SubjectType.GROW,
                subject_id=grow["id"],
                action="test",
                reason="Test",
                occurred_at=now,
            )
        )
    await committed_session.commit()
    keep_image = (await upload(client, other["id"])).json()
    assert (
        await client.post(f"/api/v1/grows/{old['id']}/purge", json={"confirmation": "Alt"})
    ).status_code == 409
    await client.patch(f"/api/v1/grows/{old['id']}", json={"status": "completed"})
    preview = (await client.get(f"/api/v1/grows/{old['id']}/deletion")).json()
    assert preview["counts"]["image"] == 1
    assert preview["counts"]["measurement"] == 1
    assert (
        await client.post(f"/api/v1/grows/{old['id']}/purge", json={"confirmation": "falsch"})
    ).status_code == 422
    response = await client.post(f"/api/v1/grows/{old['id']}/purge", json={"confirmation": "Alt"})
    assert response.status_code == 200, response.text
    assert response.json()["media_cleanup_pending"] is False
    assert not any((await inventory(committed_session, old["id"])).values())
    for name in (
        "measurement_1m",
        "measurement_5m",
        "measurement_1h",
        "derived_metric_1m",
        "derived_metric_5m",
        "derived_metric_1h",
    ):
        assert (
            await committed_session.scalar(
                text(f"SELECT count(*) FROM {name} WHERE grow_id = :id"), {"id": old["id"]}
            )
            == 0
        )
        assert (
            await committed_session.scalar(
                text(f"SELECT count(*) FROM {name} WHERE grow_id = :id"), {"id": other["id"]}
            )
            > 0
        )
    assert (await client.get(f"/api/v1/grows/{old['id']}")).status_code == 404
    assert not list(settings.media_root.rglob(f"{image['id']}.*"))
    assert list(settings.media_root.rglob(f"{keep_image['id']}.*"))
    assert (await inventory(committed_session, other["id"]))["measurement"] == 1
    row = await committed_session.get(Sensor, sensor["id"])
    assert row is not None, "die Hardware überlebt die Löschung — sie ist der Punkt der Sache"
    assert row.grow_id is None and row.enabled is False
    result = await client.patch(
        f"/api/v1/sensors/{sensor['id']}", json={"grow_id": other["id"], "enabled": True}
    )
    assert result.status_code == 200, result.text
    assert result.json()["offset"] == 1.5
    assert result.json()["grow_id"] == other["id"]


async def test_media_failure_is_retryable(
    client: AsyncClient,
    committed_session: AsyncSession,
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Retry"})).json()
    image = (await upload(client, grow["id"])).json()
    await client.patch(f"/api/v1/grows/{grow['id']}", json={"status": "aborted"})
    original = Path.unlink

    def fail_image(path: Path, missing_ok: bool = False) -> None:
        if path.suffix == ".png":
            raise PermissionError("test")
        original(path, missing_ok=missing_ok)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", fail_image)
        result = await client.post(
            f"/api/v1/grows/{grow['id']}/purge", json={"confirmation": "Retry"}
        )
    assert result.status_code == 200
    assert result.json()["media_cleanup_pending"] is True
    assert list(settings.media_root.rglob(f"{image['id']}.*"))
    await retry_cleanup(committed_session, ImageStore(settings))
    assert not list(settings.media_root.rglob(f"{image['id']}.*"))
    assert not list((settings.media_root / ".grow-deletions").glob("*.json"))


async def test_invalid_zone_or_grow_cannot_be_assigned(
    client: AsyncClient, committed_session: AsyncSession
) -> None:
    await ensure_sensor_types(committed_session)
    await committed_session.commit()
    a = (await client.post("/api/v1/grows", json={"name": "A"})).json()
    b = (await client.post("/api/v1/grows", json={"name": "B"})).json()
    zone = (await client.get(f"/api/v1/grows/{a['id']}/zones")).json()[0]
    sensor = (
        await client.post("/api/v1/sensors", json={"name": "S", "sensor_type_id": "temperature"})
    ).json()
    assert (
        await client.patch(
            f"/api/v1/sensors/{sensor['id']}", json={"grow_id": b["id"], "zone_id": zone["id"]}
        )
    ).status_code == 422
    assert (
        await client.patch(f"/api/v1/sensors/{sensor['id']}", json={"grow_id": "missing"})
    ).status_code == 422


async def test_pending_manifest_does_not_delete_uncommitted_grow(
    client: AsyncClient, committed_session: AsyncSession, settings: Settings
) -> None:
    from grow.deletion import prepare_files

    grow = (await client.post("/api/v1/grows", json={"name": "Still here"})).json()
    image = (await upload(client, grow["id"])).json()
    store = ImageStore(settings)
    paths = list(store.stored_files())
    prepare_files(store, grow["id"], paths)
    await retry_cleanup(committed_session, store)
    assert list(settings.media_root.rglob(f"{image['id']}.*"))
    assert store.stored_files() == set(paths)


async def test_prepare_failure_leaves_data_intact(
    client: AsyncClient, settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    grow = (await client.post("/api/v1/grows", json={"name": "Protected"})).json()
    image = (await upload(client, grow["id"])).json()
    await client.patch(f"/api/v1/grows/{grow['id']}", json={"status": "completed"})

    def fail(*args: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("grow.deletion.prepare_files", fail)
    result = await client.post(
        f"/api/v1/grows/{grow['id']}/purge", json={"confirmation": "Protected"}
    )
    assert result.status_code == 503
    assert (await client.get(f"/api/v1/grows/{grow['id']}")).status_code == 200
    assert list(settings.media_root.rglob(f"{image['id']}.*"))


async def test_operator_cannot_purge(
    settings: Settings, clean_database: Database, committed_session: AsyncSession
) -> None:
    from auth.models import Role
    from auth.service import create_user
    from tests.test_auth import GUT, NOW, guarded_client

    await create_user(committed_session, name="operator", password=GUT, role=Role.OPERATOR, now=NOW)
    await committed_session.commit()
    client = await guarded_client(settings, clean_database)
    try:
        await client.post("/api/v1/auth/login", json={"name": "operator", "password": GUT})
        assert (
            await client.post("/api/v1/grows/unknown/purge", json={"confirmation": "x"})
        ).status_code == 403
        assert (await client.get("/api/v1/grows/unknown/deletion")).status_code == 403
    finally:
        await client.aclose()
