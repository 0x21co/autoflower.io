"""Ereignisse des Backup-Zeitplans (WP-465).

Der Zeitplan (`core/backup_scheduler.py`) meldet, wenn ein Lauf scheitert oder nach einem
Fehler wieder gelingt. Der Alarm-Dienst (`alerts/engine.py`) macht daraus einen Alert und
stellt ihn über **dieselben Kanäle** zu wie jede andere Anlagenmeldung (Mehr →
Benachrichtigungen) — der Zeitplan kennt keinen Kanal und muss keinen kennen.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from core.events import Event


@dataclass(frozen=True, kw_only=True)
class BackupFailed(Event):
    """Ein Backup-Lauf ist gescheitert (Ziel fehlt, Platte voll, Verschlüsselung, Prüfsumme)."""

    name: ClassVar[str] = "backup.failed"

    detail: str


@dataclass(frozen=True, kw_only=True)
class BackupRecovered(Event):
    """Ein Backup ist gelungen (oder die Meldungen wurden abgeschaltet) — ein offener
    Alarm dazu wird aufgelöst."""

    name: ClassVar[str] = "backup.recovered"
