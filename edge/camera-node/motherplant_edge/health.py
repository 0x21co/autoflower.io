"""Der Zustand des Edge Node (CAMERA_EDGE_NODE.md §22).

Ein Heartbeat ist fuer den reinen Bildtransport nicht zwingend, aber er beantwortet die
Frage, die sonst niemand beantworten kann: **eine Kamera, die seit drei Tagen nichts
liefert, ist ohne ihn nicht von einer zu unterscheiden, die nichts liefern soll.**

Die Cloud kann daraus anzeigen:

    Online
    Letztes Bild vor 43 Minuten
    3 Uploads warten
    Kamera nicht gefunden

**Der Token steht nie im Zustand** (§23). Was hier hineingeht, landet im Log, im
Journal und in der Datenbank der Cloud.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class Zustand:
    """Was der Dienst ueber sich weiss.

    Ein veraenderliches Objekt und kein Ereignisstrom: gefragt ist immer nur der
    **jetzige** Zustand, und der passt in eine Handvoll Felder.
    """

    node_id: str
    runtime_version: str
    gestartet: datetime
    last_capture_at: datetime | None = None
    last_upload_at: datetime | None = None
    last_error: str | None = None
    camera_connected: bool = False
    queued_images: int = 0
    spool_bytes: int = 0
    verworfen: int = 0
    """Aufnahmen, die eine Grenze aus §11.3 verworfen hat — **seit dem Start gezaehlt**.

    Eine Zahl, die nicht auf 0 zurueckgeht, solange der Dienst laeuft: ein Verlust ist
    kein Zustand, der sich von selbst behebt, und er soll auch nach dem naechsten
    erfolgreichen Upload noch sichtbar sein.
    """

    extra: dict[str, Any] = field(default_factory=dict)

    def payload(self, *, jetzt: datetime) -> dict[str, Any]:
        """Die Meldung an die Cloud (§22)."""
        return {
            "node_id": self.node_id,
            "runtime_version": self.runtime_version,
            "uptime_seconds": int((jetzt - self.gestartet).total_seconds()),
            "last_capture_at": _iso(self.last_capture_at),
            "last_upload_at": _iso(self.last_upload_at),
            "queued_images": self.queued_images,
            "spool_bytes": self.spool_bytes,
            "camera_connected": self.camera_connected,
            "dropped_images": self.verworfen,
            "last_error": self.last_error,
            **self.extra,
        }


def _iso(moment: datetime | None) -> str | None:
    return moment.isoformat() if moment is not None else None
