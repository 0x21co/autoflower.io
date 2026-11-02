"""Ein Backup über die Oberfläche einspielen (WP-463c).

**Der Fall, für den es das gibt:** die Anlage ist ausgefallen, eine neue steht (lokal oder
Cloud), und *alles* soll wieder da sein — Geräte, Regeln, Grows, Messwerte, Benutzer,
Einstellungen. Ein Backup enthält jede Tabelle ausser den Sitzungen (`core/backup.py`), also
auch `app_setting` (Zeitplan, Ziel, Aufbewahrung) und `app_user`; nach dem Einspielen muss
sich jeder neu anmelden, und nur die **Nodes** brauchen gegebenenfalls eine neue
Zieladresse (`docs/BETRIEB.md` 10.3).

Was hier steht, ist die Orchestrierung um `core.backup.restore()` herum: Backups finden,
verschlüsselte entschlüsseln, Prüfsummen prüfen, einspielen, aufräumen — als Hintergrundlauf
mit abfragbarem Stand, denn ein Restore dauert länger als eine HTTP-Anfrage erträgt.

**Ein Restore ersetzt, er führt nicht zusammen** (wie `backup_cli.py restore`). Die
Oberfläche verlangt deshalb eine getippte Bestätigung und nennt vorher die Zeilenzahl, die
verloren geht.
"""

from __future__ import annotations

import asyncio
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.backup import (
    ENCRYPTED_SUFFIX,
    created_at_of,
    existing,
    restore,
    size_of,
    verify_files,
)
from core.encryption import EncryptionError, Recipe, decrypt
from core.logging import get_logger

log = get_logger(__name__)

UPLOAD_DIR = "upload"
"""Unterordner des internen Backup-Ordners für hochgeladene Backups."""

CONFIRMATION = "WIEDERHERSTELLEN"
"""Was der Betreiber eintippen muss. Ein Häkchen klickt man weg, ein Wort tippt man nur,
wenn man es meint."""


@dataclass(frozen=True, slots=True)
class Candidate:
    source: str
    """`internal`, `usb` oder `upload`."""
    name: str
    created_at: datetime | None
    encrypted: bool
    size_bytes: int
    path: Path

    def key(self) -> str:
        return f"{self.source}/{self.name}"


def candidates(sources: dict[str, Path]) -> list[Candidate]:
    """Alle einspielbaren Backups aus den gegebenen Ordnern, neueste zuerst."""
    found: list[Candidate] = []
    for source, directory in sources.items():
        for path in existing(directory):
            found.append(
                Candidate(
                    source=source,
                    name=path.name,
                    created_at=created_at_of(path),
                    encrypted=path.is_file(),
                    size_bytes=size_of(path),
                    path=path,
                )
            )
    found.sort(key=lambda item: item.created_at or datetime.min.replace(tzinfo=UTC), reverse=True)
    return found


def find(sources: dict[str, Path], key: str) -> Candidate | None:
    """Sucht ein Backup nach `quelle/name` — nur unter den bekannten Ordnern, nie über einen
    frei gewählten Pfad (`..` und absolute Pfade finden schlicht nichts)."""
    return next((item for item in candidates(sources) if item.key() == key), None)


@dataclass(slots=True)
class RestoreJob:
    """Stand des (einen) laufenden oder zuletzt beendeten Restores."""

    id: str = ""
    state: str = "idle"
    """`idle`, `running`, `done`, `failed`."""
    step: str = ""
    message: str = ""
    started_at: datetime | None = None
    finished_at: datetime | None = None
    rows: int = 0
    tables: int = 0
    backup: str = ""
    task: asyncio.Task[None] | None = field(default=None, repr=False)

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "state": self.state,
            "step": self.step,
            "message": self.message,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "rows": self.rows,
            "tables": self.tables,
            "backup": self.backup,
        }


JOB = RestoreJob()


class RestoreBusyError(RuntimeError):
    pass


def start(
    candidate: Candidate,
    *,
    recipe: Recipe,
    sessions: async_sessionmaker[AsyncSession],
    media_root: Path,
    scratch: Path,
    after: Any,
) -> RestoreJob:
    """Startet den Restore im Hintergrund. `after()` läuft nach Erfolg (Einstellungen neu
    laden). Wirft `RestoreBusyError`, wenn schon einer läuft."""
    if JOB.state == "running":
        raise RestoreBusyError("Es läuft bereits eine Wiederherstellung.")
    JOB.id = uuid.uuid4().hex
    JOB.state = "running"
    JOB.step = "Vorbereiten"
    JOB.message = ""
    JOB.started_at = datetime.now(UTC)
    JOB.finished_at = None
    JOB.rows = 0
    JOB.tables = 0
    JOB.backup = candidate.key()
    JOB.task = asyncio.create_task(
        _run(candidate, recipe, sessions, media_root, scratch, after), name="backup-restore"
    )
    return JOB


async def _run(
    candidate: Candidate,
    recipe: Recipe,
    sessions: async_sessionmaker[AsyncSession],
    media_root: Path,
    scratch: Path,
    after: Any,
) -> None:
    work = scratch / f".restore-{JOB.id}"
    try:
        source = candidate.path
        if candidate.encrypted:
            JOB.step = "Entschlüsseln"
            try:
                source = await decrypt(candidate.path, work, recipe)
            except EncryptionError as error:
                raise RuntimeError(
                    f"Entschlüsseln fehlgeschlagen — Passphrase falsch oder "
                    f"Schlüssel fehlt: {error}"
                ) from error
        JOB.step = "Prüfsummen prüfen"
        problems = await asyncio.to_thread(verify_files, source)
        if problems:
            raise RuntimeError("Das Backup ist fehlerhaft: " + "; ".join(problems[:3]))
        JOB.step = "Daten einspielen"
        with_media = (source / "media").is_dir()
        async with sessions() as session:
            loaded = await restore(session, source, media_root=media_root if with_media else None)
        JOB.rows = sum(loaded.values())
        JOB.tables = len(loaded)
        JOB.step = "Einstellungen übernehmen"
        await after()
        JOB.state = "done"
        JOB.step = "Fertig"
        JOB.message = (
            f"{JOB.rows} Zeilen in {JOB.tables} Tabellen eingespielt"
            + ("" if with_media else " (ohne Bilddateien — das Backup enthält keine)")
            + ". Bitte neu anmelden."
        )
    except asyncio.CancelledError:
        JOB.state = "failed"
        JOB.message = "Abgebrochen."
        raise
    except Exception as error:
        log.exception("Wiederherstellung fehlgeschlagen", extra={"backup": candidate.key()})
        JOB.state = "failed"
        JOB.message = str(error)
    finally:
        JOB.finished_at = datetime.now(UTC)
        shutil.rmtree(work, ignore_errors=True)


def is_encrypted_upload(name: str) -> bool:
    return name.endswith(ENCRYPTED_SUFFIX)
