"""Backup und Wiederherstellung (Spec §65, ADR-0012, WP-037a).

**Der einzige Test, der etwas beweist, ist der Rundlauf:** schreiben, leeren,
zurückspielen, vergleichen. Ein Dump kann vollständig aussehen, Prüfsummen tragen und
beim Laden scheitern — genau das ist beim ersten Lauf passiert (Zeitstempel als Text, und
asyncpg will `datetime`). Ein Backup, das nie zurückgespielt wurde, ist eine Vermutung.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from core.backup import dump, restore, row_counts, tables, verify_files
from grow.models import CostCategory, CostEntry, EventSource, Grow, GrowEvent, Zone
from media.models import Image, ImageFormat, ImageKind
from tests.conftest import ensure_sensor_types
from tests.test_media_storage import png

NOON = datetime(2026, 8, 5, 12, tzinfo=UTC)


@pytest.fixture
async def filled(committed_session: AsyncSession, tmp_path: Path) -> dict[str, Any]:
    """Ein Grow mit Zeilen in mehreren Tabellen, davon je eine mit Enum, Datum und JSONB.

    Genau diese drei Spaltenarten sind es, an denen ein logisches Backup scheitert.
    """
    await ensure_sensor_types(committed_session)
    grow = Grow(number=880, name="Backup", started_at=date(2026, 8, 1))
    committed_session.add(grow)
    await committed_session.flush()

    zone = Zone(grow_id=grow.id, key="canopy", name="Canopy")
    committed_session.add(zone)
    await committed_session.flush()

    image_bytes = png(16, 16)
    media = tmp_path / "media"
    relative = "2026/08/05/bild.png"
    (media / "2026/08/05").mkdir(parents=True)
    (media / relative).write_bytes(image_bytes)

    committed_session.add_all(
        [
            GrowEvent(
                grow_id=grow.id,
                occurred_at=NOON,
                type="irrigation",
                source=EventSource.MANUAL,
                title="2,5 Liter gegossen",
                payload={"amount_ml": 2500, "note": "mit Komma, und Umlaut ä"},
            ),
            CostEntry(
                grow_id=grow.id,
                category=CostCategory.WATER,
                label="Gießwasser",
                amount=4.2,
                quantity=81.2,
                unit="l",
                occurred_on=date(2026, 8, 2),
            ),
            Image(
                grow_id=grow.id,
                zone_id=zone.id,
                captured_at=NOON,
                kind=ImageKind.REFERENCE,
                image_format=ImageFormat.PNG,
                width=16,
                height=16,
                size_bytes=len(image_bytes),
                path=relative,
            ),
        ]
    )
    await committed_session.commit()
    return {"grow_id": grow.id, "media": media, "relative": relative}


# ── Schreiben ─────────────────────────────────────────────────────────────────


async def test_every_table_is_in_the_backup(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """**Die Liste kommt aus `Base.metadata`, nicht aus einer Aufzählung** (ADR-0012).

    Eine handgeschriebene Liste hätte irgendwann eine Tabelle vergessen — und man merkt es
    beim Restore, also im schlechtesten Moment.
    """
    result = await dump(committed_session, tmp_path / "backup", media_root=filled["media"])

    names = {table.name for table in result.tables}
    assert names == {table.name for table in tables()}
    assert len(names) >= 19
    for table in tables():
        assert (tmp_path / "backup" / "data" / f"{table.name}.ndjson").exists()


async def test_the_manifest_names_the_schema_version(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """Der wichtigste Eintrag: die Daten passen nur zu einer Datenbank auf demselben
    Migrationsstand (ADR-0012)."""
    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])
    document = json.loads((tmp_path / "backup" / "manifest.json").read_text())

    assert document["schema_version"], "ohne Schema-Version ist der Restore ein Ratespiel"
    assert document["format_version"] == 1
    assert "alembic upgrade head" in document["restore"]
    assert "media" in document["media_note"]


async def test_the_media_files_come_along(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """**Ein Backup umfasst zwei Dinge** (ADR-0009). Wer nur die Datenbank sichert, stellt
    einen Grow mit lauter kaputten Bildern wieder her."""
    result = await dump(committed_session, tmp_path / "backup", media_root=filled["media"])

    assert result.images == 1
    assert (tmp_path / "backup" / "media" / filled["relative"]).exists()


# ── Prüfen ───────────────────────────────────────────────────────────────────


async def test_a_fresh_backup_passes_its_own_check(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])
    assert verify_files(tmp_path / "backup") == []


async def test_a_damaged_file_is_found(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """Die Prüfsumme ist der einzige Weg, ein beschädigtes Backup zu erkennen, **bevor**
    man es braucht."""
    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])
    path = tmp_path / "backup" / "data" / "grow_event.ndjson"
    path.write_text(path.read_text() + '{"kaputt": true}\n')

    problems = verify_files(tmp_path / "backup")
    assert any("Prüfsumme" in problem for problem in problems)


async def test_a_missing_file_is_found(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])
    (tmp_path / "backup" / "data" / "grow.ndjson").unlink()

    problems = verify_files(tmp_path / "backup")
    assert any("grow: Datei fehlt" in problem for problem in problems)


async def test_missing_images_are_found(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """Ein Backup mit fehlenden Bildern ergäbe beim Restore genau den Zustand, den
    `GET /images/orphans` in WP-028a benannt hat."""
    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])
    (tmp_path / "backup" / "media" / filled["relative"]).unlink()

    problems = verify_files(tmp_path / "backup")
    assert any("Bilder" in problem for problem in problems)


async def test_a_directory_without_a_manifest_is_not_a_backup(tmp_path: Path) -> None:
    assert verify_files(tmp_path) != []


# ── Rundlauf ──────────────────────────────────────────────────────────────────


async def test_the_round_trip_restores_everything(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """**Der Test, der etwas beweist.**

    Beim ersten Lauf sah der Dump perfekt aus, die Prüfsummen stimmten — und der Restore
    scheiterte an „invalid input for query argument: '2026-08-26T16:09:05+00:00' (expected
    a datetime)". Zeitstempel, Enums und `date` sind die drei Spaltenarten, an denen ein
    logisches Backup zerbricht; alle drei sind hier drin.
    """
    before = await row_counts(committed_session)
    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])

    restored_media = tmp_path / "restored-media"
    loaded = await restore(committed_session, tmp_path / "backup", media_root=restored_media)
    after = await row_counts(committed_session)

    assert after == before, "nach dem Rundlauf stehen genau dieselben Zeilen da"
    assert loaded["grow"] >= 1
    assert (restored_media / filled["relative"]).exists(), "die Bilddatei kommt mit"


async def test_values_survive_the_round_trip(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """Nicht nur die Zahl der Zeilen — auch die Werte.

    Ein Backup, das die richtige Menge falscher Daten lädt, wäre die schlimmere Form von
    kaputt: die Prüfung wäre grün.
    """
    from sqlalchemy import select

    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])
    await restore(committed_session, tmp_path / "backup", media_root=None)

    event = (
        await committed_session.scalars(
            select(GrowEvent).where(GrowEvent.grow_id == filled["grow_id"])
        )
    ).one()
    assert event.source is EventSource.MANUAL, "Enum zurückgewandelt"
    assert event.occurred_at == NOON, "Zeitstempel mit Zeitzone"
    assert event.payload["amount_ml"] == 2500, "JSONB unverändert"
    assert "Umlaut ä" in event.payload["note"]

    cost = (
        await committed_session.scalars(
            select(CostEntry).where(CostEntry.grow_id == filled["grow_id"])
        )
    ).one()
    assert cost.occurred_on == date(2026, 8, 2), "date, nicht datetime"
    assert cost.category is CostCategory.WATER
    assert cost.quantity == pytest.approx(81.2)

    image = (
        await committed_session.scalars(select(Image).where(Image.grow_id == filled["grow_id"]))
    ).one()
    assert image.kind is ImageKind.REFERENCE
    assert image.path == filled["relative"]


async def test_restore_replaces_instead_of_adding(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """Ein Restore, der anhängt, verdoppelt die Historie — und niemand merkt es sofort."""
    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])
    before = await row_counts(committed_session)

    await restore(committed_session, tmp_path / "backup", media_root=None)
    await restore(committed_session, tmp_path / "backup", media_root=None)

    assert await row_counts(committed_session) == before


async def test_a_row_added_after_the_backup_is_gone_after_the_restore(
    committed_session: AsyncSession, tmp_path: Path, filled: dict[str, Any]
) -> None:
    """**Ein Restore ist ein Rückschritt, kein Zusammenführen.**

    Das steht hier als Test, weil es die gefährlichste Erwartung ist: wer glaubt, ein
    Restore ergänze nur Fehlendes, verliert alles, was danach entstand.
    """
    from sqlalchemy import select

    await dump(committed_session, tmp_path / "backup", media_root=filled["media"])

    committed_session.add(
        GrowEvent(
            grow_id=filled["grow_id"],
            occurred_at=NOON,
            type="note",
            source=EventSource.MANUAL,
            title="nach dem Backup",
        )
    )
    await committed_session.commit()

    await restore(committed_session, tmp_path / "backup", media_root=None)
    titles = list((await committed_session.scalars(select(GrowEvent.title))).all())
    assert "nach dem Backup" not in titles


# ── Zeitplan und Aufbewahrung (WP-037b) ────────────────────────────────────────


def _scheduler(
    session_factory: Any,
    directory: Path,
    *,
    clock: Any,
    interval_h: float = 24.0,
    keep: int = 3,
    min_free_gb: float = 0.0,
    enabled: bool = True,
    media_root: Path | None = None,
) -> Any:
    from core.backup_scheduler import BackupScheduler

    return BackupScheduler(
        session_factory=session_factory,
        clock=clock,
        directory=directory,
        media_root=media_root,
        interval_h=interval_h,
        keep=keep,
        min_free_gb=min_free_gb,
        enabled=enabled,
    )


async def test_without_a_backup_one_is_due(settings: Any, tmp_path: Path, clock: Any) -> None:
    from core.database import Database

    database = Database(settings)
    try:
        scheduler = _scheduler(database.session_factory, tmp_path / "b", clock=clock)
        assert scheduler.due(clock.now()) is True
        assert scheduler.age(clock.now()) is None
    finally:
        await database.close()


async def test_the_state_comes_from_the_filesystem(
    settings: Any, tmp_path: Path, clock: Any, filled: dict[str, Any]
) -> None:
    """**Dieselbe Lehre wie beim Kamera-Zeitplan (WP-028b).**

    Ein Merker im Prozess stünde nach einem Neustart auf „nie" und würde sofort wieder
    sichern; ein verpasstes Backup wäre vergessen. Der Test baut darum einen **zweiten**
    Scheduler — das ist der Neustart.
    """
    from datetime import timedelta

    from core.database import Database

    directory = tmp_path / "backups"
    database = Database(settings)
    try:
        first = _scheduler(database.session_factory, directory, clock=clock, interval_h=6.0)
        result = await first.run_once()
        assert result.ok, result

        second = _scheduler(database.session_factory, directory, clock=clock, interval_h=6.0)
        assert second.due(clock.now()) is False, "ein Neustart sichert nicht sofort wieder"

        clock.advance(timedelta(hours=7).total_seconds())
        assert second.due(clock.now()) is True
    finally:
        await database.close()


async def test_old_backups_are_removed(
    settings: Any, tmp_path: Path, clock: Any, filled: dict[str, Any]
) -> None:
    """Ein Zeitplan ohne Aufräumen füllt die Platte leise."""
    from datetime import timedelta

    from core.backup import existing
    from core.database import Database

    directory = tmp_path / "backups"
    database = Database(settings)
    try:
        scheduler = _scheduler(database.session_factory, directory, clock=clock, keep=2)
        for _ in range(4):
            await scheduler.run_once(force=True)
            clock.advance(timedelta(seconds=1).total_seconds())
    finally:
        await database.close()

    assert len(existing(directory)) == 2


async def test_the_last_backup_is_never_removed(tmp_path: Path) -> None:
    """`keep = 0` wäre eine Konfiguration, die alle Backups löscht — schlimmer als eine
    volle Platte, denn die volle Platte merkt man."""
    from core.backup import prune

    directory = tmp_path / "backups"
    for name in ("20260101T000000Z", "20260102T000000Z"):
        path = directory / name
        path.mkdir(parents=True)
        (path / "manifest.json").write_text('{"created_at": "2026-01-01T00:00:00+00:00"}')

    prune(directory, keep=0)
    assert len(list(directory.iterdir())) == 1


async def test_a_directory_without_a_manifest_does_not_count(tmp_path: Path) -> None:
    """Ein halb kopierter Ordner ist kein Backup und darf beim Aufräumen nicht als eines
    zählen — sonst löscht er ein echtes."""
    from core.backup import existing

    directory = tmp_path / "backups"
    (directory / "20260101T000000Z").mkdir(parents=True)
    real = directory / "20260102T000000Z"
    real.mkdir()
    (real / "manifest.json").write_text('{"created_at": "2026-01-02T00:00:00+00:00"}')

    assert [path.name for path in existing(directory)] == ["20260102T000000Z"]


async def test_too_little_space_stops_the_backup(
    settings: Any, tmp_path: Path, clock: Any, filled: dict[str, Any]
) -> None:
    """**Der einzige Fall, in dem eine Schutzfunktion den Schaden anrichtet.**

    Ein Backup, das die Platte füllt, nimmt die Anlage mit. Lieber kein Backup und eine
    Meldung.
    """
    from core.database import Database

    database = Database(settings)
    try:
        scheduler = _scheduler(
            database.session_factory,
            tmp_path / "backups",
            clock=clock,
            min_free_gb=1_000_000.0,
        )
        result = await scheduler.run_once(force=True)
    finally:
        await database.close()

    assert not result.ok
    assert result.error is not None
    assert "Platte" in result.error
    assert "GB frei" in result.error


async def test_internal_backup_error_is_readable_without_exposing_database_details(
    settings: Any, tmp_path: Path, clock: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from core.database import Database

    async def broken_dump(*args: Any, **kwargs: Any) -> None:
        raise LookupError("'NIGHT_HUMIDITY' is not among the defined enum values")

    monkeypatch.setattr("core.backup_scheduler.dump", broken_dump)
    database = Database(settings)
    try:
        scheduler = _scheduler(database.session_factory, tmp_path / "backups", clock=clock)
        outcome = await scheduler.run_once(force=True)
    finally:
        await database.close()

    assert outcome.ok is False
    assert outcome.error is not None
    assert "Sicherung" in outcome.error
    assert "NIGHT_HUMIDITY" not in outcome.error


async def test_a_disabled_scheduler_does_nothing(settings: Any, tmp_path: Path, clock: Any) -> None:
    from core.database import Database

    database = Database(settings)
    try:
        scheduler = _scheduler(
            database.session_factory, tmp_path / "backups", clock=clock, enabled=False
        )
        await scheduler.start()
        assert scheduler.enabled is False
    finally:
        await database.close()


async def test_the_health_entry_reports_the_age(client: Any) -> None:
    """**Der wichtigste Eintrag in /health.**

    Ein Backup-Zeitplan, der still ausgefallen ist, sieht genau wie einer aus, der läuft.
    Ohne diese Zeile wäre §65 nur zur Hälfte erfüllt.
    """
    body = (await client.get("/api/v1/health")).json()
    backup = body["components"]["backup"]
    assert backup["status"] in {"ok", "degraded", "not_configured"}
    assert backup["detail"]
