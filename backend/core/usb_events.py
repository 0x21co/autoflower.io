"""Ereignisse des geteilten USB-Stick-Speicherstands (WP-515).

Ein periodischer Check (`api/main.py::_alert_loop`) meldet, wenn der Stick, den Backup
und Kamerabilder gemeinsam benutzen, wenig Platz hat. Der Alarm-Dienst
(`alerts/engine.py`) macht daraus einen Alert und stellt ihn über **dieselben Kanäle**
zu wie jede andere Anlagenmeldung (Mehr → Benachrichtigungen) — genau wie bei
`core/backup_events.py`, dessen Muster dieses Modul übernimmt.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from core.events import Event


@dataclass(frozen=True, kw_only=True)
class UsbStorageLow(Event):
    """Der eingehängte USB-Stick hat wenig freien Platz."""

    name: ClassVar[str] = "usb_storage.low"

    detail: str


@dataclass(frozen=True, kw_only=True)
class UsbStorageRecovered(Event):
    """Wieder genug Platz frei (oder kein Stick mehr betroffen) — ein offener Alarm dazu
    wird aufgelöst."""

    name: ClassVar[str] = "usb_storage.recovered"
