"""Kamera-Scheduler (Spec §26, §49).

Prüft zyklisch, welche Kamera dran ist, und nimmt auf. Aufgebaut wie
`automation.scheduler.AutomationScheduler`, mit denselben drei Eigenschaften, auf die man
sich verlassen muss:

* **Ein Fehler beendet die Schleife nicht.** Eine Kamera mit ausgestecktem Kabel darf die
  anderen nicht mitnehmen — und schon gar nicht den Grow.
* **Eine Kamera blockiert die anderen nicht.** Jede wird für sich abgearbeitet.
* **Der Zustand kommt aus der Datenbank** (`media.capture`): wann zuletzt aufgenommen
  wurde, steht in der Bildtabelle. Ein Merker im Speicher wäre nach einem Neustart auf
  „nie" und würde sofort wieder aufnehmen.

Der Takt ist bewusst grob (eine Minute). Spec §26 nennt „every 10 minutes" als Beispiel;
eine Kamera mit Sekundentakt wäre eine Videoaufzeichnung und etwas anderes als das, was
hier gebaut wird. Eine Minute Ungenauigkeit auf zehn Minuten Intervall ist der Preis
dafür, dass die Schleife im Leerlauf fast nichts kostet.
"""

from __future__ import annotations

import asyncio
import contextlib
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.clock import Clock
from core.config import Settings
from core.logging import get_logger
from media.camera import CameraRegistry
from media.capture import CaptureResult, capture, due_kind, request_reference
from media.models import Camera
from media.storage import build_store

log = get_logger(__name__)

DEFAULT_INTERVAL_S = 60.0
UTC_ZONE = ZoneInfo("UTC")


class CameraScheduler:
    """Nimmt auf, wenn eine Kamera dran ist."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        registry: CameraRegistry,
        settings: Settings,
        interval_s: float = DEFAULT_INTERVAL_S,
        zone: ZoneInfo = UTC_ZONE,
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._registry = registry
        self._settings = settings
        self._interval_s = interval_s
        self._zone = zone
        self._task: asyncio.Task[None] | None = None

    def configure(self, settings: Settings) -> None:
        """Übernimmt geänderte Einstellungen im laufenden Betrieb (WP-515, wie
        `BackupScheduler.configure`) — vor allem `media_target`. Gilt ab dem nächsten Lauf,
        `Settings` ist `frozen=True` und wird darum ausgetauscht, nicht verändert."""
        self._settings = settings

    async def start(self) -> None:
        if self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="camera-scheduler")
        log.info("Kamera-Scheduler gestartet", extra={"interval_s": self._interval_s})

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
                log.exception("Kameralauf fehlgeschlagen", extra={"error": str(error)})

    async def run_once(self) -> list[CaptureResult]:
        """Ein Durchlauf über alle eingeschalteten Kameras.

        Gibt auch die übersprungenen zurück, mit Grund — dieselbe Haltung wie beim
        Ingest: was nicht passiert ist, ist ablesbar und nicht stillschweigend.
        """
        now = self._clock.now()
        results: list[CaptureResult] = []

        # Frisch aufgelöst statt einmal beim Start gebaut (WP-515): das Ziel kann sich über
        # die Oberfläche ändern, oder der geteilte USB-Stick kann gerade fehlen. Dann wird
        # der ganze Lauf übersprungen, nicht heimlich intern abgelegt — Kameras haben keinen
        # eigenen Fehlerzustand für „falsches Ziel", nur für „Aufnahme gescheitert".
        store, problem = build_store(self._settings, now)
        if store is None:
            log.info(
                "Kameralauf übersprungen: Bildablage nicht erreichbar", extra={"grund": problem}
            )
            return results

        async with self._sessions() as session:
            cameras = list(
                (await session.scalars(select(Camera).where(Camera.enabled.is_(True)))).all()
            )

            for camera in cameras:
                # **Eine entfernte Kamera löst der Hub nie aus** (WP-218/233, WP-547): seit
                # der Takt auch für einen Camera Edge Node in `interval_minutes` stehen
                # darf, wäre die Kamera sonst hier wie eine lokale "fällig" — der Treiber
                # (`drivers/camera_edge.py::EdgeCamera.capture`) kann aber gar nicht
                # auslösen und würfe bei jedem Durchlauf einen Fehler. Der Node holt die
                # Einstellung selbst ab (ADR-0029); der Hub braucht sie nur, damit
                # `GET /api/v1/ingest/cameras/{id}/config` sie weitergeben kann.
                if self._registry.require(camera.driver_type).remote:
                    # Nur das Referenzbild lässt sich von hier aus anstossen: als
                    # Anforderung, die der Node beim nächsten Abruf abholt.
                    reason = await request_reference(session, camera, now, self._zone)
                    if reason is not None:
                        log.info("Aufnahme angefordert", extra={"kamera": camera.id, "grund": reason})
                    continue
                decision = await due_kind(session, camera, now, self._zone)
                if decision is None:
                    continue
                kind, reason = decision
                try:
                    result = await capture(
                        session,
                        camera=camera,
                        registry=self._registry,
                        store=store,
                        clock=self._clock,
                        kind=kind,
                        zone=self._zone,
                    )
                except Exception as error:
                    # `capture` fängt Treiberfehler selbst; hierher kommt nur, was
                    # daneben schiefgeht (etwa ein Schreibfehler im Volume). Auch das
                    # darf die übrigen Kameras nicht mitnehmen.
                    log.exception(
                        "Aufnahme abgebrochen", extra={"kamera": camera.id, "error": str(error)}
                    )
                    await session.rollback()
                    continue
                if result.ok:
                    log.info("Aufnahme", extra={"kamera": camera.id, "grund": reason})
                results.append(result)

            await session.commit()

        return results
