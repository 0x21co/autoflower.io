"""Backup-Plan, verschlüsselte Generationen, USB-Ziel und Restore-Auswahl (WP-463)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from core import backup_restore, usb_storage
from core.backup import created_at_of, existing, newest, prune
from core.cron import parse


def _encrypted(directory: Path, stamp: str, created: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    archive = directory / f"{stamp}.tar.gpg"
    archive.write_bytes(b"x" * 10)
    (directory / f"{stamp}.manifest.json").write_text(json.dumps({"created_at": created}))
    return archive


def test_encrypted_backups_count_as_generations(tmp_path: Path) -> None:
    """Bis WP-463a kannte `existing()` nur Verzeichnisse: mit Verschlüsselung gab es nie ein
    „neuestes Backup", und `prune()` löschte nie etwas."""
    for day in (1, 2, 3, 4):
        _encrypted(tmp_path, f"2026010{day}T030000Z", f"2026-01-0{day}T03:00:00+00:00")
    assert [path.name for path in existing(tmp_path)][-1] == "20260104T030000Z.tar.gpg"
    assert created_at_of(newest(tmp_path)) == datetime(2026, 1, 4, 3, tzinfo=UTC)  # type: ignore[arg-type]

    removed = prune(tmp_path, keep=2)
    assert removed == ["20260101T030000Z.tar.gpg", "20260102T030000Z.tar.gpg"]
    assert not (tmp_path / "20260101T030000Z.manifest.json").exists(), "Manifest wird mitgelöscht"
    assert len(existing(tmp_path)) == 2


def test_an_archive_without_manifest_is_not_a_backup(tmp_path: Path) -> None:
    (tmp_path / "20260101T030000Z.tar.gpg").write_bytes(b"x")
    assert existing(tmp_path) == []


def _state(agent: Path, *, mounted: bool, age: timedelta = timedelta(0), now: datetime) -> None:
    agent.mkdir(parents=True, exist_ok=True)
    (agent / "state.json").write_text(
        json.dumps(
            {
                "updated_at": (now - age).isoformat(),
                "folder": "motherplant-backups",
                "devices": [
                    {"path": "/dev/sdb", "prepared": True, "mounted": mounted, "size_bytes": 8}
                ],
            }
        )
    )


def test_usb_target_needs_agent_stick_and_folder(tmp_path: Path) -> None:
    now = datetime(2026, 9, 20, 12, tzinfo=UTC)
    agent, mount = tmp_path / "agent", tmp_path / "usb"

    folder, why = usb_storage.target_directory(agent, mount, now)
    assert folder is None and "nicht eingerichtet" in why  # kein Dienst -> keine USB-Verwaltung

    _state(agent, mounted=False, now=now)
    folder, why = usb_storage.target_directory(agent, mount, now)
    assert folder is None and "Kein eingerichteter USB-Stick" in why

    _state(agent, mounted=True, now=now)
    folder, why = usb_storage.target_directory(agent, mount, now)
    assert folder is None and "fehlt" in why  # Ordner fehlt noch

    (mount / "motherplant-backups").mkdir(parents=True)
    folder, _ = usb_storage.target_directory(agent, mount, now)
    assert folder == mount / "motherplant-backups"


def test_a_stale_agent_state_means_no_usb(tmp_path: Path) -> None:
    now = datetime(2026, 9, 20, 12, tzinfo=UTC)
    _state(tmp_path, mounted=True, age=timedelta(minutes=5), now=now)
    state = usb_storage.status(tmp_path, now)
    assert state.available is False and "antwortet nicht" in (state.reason or "")


def test_usb_requests_are_files_the_agent_can_read(tmp_path: Path) -> None:
    request_id = usb_storage.request(tmp_path, "format", "/dev/sdb")
    document = json.loads((tmp_path / "requests" / f"{request_id}.json").read_text())
    assert document["action"] == "format" and document["device"] == "/dev/sdb"
    assert usb_storage.result(tmp_path, request_id) is None
    assert usb_storage.result(tmp_path, "../../etc/passwd") is None


def test_restore_only_finds_backups_in_known_folders(tmp_path: Path) -> None:
    internal = tmp_path / "internal"
    _encrypted(internal, "20260101T030000Z", "2026-01-01T03:00:00+00:00")
    sources: dict[str, Path] = {"internal": internal}
    found = backup_restore.find(sources, "internal/20260101T030000Z.tar.gpg")
    assert found is not None and found.encrypted
    assert backup_restore.find(sources, "internal/../../etc/passwd") is None
    assert backup_restore.find(sources, "usb/20260101T030000Z.tar.gpg") is None


async def test_cron_schedule_is_due_when_the_newest_backup_predates_the_last_slot(
    tmp_path: Path, clock: Any
) -> None:
    from zoneinfo import ZoneInfo

    from core.backup_scheduler import BackupScheduler

    scheduler = BackupScheduler(
        session_factory=None,  # type: ignore[arg-type]
        clock=clock,
        directory=tmp_path,
        media_root=None,
        interval_h=24.0,
        keep=3,
        min_free_gb=0.0,
        cron=parse("0 3 * * *"),
        zone=ZoneInfo("UTC"),
    )
    now = datetime(2026, 9, 20, 12, tzinfo=UTC)
    assert scheduler.due(now) is True  # noch kein Backup
    _encrypted(tmp_path, "20260920T030500Z", "2026-09-20T03:05:00+00:00")
    assert scheduler.due(now) is False  # nach dem letzten Termin (03:00) gesichert
    assert scheduler.due(now + timedelta(hours=16)) is True  # nächster Termin 03:00 verstrichen
    assert scheduler.interval == timedelta(hours=24)
