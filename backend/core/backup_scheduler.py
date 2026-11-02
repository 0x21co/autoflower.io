"""Backup-Zeitplan (Spec §65, §1, WP-037b).

**Ein Backup, das jemand von Hand starten muss, ist auf einem Gerät ohne Betreuung kein
Backup.** Local First (§1) heisst, dass niemand ein zweites System pflegt — also sichert die
Anlage sich selbst, zyklisch.

Aufgebaut wie `media/scheduler.py`, mit denselben drei Eigenschaften:

* **Ein Fehler beendet die Schleife nicht.** Ein fehlgeschlagenes Backup ist schlimm; eine
  Schleife, die danach nie wieder läuft, ist schlimmer.
* **Der Zustand kommt aus dem Dateisystem**, nicht aus dem Speicher: „wann war das letzte
  Backup" steht im Manifest des neuesten Ordners. Ein Merker im Prozess stünde nach einem
  Neustart auf „nie" und würde sofort wieder sichern — und ein verpasstes Backup wäre
  vergessen.
* **Platz wird vorher geprüft.** Ein Backup, das die Platte füllt, nimmt die Anlage mit;
  das wäre der einzige Fall, in dem eine Schutzfunktion den Schaden anrichtet.

Was der Zeitplan **nicht** tut: prüfen, ob das Backup zurückspielbar ist. Das ist teuer
(eine Wegwerf-Datenbank, Migration, Laden) und gehört in `scripts/backup.sh`, wo jemand
zusieht. Der Scheduler prüft die Prüfsummen — den billigen Teil, der kaputte Dateien
findet.
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core import usb_storage
from core.backup import created_at_of, dump, free_gb, newest, prune, stamp, verify_files
from core.backup_events import BackupFailed, BackupRecovered
from core.backup_remote import S3Target, upload_if_configured
from core.clock import Clock
from core.cron import Cron, next_slot, previous_slot
from core.encryption import EncryptionError, Recipe, encrypt
from core.events import EventBus
from core.logging import get_logger

log = get_logger(__name__)

CHECK_INTERVAL_S = 300.0
"""Wie oft nachgesehen wird, ob ein Backup fällig ist.

Fünf Minuten: der Abstand zwischen zwei Backups ist in Stunden gemessen, und eine
genauere Uhr braucht niemand. Häufiger nachsehen kostet nichts und bringt nichts.
"""


@dataclass(frozen=True, slots=True)
class BackupOutcome:
    """Was ein Lauf ergeben hat — auch wenn er nichts ergeben hat."""

    created: str | None
    skipped: str | None = None
    error: str | None = None
    removed: list[str] | None = None
    encryption: str = "unverschlüsselt"
    """Wie das Backup geschützt ist — **in jedem Ergebnis, nicht nur bei Bedarf**.

    „Backup geschrieben" ohne diese Angabe lässt offen, ob dort Klartext liegt. Bei einem
    Backup, das seit WP-031a Passwort-Hashes enthält, ist das keine Nebensache.
    """

    offsite: str | None = None
    """Was mit dem entfernten Ziel passiert ist (WP-037c2) — `None`, wenn keins
    konfiguriert ist, sonst immer ein Satz, auch wenn nichts hochgeladen wurde."""

    @property
    def ok(self) -> bool:
        return self.created is not None


class BackupScheduler:
    """Sichert zyklisch."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        clock: Clock,
        *,
        directory: Path,
        media_root: Path | None,
        interval_h: float,
        keep: int,
        min_free_gb: float,
        enabled: bool = True,
        encryption: Recipe | None = None,
        remote_target: S3Target | None = None,
        cron: Cron | None = None,
        zone: tzinfo | None = None,
        target: str = "internal",
        usb_mount_dir: Path | None = None,
        usb_agent_dir: Path | None = None,
        events: EventBus | None = None,
        notify: bool = True,
    ) -> None:
        self._sessions = session_factory
        self._clock = clock
        self._directory = directory
        self._media_root = media_root
        self._interval = timedelta(hours=interval_h)
        self._keep = keep
        self._min_free_gb = min_free_gb
        self._enabled = enabled
        # `Recipe()` ohne Angaben heisst „unverschlüsselt" — die Vorgabe, damit ein frischer
        # Aufbau ein Backup bekommt, bevor jemand einen Schlüssel eingerichtet hat.
        self._encryption = encryption or Recipe()
        self._remote_target = remote_target
        # Zeitplan im Cron-Format und Ziel (WP-463a/b). Ohne Cron gilt das Intervall.
        self._events = events
        self._notify = notify
        self._cron = cron
        self._zone = zone
        self._target = target
        self._usb_mount_dir = usb_mount_dir
        self._usb_agent_dir = usb_agent_dir
        self._task: asyncio.Task[None] | None = None
        self.last_outcome: BackupOutcome | None = None

    def configure(
        self,
        *,
        enabled: bool,
        interval_h: float,
        keep: int,
        cron: Cron | None,
        target: str,
        media_root: Path | None,
        notify: bool = True,
    ) -> None:
        """Übernimmt geänderte Einstellungen im laufenden Betrieb (WP-463a).

        Der Zeitplan liest seine Werte bei jedem Durchlauf neu aus diesen Feldern — eine
        Änderung in der Oberfläche gilt also ab dem nächsten Nachsehen, ohne Neustart.
        Eine Schleife, die beim Start abgeschaltet war, wird hier bei Bedarf nachgestartet.
        """
        self._enabled = enabled
        self._interval = timedelta(hours=interval_h)
        self._keep = keep
        self._cron = cron
        self._target = target
        self._media_root = media_root
        self._notify = notify

    def resolve_directory(self) -> tuple[Path | None, str]:
        """Wohin gerade gesichert wird — `(Ordner, "")` oder `(None, Grund)`."""
        if self._target == "usb":
            if self._usb_mount_dir is None or self._usb_agent_dir is None:
                return None, "USB-Ziel gewählt, aber der USB-Dienst ist nicht konfiguriert."
            return usb_storage.target_directory(
                self._usb_agent_dir, self._usb_mount_dir, self._clock.now()
            )
        return self._directory, ""

    async def ensure_running(self) -> None:
        """Startet die Schleife, falls sie beim Hochfahren abgeschaltet war und jetzt
        eingeschaltet wurde."""
        if self._enabled and self._task is None:
            self._task = asyncio.create_task(self._loop(), name="backup-scheduler")

    async def start(self) -> None:
        if self._task is not None or not self._enabled:
            if not self._enabled:
                log.info("Backup-Zeitplan ist abgeschaltet (MOTHERPLANT_BACKUP_ENABLED)")
            return
        self._task = asyncio.create_task(self._loop(), name="backup-scheduler")
        log.info(
            "Backup-Zeitplan gestartet",
            extra={"ziel": str(self._directory), "stunden": self._interval.total_seconds() / 3600},
        )

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(CHECK_INTERVAL_S)
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.exception("Backup-Lauf fehlgeschlagen", extra={"error": str(error)})

    def due(self, now: datetime, directory: Path | None = None) -> bool:
        """Ob ein Backup fällig ist.

        Gelesen wird der Zeitpunkt des neuesten Backups aus seinem Manifest. Fehlt jedes
        Backup, ist eines fällig — auch das ist ein Zustand, den ein Merker im Speicher
        nicht kennen würde.

        **Mit Cron-Zeitplan** ist ein Backup fällig, wenn das neueste **älter als der letzte
        Termin** ist. Ein Termin, der verpasst wurde (Anlage war aus), wird so nachgeholt,
        sobald sie wieder läuft — genau einmal, nicht für jeden verpassten Termin.
        """
        latest = newest(directory or self._directory)
        if latest is None:
            return True
        created = created_at_of(latest)
        if created is None:
            # Ein Ordner mit unlesbarem Manifest zählt nicht als Backup.
            return True
        if self._cron is not None and self._zone is not None:
            slot = previous_slot(self._cron, now, self._zone)
            return slot is not None and created < slot
        return now - created >= self._interval

    async def run_once(self, *, force: bool = False) -> BackupOutcome:
        """Ein Durchlauf — und die Meldung darüber (WP-465)."""
        outcome = await self._run_once(force=force)
        await self._report(outcome)
        return outcome

    async def report_disabled(self) -> None:
        """Die Meldungen wurden abgeschaltet: einen offenen Alarm auflösen."""
        if self._events is not None:
            await self._events.publish(BackupRecovered(occurred_at=self._clock.now()))

    async def _report(self, outcome: BackupOutcome) -> None:
        """Fehler → Alarm, Erfolg → Alarm auflösen. „Nicht fällig" sagt nichts."""
        if self._events is None:
            return
        if outcome.error:
            if self._notify:
                await self._events.publish(
                    BackupFailed(occurred_at=self._clock.now(), detail=outcome.error)
                )
        elif outcome.ok:
            await self._events.publish(BackupRecovered(occurred_at=self._clock.now()))

    async def _run_once(self, *, force: bool = False) -> BackupOutcome:
        """Ein Durchlauf: fällig? Platz? sichern, prüfen, aufräumen."""
        now = self._clock.now()
        directory, unavailable = self.resolve_directory()
        if directory is None:
            # **Kein stilles Ausweichen** auf die interne Platte (siehe `usb_storage`): der
            # Mangel steht als Fehler in `GET /health`, bis der Stick wieder steckt.
            if self.last_outcome is None or self.last_outcome.error != unavailable:
                log.warning("Backup nicht möglich: Ziel fehlt", extra={"grund": unavailable})
            return self._remember(BackupOutcome(created=None, error=unavailable))
        if not force and not self.due(now, directory):
            return self._remember(BackupOutcome(created=None, skipped="noch nicht fällig"))

        free = free_gb(directory)
        if free < self._min_free_gb:
            # Nicht als Fehler protokollieren und weitermachen: das ist eine Meldung, die
            # jemand sehen muss, und sie steht darum auch in `GET /health`.
            message = (
                f"Nur {free:.1f} GB frei in {directory}, mindestens "
                f"{self._min_free_gb:.1f} GB verlangt. Kein Backup — ein Backup, das die "
                f"Platte füllt, nimmt die Anlage mit."
            )
            log.error("Backup abgebrochen: zu wenig Platz", extra={"frei_gb": round(free, 2)})
            outcome = BackupOutcome(created=None, error=message)
            self.last_outcome = outcome
            return outcome

        target = directory / stamp(now)
        try:
            async with self._sessions() as session:
                result = await dump(session, target, media_root=self._media_root, now=now)
        except Exception:
            # Der Zeitplan darf nicht stehenbleiben: ein fehlgeschlagenes Backup ist
            # schlimm, eine Schleife, die danach nie wieder läuft, ist schlimmer.
            log.exception("Backup fehlgeschlagen", extra={"ziel": str(target)})
            outcome = BackupOutcome(
                created=None,
                error=(
                    "Die Sicherung konnte wegen eines internen Fehlers nicht erstellt werden. "
                    "Bitte erneut versuchen; Details stehen im Serverprotokoll."
                ),
            )
            self.last_outcome = outcome
            return outcome

        problems = verify_files(target)
        if problems:
            outcome = BackupOutcome(created=target.name, error="; ".join(problems))
            log.error("Backup geschrieben, aber fehlerhaft", extra={"probleme": problems})
            self.last_outcome = outcome
            return outcome

        # **Erst prüfen, dann verschlüsseln.** Andersherum wäre die Prüfung wertlos: sie
        # liest die Klartextdateien, und die gibt es danach nicht mehr. Ein Backup, das
        # verschlüsselt und beschädigt ist, fällt sonst erst beim Restore auf.
        name = target.name
        final_path = target
        if self._encryption.enabled:
            try:
                encrypted = await encrypt(
                    target,
                    self._encryption,
                    rows=sum(entry.rows for entry in result.tables),
                    images=result.images,
                )
                name = encrypted.name
                final_path = encrypted
            except EncryptionError as error:
                # **Das Klartext-Verzeichnis bleibt stehen** — ein Backup ist besser als
                # keines, und der Fehler steht in `/health`. Es stillschweigend zu löschen
                # hiesse, wegen einer fehlenden Verschlüsselung die Sicherung zu verlieren.
                log.error("Backup nicht verschlüsselt", extra={"fehler": str(error)})
                outcome = BackupOutcome(
                    created=target.name,
                    error=(f"Das Backup liegt **unverschlüsselt** in {target.name}: {error}"),
                    encryption="unverschlüsselt (Verschlüsselung gescheitert)",
                )
                self.last_outcome = outcome
                return outcome

        # **Erst hochladen, dann aufräumen.** `prune()` löscht ältere lokale Backups; würde
        # es vor dem Upload laufen und der Upload danach scheitern, gäbe es im schlechtesten
        # Fall weder ein aktuelles Offsite-Backup noch genug lokale Generationen übrig.
        offsite = None
        upload = await upload_if_configured(
            final_path, encrypted=self._encryption.enabled, target=self._remote_target, now=now
        )
        if upload is not None:
            offsite = upload.detail

        removed = prune(directory, self._keep)
        outcome = BackupOutcome(
            created=name, removed=removed, encryption=self._encryption.describe, offsite=offsite
        )
        self.last_outcome = outcome
        return outcome

    def _remember(self, outcome: BackupOutcome) -> BackupOutcome:
        self.last_outcome = outcome
        return outcome

    # ── Zustand für /health ───────────────────────────────────────────────────

    def age(self, now: datetime) -> timedelta | None:
        """Wie alt das neueste Backup ist, oder `None`, wenn es keines gibt."""
        directory, _ = self.resolve_directory()
        latest = newest(directory) if directory is not None else None
        if latest is None:
            return None
        created = created_at_of(latest)
        return None if created is None else now - created

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def interval(self) -> timedelta:
        """Abstand zwischen zwei Backups — bei Cron der Abstand der beiden Termine um `jetzt`."""
        if self._cron is not None and self._zone is not None:
            now = self._clock.now()
            before = previous_slot(self._cron, now, self._zone)
            after = next_slot(self._cron, now, self._zone)
            if before is not None and after is not None:
                return after - before
        return self._interval

    @property
    def cron(self) -> Cron | None:
        return self._cron

    def next_run(self) -> datetime | None:
        """Wann der nächste Termin ist (nur bei Cron), für die Anzeige."""
        if self._cron is None or self._zone is None:
            return None
        return next_slot(self._cron, self._clock.now(), self._zone)

    @property
    def target(self) -> str:
        return self._target

    @property
    def keep(self) -> int:
        return self._keep

    @property
    def media_enabled(self) -> bool:
        return self._media_root is not None

    @property
    def directory(self) -> Path:
        return self._directory

    @property
    def encryption(self) -> Recipe:
        """Wie gesichert wird. Steht in `GET /health`, damit niemand ein Klartext-Backup für
        ein geschütztes hält."""
        return self._encryption
