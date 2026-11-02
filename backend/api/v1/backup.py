"""Backup einrichten, USB-Stick verwalten, Backup einspielen (WP-463, Spec §65).

**Vom Benutzer angestossen:** „ich will in der GUI unter Mehr → System ein Backup
konfigurieren — wie oft, wann (quasi Crontab editierbar), wohin (USB-Stick am NUC), wie viele
Generationen. Der Stick soll sich in der GUI einrichten (formatieren) lassen. Und ein
Restore: auf einer frisch aufgesetzten Anlage einspielen, und alles ist wieder da."

Drei Bereiche in einem Router, weil sie in der Oberfläche eine Seite sind:

* **Plan** (`GET/PUT /settings/backup`, `POST /settings/backup/run`) — Zeitplan im
  Cron-Format, Ziel, Aufbewahrung, Bilder ja/nein. Liegt in `app_setting`
  (`core/settings_store.py`) und gilt ohne Neustart.
* **USB** (`POST /settings/backup/usb`) — Anforderungen an den Host-Dienst
  `scripts/usb_agent.py`. Das Backend formatiert selbst nichts (es läuft im Container).
  `PUT /settings/backup/media-target` (WP-515) gehört ebenfalls hierher: derselbe Stick
  kann auch Kamerabilder aufnehmen, verwaltet wird er trotzdem nur an dieser einen Stelle.
* **Restore** (`/settings/backup/restore…`) — ein Backup aus dem internen Ordner, vom Stick
  oder hochgeladen einspielen.

**Nur mit Rolle `admin`** (sobald eine Anmeldung verlangt ist). Ein Restore überschreibt die
ganze Anlage, ein Format löscht einen Datenträger.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from api.context import AppContext
from api.deps import ContextDep, SessionDep, require_admin
from core import backup_restore, settings_store, usb_storage
from core.backup import created_at_of, existing, size_of
from core.cron import CronError, parse
from core.encryption import Recipe
from core.logging import get_logger
from grow.models import Grow

router = APIRouter(prefix="/settings/backup", tags=["backup"])
log = get_logger(__name__)

FORMAT_CONFIRMATION = "FORMATIEREN"
MAX_UPLOAD_BYTES = 2 * 1024**3
UPLOAD_NAME = re.compile(r"^\d{8}T\d{6}Z(\.tar\.gpg|\.manifest\.json)$")


# ── Modelle ───────────────────────────────────────────────────────────────────


class PlanOut(BaseModel):
    enabled: bool
    cron: str | None
    """`null` heisst: kein Cron-Zeitplan, es gilt `interval_h`."""
    interval_h: float
    keep: int
    target: Literal["internal", "usb"]
    media: bool
    notify: bool


class PlanIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    cron: str | None = Field(default=None, max_length=100)
    keep: int = Field(ge=1, le=365)
    target: Literal["internal", "usb"]
    media: bool = False
    notify: bool = True


class GenerationOut(BaseModel):
    name: str
    created_at: datetime | None
    size_bytes: int
    encrypted: bool


class OutcomeOut(BaseModel):
    ok: bool
    created: str | None
    skipped: str | None
    error: str | None
    encryption: str
    offsite: str | None


class UsbDeviceOut(BaseModel):
    path: str
    model: str
    size_bytes: int
    prepared: bool
    mounted: bool
    formattable: bool
    reason: str | None
    free_bytes: int | None
    total_bytes: int | None
    contents: list[dict[str, object]]


class UsbOut(BaseModel):
    available: bool
    """`false` heisst: keine USB-Verwaltung auf diesem Gerät (Cloud, oder Dienst fehlt)."""
    reason: str | None
    missing_tools: list[str]
    devices: list[UsbDeviceOut]
    operation: dict[str, object] | None


class OverviewOut(BaseModel):
    plan: PlanOut
    timezone: str
    directory: str | None
    """Wohin gerade gesichert würde — `null`, wenn das Ziel nicht erreichbar ist."""
    target_problem: str | None
    next_run: datetime | None
    outcome: OutcomeOut | None
    generations: list[GenerationOut]
    encryption: str
    usb: UsbOut
    media_target: Literal["internal", "usb"]
    """Speicherort für Kamerabilder (WP-515) — derselbe Stick, dieselbe Verwaltung."""


class MediaTargetIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: Literal["internal", "usb"]


class UsbActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["format", "mount", "unmount"]
    device: str = Field(max_length=100)
    confirm: str | None = None


class RequestOut(BaseModel):
    request_id: str


class RequestResultOut(BaseModel):
    done: bool
    ok: bool | None = None
    message: str | None = None


class CandidateOut(BaseModel):
    key: str
    source: Literal["internal", "usb", "upload"]
    name: str
    created_at: datetime | None
    encrypted: bool
    size_bytes: int


class RestoreOverviewOut(BaseModel):
    candidates: list[CandidateOut]
    job: dict[str, object]
    grows: int
    confirmation: str
    passphrase_configured: bool


class RestoreIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str = Field(max_length=200)
    confirm: str
    passphrase: str | None = Field(default=None, max_length=500)


# ── Hilfen ────────────────────────────────────────────────────────────────────


def _plan(context: AppContext) -> PlanOut:
    settings = context.settings
    return PlanOut(
        enabled=settings.backup_enabled,
        cron=settings.backup_cron,
        interval_h=settings.backup_interval_h,
        keep=settings.backup_keep,
        target=settings.backup_target,
        media=settings.backup_media,
        notify=settings.backup_notify,
    )


def _usb(context: AppContext) -> UsbOut:
    state = usb_storage.status(context.settings.usb_agent_dir, context.clock.now())
    return UsbOut(
        available=state.available,
        reason=state.reason,
        missing_tools=state.missing_tools,
        devices=[
            UsbDeviceOut(
                path=device.path,
                model=device.model,
                size_bytes=device.size_bytes,
                prepared=device.prepared,
                mounted=device.mounted,
                formattable=device.formattable,
                reason=device.reason,
                free_bytes=device.free_bytes,
                total_bytes=device.total_bytes,
                contents=list(device.contents),
            )
            for device in state.devices
        ],
        operation=state.operation,
    )


def _sources(context: AppContext) -> dict[str, Path]:
    """Die Ordner, aus denen ein Restore lesen darf — **abschliessend**."""
    settings = context.settings
    sources: dict[str, Path] = {
        "internal": settings.backup_dir,
        "upload": settings.backup_dir / backup_restore.UPLOAD_DIR,
    }
    folder, _ = usb_storage.target_directory(
        settings.usb_agent_dir, settings.backup_usb_dir, context.clock.now()
    )
    if folder is not None:
        sources["usb"] = folder
    return sources


# ── Plan ──────────────────────────────────────────────────────────────────────


@router.get("", response_model=OverviewOut, summary="Backup: Einstellung, Stand, Generationen")
async def overview(context: ContextDep) -> OverviewOut:
    scheduler = context.backups
    directory, problem = scheduler.resolve_directory()
    generations = (
        [
            GenerationOut(
                name=path.name,
                created_at=created_at_of(path),
                size_bytes=size_of(path),
                encrypted=path.is_file(),
            )
            for path in reversed(existing(directory))
        ]
        if directory is not None
        else []
    )
    last = scheduler.last_outcome
    return OverviewOut(
        plan=_plan(context),
        timezone=context.settings.timezone,
        directory=str(directory) if directory is not None else None,
        target_problem=problem or None,
        next_run=scheduler.next_run(),
        outcome=OutcomeOut(
            ok=last.ok,
            created=last.created,
            skipped=last.skipped,
            error=last.error,
            encryption=last.encryption,
            offsite=last.offsite,
        )
        if last is not None
        else None,
        generations=generations,
        encryption=scheduler.encryption.describe,
        usb=_usb(context),
        media_target=context.settings.media_target,
    )


@router.put("", response_model=PlanOut, summary="Backup-Plan setzen")
async def set_plan(
    data: PlanIn, request: Request, session: SessionDep, context: ContextDep
) -> PlanOut:
    """Speichert Zeitplan, Ziel, Aufbewahrung — und wirkt ab dem nächsten Nachsehen."""
    require_admin(request, "das Backup zu konfigurieren")
    cron = (data.cron or "").strip() or None
    if cron is not None:
        try:
            parse(cron)
        except CronError as error:
            # Hier prüfen, nicht erst beim Anwenden: `model_copy` validiert nicht, ein
            # kaputter Wert stünde sonst gespeichert in der Datenbank und legte den Zeitplan
            # beim nächsten Start lahm.
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(error)) from error
    values: dict[str, settings_store.JsonValue] = {
        "backup_enabled": data.enabled,
        "backup_cron": cron,
        "backup_keep": data.keep,
        "backup_target": data.target,
        "backup_media": data.media,
        "backup_notify": data.notify,
    }
    for key, value in values.items():
        await settings_store.speichere(session, key, value)
    await session.commit()
    context.uebernimm_einstellungen(settings_store.anwenden(context.settings, values))
    await context.backups.ensure_running()
    if not data.notify:
        await context.backups.report_disabled()
    return _plan(context)


@router.post("/run", response_model=OutcomeOut, summary="Backup jetzt ausführen")
async def run_now(request: Request, context: ContextDep) -> OutcomeOut:
    require_admin(request, "ein Backup auszulösen")
    outcome = await context.backups.run_once(force=True)
    return OutcomeOut(
        ok=outcome.ok,
        created=outcome.created,
        skipped=outcome.skipped,
        error=outcome.error,
        encryption=outcome.encryption,
        offsite=outcome.offsite,
    )


# ── USB ───────────────────────────────────────────────────────────────────────


@router.post(
    "/usb", response_model=RequestOut, summary="USB-Stick einrichten, einhängen, auswerfen"
)
async def usb_action(data: UsbActionIn, request: Request, context: ContextDep) -> RequestOut:
    require_admin(request, "einen USB-Stick zu verwalten")
    settings = context.settings
    state = usb_storage.status(settings.usb_agent_dir, context.clock.now())
    if not state.available:
        raise HTTPException(status.HTTP_409_CONFLICT, state.reason or "USB-Dienst nicht verfügbar.")
    device = next((item for item in state.devices if item.path == data.device), None)
    if device is None and data.action != "unmount":
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{data.device} ist nicht angeschlossen.")
    if data.action == "format":
        if data.confirm != FORMAT_CONFIRMATION:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                f"Zur Bestätigung „{FORMAT_CONFIRMATION}“ eintippen — alle Daten auf dem "
                "Stick gehen verloren.",
            )
        if device is not None and not device.formattable:
            raise HTTPException(status.HTTP_409_CONFLICT, device.reason or "Nicht formatierbar.")
        if state.operation and state.operation.get("running"):
            raise HTTPException(status.HTTP_409_CONFLICT, "Der USB-Dienst ist gerade beschäftigt.")
    log.info("USB-Anforderung", extra={"aktion": data.action, "geraet": data.device})
    return RequestOut(
        request_id=usb_storage.request(settings.usb_agent_dir, data.action, data.device)
    )


@router.get(
    "/usb/requests/{request_id}", response_model=RequestResultOut, summary="Stand einer USB-Aktion"
)
async def usb_result(request_id: str, context: ContextDep) -> RequestResultOut:
    outcome = usb_storage.result(context.settings.usb_agent_dir, request_id)
    if outcome is None:
        return RequestResultOut(done=False)
    return RequestResultOut(
        done=True, ok=bool(outcome.get("ok")), message=str(outcome.get("message") or "")
    )


@router.put(
    "/media-target",
    response_model=dict[str, str],
    summary="Speicherort für Kamerabilder setzen (derselbe Stick wie Backup)",
)
async def set_media_target(
    data: MediaTargetIn, request: Request, session: SessionDep, context: ContextDep
) -> dict[str, str]:
    """WP-515. Eigener, kleiner Endpunkt statt ein Feld im Backup-Plan: die Kamera-Wahl
    hat einen eigenen Zeitpunkt (wann immer der Stick bereit ist), nicht den Zeitplan des
    Backups. Liegt trotzdem in diesem Router, weil die Verwaltung dieselbe bleibt — kein
    zweiter Ort in der Oberfläche für denselben Stick."""
    require_admin(request, "den Speicherort für Kamerabilder zu ändern")
    await settings_store.speichere(session, "media_target", data.target)
    await session.commit()
    context.uebernimm_einstellungen(
        settings_store.anwenden(context.settings, {"media_target": data.target})
    )
    return {"target": data.target}


# ── Restore ───────────────────────────────────────────────────────────────────


@router.get("/restore", response_model=RestoreOverviewOut, summary="Einspielbare Backups")
async def restore_overview(context: ContextDep, session: SessionDep) -> RestoreOverviewOut:
    found = backup_restore.candidates(_sources(context))
    grows = int(await session.scalar(select(func.count()).select_from(Grow)) or 0)
    return RestoreOverviewOut(
        candidates=[
            CandidateOut(
                key=item.key(),
                source=item.source,
                name=item.name,
                created_at=item.created_at,
                encrypted=item.encrypted,
                size_bytes=item.size_bytes,
            )
            for item in found
        ],
        job=backup_restore.JOB.as_dict(),
        grows=grows,
        confirmation=backup_restore.CONFIRMATION,
        passphrase_configured=Recipe.from_settings(context.settings).passphrase is not None,
    )


@router.post(
    "/restore", response_model=dict[str, object], summary="Backup einspielen (ersetzt alles)"
)
async def restore_start(
    data: RestoreIn, request: Request, context: ContextDep
) -> dict[str, object]:
    """Startet die Wiederherstellung im Hintergrund; der Stand kommt aus `GET /restore`.

    **Ersetzt die gesamte Anlage** — Benutzer und Einstellungen eingeschlossen. Darum die
    getippte Bestätigung.
    """
    require_admin(request, "ein Backup einzuspielen")
    if data.confirm != backup_restore.CONFIRMATION:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Zur Bestätigung „{backup_restore.CONFIRMATION}“ eintippen — die aktuellen Daten "
            "werden ersetzt.",
        )
    candidate = backup_restore.find(_sources(context), data.key)
    if candidate is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dieses Backup gibt es nicht (mehr).")
    settings = context.settings
    configured = Recipe.from_settings(settings)
    recipe = Recipe(passphrase=data.passphrase) if data.passphrase else configured

    async def after() -> None:
        async with context.database.session_factory() as session:
            context.uebernimm_einstellungen(
                settings_store.anwenden(context.settings, await settings_store.lade(session))
            )

    try:
        job = backup_restore.start(
            candidate,
            recipe=recipe,
            sessions=context.database.session_factory,
            media_root=settings.media_root,
            scratch=settings.backup_dir,
            after=after,
        )
    except backup_restore.RestoreBusyError as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error
    log.warning("Wiederherstellung gestartet", extra={"backup": candidate.key()})
    return job.as_dict()


@router.put("/upload/{name}", response_model=dict[str, str], summary="Ein Backup hochladen")
async def upload(name: str, request: Request, context: ContextDep) -> dict[str, str]:
    """Nimmt `<zeitstempel>.tar.gpg` oder `<zeitstempel>.manifest.json` entgegen.

    Für den Umzug auf eine frische Anlage ohne USB-Stick (Cloud): erst die `.tar.gpg`, dann
    ihr `.manifest.json` (beides liegt nebeneinander im Backup-Ordner). Grenze der Grösse:
    der Proxy (`client_max_body_size`, 64 MB) — grössere Backups gehören per `scp` in den
    Backup-Ordner (`docs/BETRIEB.md` 10.3).
    """
    require_admin(request, "ein Backup hochzuladen")
    if not UPLOAD_NAME.match(name):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "Erwartet wird <zeitstempel>.tar.gpg oder <zeitstempel>.manifest.json.",
        )
    directory = context.settings.backup_dir / backup_restore.UPLOAD_DIR
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / name
    partial = directory / f"{name}.part"
    written = 0
    try:
        with partial.open("wb") as handle:
            async for chunk in request.stream():
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Datei zu gross.")
                handle.write(chunk)
        partial.replace(target)
    finally:
        partial.unlink(missing_ok=True)
    return {"name": name, "bytes": str(written)}
