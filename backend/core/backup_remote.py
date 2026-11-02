"""Entferntes Backup-Ziel: S3 (Spec §65, WP-037c2).

**Nur verschlüsselte Backups verlassen das Haus.** Der Zeitplan (`core/backup_scheduler.py`)
ruft `upload_if_configured` erst auf, wenn das lokale Backup steht — und diese Funktion
weigert sich, ein unverschlüsseltes Verzeichnis hochzuladen. Kein Schalter hebt das auf: ein
Backup, das die Anlage verlässt, ist per Definition ausserhalb der eigenen Kontrolle, und
„verschlüsselt, aber der Betreiber wollte es diesmal nicht" ist keine Ausnahme, die dieses
Projekt anbietet.

**Die Kostenobergrenze ist Pflicht, nicht Vorgabe.** `S3Target.from_settings` verweigert die
Konfiguration, wenn `backup_s3_bucket` gesetzt ist, aber `backup_s3_max_monthly_gb` fehlt —
lieber ein Fehler beim Start als eine Rechnung am Monatsende.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from core.logging import get_logger
from core.s3 import S3Client, S3Error

log = get_logger(__name__)


class S3ConfigError(RuntimeError):
    """Das S3-Ziel ist unvollständig oder widersprüchlich konfiguriert."""


@dataclass(frozen=True, slots=True)
class S3Target:
    bucket: str
    region: str
    endpoint: str | None
    access_key: str
    secret_key: str
    prefix: str
    max_monthly_bytes: int
    transport: httpx.AsyncBaseTransport | None = None
    """Nur für Tests (siehe `core/s3.S3Client`) — im Betrieb immer `None`."""

    @classmethod
    def from_settings(cls, settings: Any) -> S3Target | None:
        """`None`, wenn kein Bucket gesetzt ist — S3 ist optional (Local First, ADR-0001).

        Ist ein Bucket gesetzt, müssen Zugangsdaten **und** die Kostenobergrenze mitkommen;
        sonst ein `S3ConfigError` mit dem fehlenden Feld, nicht ein stiller Teilbetrieb.
        """
        bucket = getattr(settings, "backup_s3_bucket", None) or None
        if bucket is None:
            return None

        access_key = getattr(settings, "backup_s3_access_key", None) or None
        secret_key = getattr(settings, "backup_s3_secret_key", None) or None
        max_gb = getattr(settings, "backup_s3_max_monthly_gb", None)

        missing = []
        if not access_key:
            missing.append("MOTHERPLANT_BACKUP_S3_ACCESS_KEY")
        if not secret_key:
            missing.append("MOTHERPLANT_BACKUP_S3_SECRET_KEY")
        if not max_gb:
            missing.append("MOTHERPLANT_BACKUP_S3_MAX_MONTHLY_GB")
        if missing:
            raise S3ConfigError(
                f"MOTHERPLANT_BACKUP_S3_BUCKET ist gesetzt, aber es fehlt: {', '.join(missing)}. "
                "Ein Ziel, das Geld kostet, braucht Zugangsdaten und eine Obergrenze — keins "
                "davon hat einen Vorgabewert, der geraten wäre."
            )

        # Fuer mypy: nach der Pruefung oben stehen alle drei Werte fest, nicht mehr
        # optional. Ein `assert` statt `cast()`, weil es auch zur Laufzeit gilt.
        assert access_key is not None
        assert secret_key is not None
        assert max_gb is not None

        return cls(
            bucket=bucket,
            region=getattr(settings, "backup_s3_region", "eu-central-1"),
            endpoint=getattr(settings, "backup_s3_endpoint", None) or None,
            access_key=access_key,
            secret_key=secret_key,
            prefix=getattr(settings, "backup_s3_prefix", "motherplant"),
            max_monthly_bytes=int(max_gb * 1024 * 1024 * 1024),
        )

    def client(self) -> S3Client:
        return S3Client(
            bucket=self.bucket,
            access_key=self.access_key,
            secret_key=self.secret_key,
            region=self.region,
            endpoint=self.endpoint,
            transport=self.transport,
        )

    def month_prefix(self, when: datetime) -> str:
        return f"{self.prefix}/{when:%Y-%m}"

    def key_for(self, filename: str, when: datetime) -> str:
        return f"{self.month_prefix(when)}/{filename}"


@dataclass(frozen=True, slots=True)
class UploadOutcome:
    uploaded: bool
    detail: str
    """Menschentext fürs Protokoll und `GET /health` — immer gesetzt, auch im Erfolgsfall,
    aus demselben Grund wie `BackupOutcome.encryption`: „hochgeladen" ohne Ziel und Grösse
    ist keine Auskunft."""


async def upload_if_configured(
    path: Path, *, encrypted: bool, target: S3Target | None, now: datetime
) -> UploadOutcome | None:
    """Lädt `path` zum S3-Ziel hoch — oder sagt, warum nicht.

    `None`, wenn kein Ziel konfiguriert ist: das ist der Normalfall (Local First) und
    braucht keine Zeile in jedem Backup-Protokoll.
    """
    if target is None:
        return None

    if not encrypted:
        message = (
            "Kein Upload: das lokale Backup ist unverschlüsselt. Ein Backup, das das Haus "
            "verlässt, muss verschlüsselt sein (MOTHERPLANT_BACKUP_GPG_RECIPIENT oder "
            "MOTHERPLANT_BACKUP_GPG_PASSPHRASE) — dafür gibt es keine Ausnahme."
        )
        log.warning("S3-Upload uebersprungen: unverschluesselt", extra={"pfad": str(path)})
        return UploadOutcome(uploaded=False, detail=message)

    client = target.client()
    size_bytes = path.stat().st_size

    try:
        already_uploaded = sum(
            obj.size_bytes for obj in await client.list_objects(target.month_prefix(now))
        )
    except S3Error as error:
        message = f"Kein Upload: Auflistung des S3-Ziels fehlgeschlagen ({error})."
        log.error("S3-Auflistung fehlgeschlagen", extra={"fehler": str(error)})
        return UploadOutcome(uploaded=False, detail=message)

    if already_uploaded + size_bytes > target.max_monthly_bytes:
        cap_gb = target.max_monthly_bytes / (1024**3)
        used_gb = already_uploaded / (1024**3)
        message = (
            f"Kein Upload: die Monatsobergrenze von {cap_gb:.1f} GB wäre überschritten "
            f"({used_gb:.2f} GB bereits hochgeladen in diesem Monat, "
            f"{size_bytes / 1024**3:.2f} GB zusätzlich fällig). Lokal ist das Backup trotzdem da."
        )
        log.warning(
            "S3-Upload uebersprungen: Monatsobergrenze",
            extra={"bereits_gb": round(used_gb, 2), "grenze_gb": cap_gb},
        )
        return UploadOutcome(uploaded=False, detail=message)

    key = target.key_for(path.name, now)
    try:
        await client.put_object(key, path)
    except S3Error as error:
        message = f"Upload fehlgeschlagen: {error}. Lokal ist das Backup trotzdem da."
        log.error("S3-Upload fehlgeschlagen", extra={"fehler": str(error), "schluessel": key})
        return UploadOutcome(uploaded=False, detail=message)

    log.info("Backup zu S3 hochgeladen", extra={"bucket": target.bucket, "schluessel": key})
    return UploadOutcome(
        uploaded=True, detail=f"s3://{target.bucket}/{key} ({size_bytes / 1024**2:.1f} MB)"
    )
