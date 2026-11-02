"""Bestandsdaten der entfernten Nachtfeuchte-Funktion duerfen Backups nicht blockieren."""

from __future__ import annotations

import importlib
from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from ai.acknowledgement import AcknowledgementSubject, UserAcknowledgement
from ai.recommendations import Recommendation, Source, Status
from core.backup import dump


async def test_removed_night_humidity_rows_are_cleaned_before_backup(
    client: AsyncClient,
    committed_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    grow = (
        await client.post("/api/v1/grows", json={"name": "Altbestand", "plant_count": 1})
    ).json()
    now = datetime.now(UTC)
    kept = Recommendation(
        grow_id=grow["id"],
        key="valid",
        source=Source.ASSISTANT,
        title="Weiterhin gültig",
        observation="o",
        reasoning="r",
        expected_result="e",
        risk="r",
        confidence=0.5,
        status=Status.NEW,
        first_seen_at=now,
        last_seen_at=now,
    )
    removed = Recommendation(
        grow_id=grow["id"],
        key="night_humidity:old",
        source=Source.ASSISTANT,
        title="Alte Nachtfeuchte",
        observation="o",
        reasoning="r",
        expected_result="e",
        risk="r",
        confidence=0.5,
        status=Status.NEW,
        first_seen_at=now,
        last_seen_at=now,
    )
    committed_session.add_all([kept, removed])
    await committed_session.flush()
    committed_session.add(
        UserAcknowledgement(
            grow_id=grow["id"],
            subject_kind=AcknowledgementSubject.RECOMMENDATION,
            subject_id=removed.id,
            acknowledged_at=now,
        )
    )
    await committed_session.commit()
    await committed_session.execute(
        text("UPDATE recommendation SET source = 'NIGHT_HUMIDITY' WHERE id = :id"),
        {"id": removed.id},
    )
    await committed_session.commit()

    # Genau der Screenshot-Fehler: der Tabellenexport liest auch alte Enum-Werte.
    with pytest.raises(LookupError, match="NIGHT_HUMIDITY"):
        await dump(committed_session, tmp_path / "vorher")
    await committed_session.rollback()

    migration = importlib.import_module("migrations.versions.0075_clear_night_humidity")

    def migrate(sync_session: Session) -> None:
        connection = sync_session.connection()
        monkeypatch.setattr(migration.op, "execute", lambda sql: connection.execute(text(sql)))
        migration.upgrade()

    await committed_session.run_sync(migrate)
    await committed_session.commit()

    assert await committed_session.scalar(select(func.count()).select_from(Recommendation)) == 1
    assert (
        await committed_session.scalar(select(func.count()).select_from(UserAcknowledgement)) == 0
    )
    remaining = await committed_session.scalar(select(Recommendation))
    assert remaining is not None and remaining.id == kept.id
    result = await dump(committed_session, tmp_path / "nachher")
    assert result.path.joinpath("manifest.json").exists()
