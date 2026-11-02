"""Holt `canopy_cover`/`growth_rate` für neu angekommene Bilder nach (WP-237/246).

**Warum ein eigener periodischer Lauf und keine Anbindung an den Ingest.** Die
Berechnung ist CPU-Arbeit (ein Python-Durchlauf über die Pixel), keine
Datenbankabfrage — sie gehört nicht ungefragt in den Antwortpfad eines HTTP-Requests
(CLAUDE.md §4). Und sie muss **beide** RGB-Quellenwege abdecken (WP-246): die
Intervallaufnahme direkt am Hub (`media.scheduler.CameraScheduler`) und die Aufnahme
eines Edge Node über `POST /ingest/cameras/{id}/images` — beide legen am Ende dieselbe
`Image`-Zeile an, und genau dort setzt dieser Scheduler an, statt zwei Anbindungen an
zwei Quellen zu bauen.

Aufgebaut wie `media.scheduler.CameraScheduler`, mit denselben Grundsätzen: ein Fehler
an einem Bild beendet den Lauf nicht, der Zustand steht in der Datenbank
(`Image.canopy_evaluated_at`), kein Merker im Prozessspeicher.
"""

from __future__ import annotations

import asyncio
import contextlib

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.clock import Clock
from core.config import Settings
from core.logging import get_logger
from media.canopy import store as canopy_store
from media.models import Image
from media.storage import build_store

log = get_logger(__name__)

DEFAULT_INTERVAL_S = 60.0
BATCH_SIZE = 20
"""Bilder je Lauf. Begrenzt, damit ein grosser Rückstand (z. B. nach dem Zuschalten
dieses Schedulers auf eine bestehende Anlage) die Schleife nicht über Minuten blockiert
— der nächste Lauf holt den Rest."""


class CanopyScheduler:
    """Wertet Bilder ohne `canopy_evaluated_at` aus, in kleinen Stapeln."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        settings: Settings,
        interval_s: float = DEFAULT_INTERVAL_S,
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._settings = settings
        self._interval_s = interval_s
        self._task: asyncio.Task[None] | None = None

    def configure(self, settings: Settings) -> None:
        """Wie `CameraScheduler.configure` (WP-515): das Speicherziel gilt ab dem
        nächsten Lauf."""
        self._settings = settings

    async def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="canopy-scheduler")
        log.info("Canopy-Scheduler gestartet", extra={"interval_s": self._interval_s})

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval_s)
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.exception("Canopy-Lauf fehlgeschlagen", extra={"error": str(error)})

    async def run_once(self) -> int:
        """Ein Durchlauf über ausstehende Bilder. Gibt die Anzahl versuchter zurück."""
        now = self._clock.now()
        # WP-515: frisch aufgelöst, nicht einmal beim Start gebaut — siehe CameraScheduler.
        store, problem = build_store(self._settings, now)
        if store is None:
            log.info(
                "Canopy-Lauf übersprungen: Bildablage nicht erreichbar", extra={"grund": problem}
            )
            return 0
        async with self._sessions() as session:
            bilder = list(
                (
                    await session.scalars(
                        select(Image)
                        .where(Image.canopy_evaluated_at.is_(None))
                        .order_by(Image.captured_at)
                        .limit(BATCH_SIZE)
                    )
                ).all()
            )

            for bild in bilder:
                try:
                    ergebnis = await canopy_store(session, self._clock, bild, store)
                    if ergebnis.reason is not None:
                        log.info(
                            "canopy_cover übersprungen",
                            extra={"bild": bild.id, "grund": ergebnis.reason},
                        )
                except Exception as error:
                    # **Ein Fehler an einem Bild darf die übrigen nicht mitnehmen** —
                    # dieselbe Haltung wie bei CameraScheduler. Trotzdem als „versucht"
                    # markiert: ein dauerhaft kaputtes Bild soll nicht jede Minute
                    # erneut Rechenzeit kosten (kein automatischer Retry, dieselbe
                    # Zurückhaltung wie bei der KI-Bildauswertung, media/vision.py).
                    log.exception(
                        "canopy_cover fehlgeschlagen",
                        extra={"bild": bild.id, "error": str(error)},
                    )
                bild.canopy_evaluated_at = self._clock.now()

            await session.commit()
        return len(bilder)
