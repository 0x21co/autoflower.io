"""Der Zeitplan wertet nur seine eigenen Backups (Zeitstempel-Namen), nicht `migration-…`.

Der Anlass: `existing()` sortiert nach dem Namen, `migration-…` steht dabei hinter jeder Ziffer, und
der Zeitplan hielt das Oktober-Backup für das neueste — und sicherte alle fünf Minuten.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from core.backup import created_at_of, existing, newest, prune, scheduled

JETZT = datetime(2026, 11, 3, 21, 40, tzinfo=UTC)


def _backup(root: Path, name: str, created: datetime) -> Path:
    path = root / name
    path.mkdir()
    (path / "manifest.json").write_text(json.dumps({"created_at": created.isoformat()}))
    return path


def test_ein_migrations_backup_ist_nie_das_neueste(tmp_path: Path) -> None:
    _backup(tmp_path, "migration-20261010T064828Z", JETZT - timedelta(days=24))
    neu = _backup(tmp_path, "20261103T214010Z", JETZT)
    _backup(tmp_path, "20261103T213428Z", JETZT - timedelta(minutes=6))

    assert newest(tmp_path) == neu
    created = created_at_of(neu)
    assert created is not None and created == JETZT
    # Zur Wiederherstellung bleibt es sichtbar.
    assert "migration-20261010T064828Z" in [p.name for p in existing(tmp_path)]
    assert "migration-20261010T064828Z" not in [p.name for p in scheduled(tmp_path)]


def test_ohne_zeitplan_backup_ist_keines_vorhanden(tmp_path: Path) -> None:
    _backup(tmp_path, "migration-20261010T064828Z", JETZT)
    assert newest(tmp_path) is None


def test_aufraeumen_loescht_nur_zeitplan_backups_und_nie_das_migrations_backup(
    tmp_path: Path,
) -> None:
    migration = _backup(tmp_path, "migration-20261010T064828Z", JETZT - timedelta(days=24))
    for stunde in range(7):
        _backup(tmp_path, f"20261103T{stunde:02d}0000Z", JETZT - timedelta(hours=7 - stunde))

    entfernt = prune(tmp_path, keep=5)

    assert entfernt == ["20261103T000000Z", "20261103T010000Z"]
    assert migration.exists()
    assert len(scheduled(tmp_path)) == 5


def test_verschluesselte_backups_zaehlen_als_zeitplan_backups(tmp_path: Path) -> None:
    from core.backup import ENCRYPTED_SUFFIX

    archiv = tmp_path / f"20261103T214010Z{ENCRYPTED_SUFFIX}"
    archiv.write_bytes(b"x")
    (tmp_path / "20261103T214010Z.manifest.json").write_text(
        json.dumps({"created_at": JETZT.isoformat()})
    )
    assert newest(tmp_path) == archiv
