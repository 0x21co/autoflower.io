"""Bild-Endpunkte (Spec §26, ADR-0009).

Die Ablage selbst — Pfade, Reihenfolge beim Schreiben und Löschen, Formatprüfung —
steckt in `media/storage.py`. **Hier steht kein Pfad.** Diese Trennung ist der Grund,
warum die Ablage austauschbar bleibt.

Was diese Datei hinzufügt, ist die Übersetzung in HTTP: aus einem abgelehnten Bild wird
ein 422 mit dem Grund, aus einer fehlenden Datei bei vorhandener Zeile ein 410, und aus
der Waisensuche eine Antwort, die das Problem **benennt** statt es zu bestreiten.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select

from api.deps import ContextDep, ImageStoreDep, SessionDep
from core.logging import get_logger
from core.models import new_id
from grow.models import Grow, GrowEvent
from media import retention
from media.models import Image, ImageKind
from media.storage import ImageRejectedError, probe_format
from media.timelapse import DEFAULT_FPS, ffmpeg_available, frames, render_video

log = get_logger(__name__)

router = APIRouter(prefix="/images", tags=["images"])

MEDIA_TYPES = {"jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


class ImageOut(BaseModel):
    """Ein Bild — **ohne** den Pfad.

    Der Pfad ist eine Angelegenheit der Ablage. Wer ihn nach draussen gibt, lädt dazu
    ein, ihn irgendwo zusammenzusetzen, und dann gibt es zwei Wahrheiten darüber, wo
    ein Bild liegt. Nach draussen geht die ID und darunter `/images/{id}/file`.
    """

    model_config = ConfigDict(from_attributes=True)

    id: str
    grow_id: str
    zone_id: str | None
    camera_id: str | None
    event_id: str | None
    captured_at: datetime
    kind: ImageKind
    image_format: str
    width: int | None
    height: int | None
    size_bytes: int
    caption: str | None


@router.post(
    "", response_model=ImageOut, status_code=status.HTTP_201_CREATED, summary="Bild ablegen"
)
async def upload_image(
    session: SessionDep,
    context: ContextDep,
    store: ImageStoreDep,
    file: Annotated[UploadFile, File(description="JPEG, PNG oder WebP")],
    grow_id: Annotated[str, Form()],
    zone_id: Annotated[str | None, Form()] = None,
    camera_id: Annotated[str | None, Form()] = None,
    event_id: Annotated[str | None, Form()] = None,
    captured_at: Annotated[datetime | None, Form()] = None,
    kind: Annotated[ImageKind, Form()] = ImageKind.MANUAL,
    caption: Annotated[str | None, Form()] = None,
) -> Image:
    """Nimmt ein Bild an (Spec §26).

    **Der Dateiname des Absenders wird nicht als Pfad verwendet** — nur, wenn nichts
    anderes da ist, als Beschriftung. Ein mitgeschickter Pfad wäre ein Ausbruch aus dem
    Verzeichnis mit Ansage.

    `captured_at` fehlt beim Hochladen aus der Hand meistens; dann gilt jetzt. Für ein
    nachgetragenes Foto ist die Angabe wichtig, denn ein Timelapse ordnet danach — nicht
    nach dem Zeitpunkt des Hochladens.

    **Erst die Datei, dann die Zeile** (ADR-0009). Scheitert die Zeile, wird die Datei
    zurückgenommen: es darf nie eine Zeile geben, die ein Bild verspricht, das fehlt.
    """
    if await session.get(Grow, grow_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")
    if event_id is not None and await session.get(GrowEvent, event_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ereignis unbekannt")

    data = await file.read()
    try:
        store.check_size(data)
        probe = probe_format(data)
    except ImageRejectedError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error)
        ) from error

    image_id = new_id()
    moment = captured_at or context.clock.now()
    relative = store.relative_path(image_id, moment, probe.image_format)

    store.write(relative, data)
    try:
        image = Image(
            id=image_id,
            grow_id=grow_id,
            zone_id=zone_id,
            camera_id=camera_id,
            event_id=event_id,
            captured_at=moment,
            kind=kind,
            image_format=probe.image_format,
            width=probe.width,
            height=probe.height,
            size_bytes=len(data),
            path=relative,
            caption=caption or file.filename,
        )
        session.add(image)
        await session.commit()
    except Exception:
        store.discard(relative)
        raise

    log.info(
        "Bild abgelegt",
        extra={"bild": image_id, "grow": grow_id, "bytes": len(data), "art": kind.value},
    )
    return image


@router.get("", response_model=list[ImageOut], summary="Bilder auflisten")
async def list_images(
    session: SessionDep,
    grow_id: str | None = Query(default=None),
    zone_id: str | None = Query(default=None),
    event_id: str | None = Query(default=None),
    kind: ImageKind | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=2000),
) -> list[Image]:
    """Bilder, neueste zürst.

    **Liest die Datenbank, nie das Verzeichnis** (ADR-0009). Ein Verzeichnislisting als
    Wahrheit hiesse, dass ein halb geschriebenes Bild als vorhanden gilt.

    `since`/`until` gehen auf `captured_at`, weil der Vergleich zweier Tage (§26) danach
    fragt und nicht nach dem Zeitpunkt des Hochladens.
    """
    query = select(Image).order_by(Image.captured_at.desc()).limit(limit)
    for column, value in (
        (Image.grow_id, grow_id),
        (Image.zone_id, zone_id),
        (Image.event_id, event_id),
        (Image.kind, kind),
    ):
        if value is not None:
            query = query.where(column == value)
    if since is not None:
        query = query.where(Image.captured_at >= since)
    if until is not None:
        query = query.where(Image.captured_at <= until)
    return list((await session.scalars(query)).all())


class RetentionOut(BaseModel):
    """Was die Aufbewahrung tun würde oder getan hat (§26, WP-044)."""

    keep_days: int
    cutoff: datetime | None
    would_delete: int
    bytes_freed: int
    kept_daily: int
    """Alte Intervallbilder, die als **Tagesbild** stehen bleiben — ein Timelapse ohne
    Rohmaterial wäre sonst nach der Frist leer."""

    protected: int
    """Alte Bilder, die aus einem anderen Grund bleiben: von Hand aufgenommen, Referenzbild
    oder an einem Ereignis (§16, §41)."""

    deleted: int
    note: str


@router.get("/retention", response_model=RetentionOut, summary="Aufbewahrung: Vorschau")
async def retention_preview(
    session: SessionDep,
    context: ContextDep,
    grow_id: str | None = Query(default=None),
) -> RetentionOut:
    """Zeigt, was die Aufbewahrung entfernen würde — **ohne es zu tun**.

    Dieselbe Rechnung wie der Vollzug, aus derselben Funktion. Eine Vorschau, die anders
    rechnet als das Löschen, ist schlimmer als keine: sie erzeugt Vertrauen in eine Zahl, die
    nicht stimmt.
    """
    found = await retention.plan(
        session,
        keep_days=context.settings.image_retention_days,
        now=context.clock.now(),
        zone=context.settings.zone,
        grow_id=grow_id,
    )
    return _retention_out(found, context.settings.image_retention_days, deleted=0)


@router.post("/retention", response_model=RetentionOut, summary="Aufbewahrung: ausführen")
async def retention_apply(
    session: SessionDep,
    context: ContextDep,
    store: ImageStoreDep,
    grow_id: str | None = Query(default=None),
) -> RetentionOut:
    """Entfernt, was älter ist als die Frist — **Zeile zürst, dann Datei**.

    Bricht der Vorgang dazwischen ab, bleibt eine Datei ohne Zeile: sie kostet Platz und ist
    über `GET /images/orphans` auffindbar. Andersherum bliebe eine Zeile ohne Datei — ein Bild,
    das die Liste verspricht und der Abruf nicht liefern kann (ADR-0009).

    Ohne gesetzte Frist passiert **nichts**, und die Antwort sagt es.
    """
    keep_days = context.settings.image_retention_days
    found = await retention.plan(
        session,
        keep_days=keep_days,
        now=context.clock.now(),
        zone=context.settings.zone,
        grow_id=grow_id,
    )
    deleted = await retention.apply(session, store=store, found=found)
    await session.commit()
    return _retention_out(found, keep_days, deleted=deleted)


def _retention_out(found: retention.Plan, keep_days: int, *, deleted: int) -> RetentionOut:
    return RetentionOut(
        keep_days=keep_days,
        cutoff=found.cutoff if keep_days > 0 else None,
        would_delete=found.count,
        bytes_freed=found.bytes_freed,
        kept_daily=found.kept_daily,
        protected=found.protected,
        deleted=deleted,
        note=(
            "Keine Aufbewahrungsfrist gesetzt — es wird nichts gelöscht "
            "(MOTHERPLANT_IMAGE_RETENTION_DAYS)."
            if keep_days <= 0
            else (
                f"Intervallbilder älter als {keep_days} Tage werden entfernt. Ein Bild je "
                f"Kalendertag bleibt, ebenso Referenz- und Handaufnahmen und alles an einem "
                f"Ereignis."
            )
        ),
    )


@router.get("/orphans", summary="Waisen benennen")
async def find_orphans(session: SessionDep, store: ImageStoreDep) -> dict[str, Any]:
    """Nennt, was auseinandergelaufen ist (ADR-0009).

    Dieser Endpunkt ist der bezahlte Preis der Ablage-Entscheidung. Dateien und Zeilen
    **können** auseinanderlaufen — ein Stromausfall zwischen zwei Schreibvorgängen
    reicht. Ein System, das behauptet, das könne nicht passieren, hat den Fehler nur
    unsichtbar gemacht.

    Beide Richtungen, weil sie verschieden schwer sind:
    - `dateien_ohne_zeile` ist Müll. Er kostet Platz, sonst nichts.
    - `zeilen_ohne_datei` sind **kaputte Bilder**: die Liste verspricht etwas, das der
      Abruf nicht liefern kann. Das ist der Fall, der eine Antwort braucht.
    """
    rows = list((await session.scalars(select(Image))).all())
    known = {image.path: image.id for image in rows}
    present = store.stored_files()

    missing = sorted(image_id for path, image_id in known.items() if path not in present)
    stray = sorted(present - set(known))
    return {
        "bilder": len(rows),
        "dateien": len(present),
        "zeilen_ohne_datei": missing,
        "dateien_ohne_zeile": stray,
        "in_ordnung": not missing and not stray,
    }


TimelapseKind = Literal["reference", "interval", "manual", "all"]
"""Welche Aufnahmen in ein Timelapse gehen.

Ein eigener Typ statt `ImageKind | None`, weil „alle" eine **Angabe** sein muss und kein
weggelassener Parameter: `?kind=` (leer) ist in FastAPI ein Validierungsfehler, und
`?kind` ganz weglassen heisst hier „Standard", also nur Referenzbilder. `all` ist damit
die ausdrückliche Wahl, die sie sein soll (ADR-0010).
"""


def _kind_filter(kind: TimelapseKind) -> ImageKind | None:
    return None if kind == "all" else ImageKind(kind)


class FrameOut(BaseModel):
    """Ein Bild in der Timelapse-Folge — **ohne Bilddaten und ohne Pfad**."""

    image_id: str
    captured_at: datetime
    day: int
    kind: ImageKind


class VideoSupport(BaseModel):
    """Ob ein Videoexport möglich ist — und wenn nicht, warum.

    Steht in der Antwort, damit die Oberfläche den Export-Knopf nur zeigt, wenn er etwas
    tut. Ein Knopf, der in einen Fehler führt, ist schlechter als keiner (ADR-0010).
    """

    available: bool
    reason: str | None = None


class TimelapseOut(BaseModel):
    """Die Bildfolge eines Timelapse (Spec §26, ADR-0010)."""

    grow_id: str
    kind: str
    count: int
    first_at: datetime | None
    last_at: datetime | None
    video: VideoSupport
    frames: list[FrameOut]


@router.get("/timelapse", response_model=TimelapseOut, summary="Timelapse-Bildfolge")
async def timelapse(
    session: SessionDep,
    context: ContextDep,
    grow_id: str = Query(),
    kind: TimelapseKind = Query(
        default="reference",
        description="Standard: nur Referenzbilder. 'all' nimmt jede Aufnahme.",
    ),
    camera_id: str | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    hour: int | None = Query(default=None, ge=0, le=23),
) -> TimelapseOut:
    """Die Bilder eines Timelapse in der richtigen Reihenfolge — **als Liste, nicht als
    Video** (ADR-0010).

    Abgespielt wird in der Oberfläche: das braucht nichts ausser dem Browser und läuft
    auf einem frischen Clone. Ein Video gibt es unter `/images/timelapse/video`, falls
    ffmpeg vorhanden ist.

    **Standardmäßig nur Referenzbilder.** Ein Timelapse aus allen Bildern zeigt vor
    allem das Licht an- und ausgehen; die Pflanze ist darin die kleinere Bewegung. Mit
    `hour` lässt sich aus Intervallbildern nachträglich eine Reihe zur gleichen
    Tageszeit bilden.
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    sequence = await frames(
        session,
        grow_id=grow_id,
        started_at=grow.started_at,
        kind=_kind_filter(kind),
        camera_id=camera_id,
        since=since,
        until=until,
        hour=hour,
        zone=context.settings.zone,
    )
    return TimelapseOut(
        grow_id=grow_id,
        kind=kind,
        count=len(sequence),
        first_at=sequence[0].captured_at if sequence else None,
        last_at=sequence[-1].captured_at if sequence else None,
        video=_video_support(),
        frames=[
            FrameOut(
                image_id=frame.image_id,
                captured_at=frame.captured_at,
                day=frame.day,
                kind=frame.kind,
            )
            for frame in sequence
        ],
    )


@router.get("/timelapse/video", summary="Timelapse als Videodatei")
async def timelapse_video(
    session: SessionDep,
    context: ContextDep,
    store: ImageStoreDep,
    grow_id: str = Query(),
    kind: TimelapseKind = Query(default="reference"),
    camera_id: str | None = Query(default=None),
    since: datetime | None = Query(default=None),
    until: datetime | None = Query(default=None),
    hour: int | None = Query(default=None, ge=0, le=23),
    fps: float = Query(default=DEFAULT_FPS, gt=0.0, le=60.0),
) -> Response:
    """Erzeugt ein MP4 — **wenn ffmpeg vorhanden ist**.

    Ist es nicht vorhanden: **503 mit dem Grund und dem Weg dorthin.** Kein leerer
    Download und keine erfundene Datei. Warum ffmpeg nicht im Image liegt, steht in
    ADR-0010: gemessen 419 MB Zuwachs auf 148 MB Basis, auf einer Box mit SD-Karte
    (ADR-0001) für eine Funktion, die die meisten selten brauchen.
    """
    support = _video_support()
    if not support.available:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=support.reason)

    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    sequence = await frames(
        session,
        grow_id=grow_id,
        started_at=grow.started_at,
        kind=_kind_filter(kind),
        camera_id=camera_id,
        since=since,
        until=until,
        hour=hour,
        zone=context.settings.zone,
    )
    if not sequence:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Keine Bilder für diese Auswahl. Standardmässig gehen nur Referenzbilder "
                "in ein Timelapse ein — mit kind=interval oder ohne kind sind es alle."
            ),
        )

    try:
        data = await render_video(store, sequence, fps=fps)
    except (RuntimeError, ValueError) as error:
        # Die Meldung von ffmpeg weitergeben: „Export fehlgeschlagen" ohne Grund ist der
        # Anfang einer langen Suche.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Videoexport fehlgeschlagen: {error}",
        ) from error

    return Response(
        content=data,
        media_type="video/mp4",
        headers={"Content-Disposition": f'attachment; filename="timelapse-{grow_id}.mp4"'},
    )


class ComparisonSide(BaseModel):
    """Ein Tag im Vergleich."""

    day: int
    image_id: str
    captured_at: datetime
    kind: ImageKind
    note: str | None = None
    """Warum dieses Bild, falls es nicht das Referenzbild ist.

    Ein Vergleich, der stillschweigend eine Intervallaufnahme um 03:00 gegen ein
    Referenzbild um 12:00 stellt, behauptet eine Veränderung, die vom Licht kommt.
    """


class ComparisonOut(BaseModel):
    left: ComparisonSide
    right: ComparisonSide
    days_between: int


@router.get("/compare", response_model=ComparisonOut, summary="Zwei Tage vergleichen")
async def compare_days(
    session: SessionDep,
    context: ContextDep,
    grow_id: str = Query(),
    day_a: int = Query(ge=1),
    day_b: int = Query(ge=1),
    camera_id: str | None = Query(default=None),
) -> ComparisonOut:
    """Vergleicht die Aufnahmen zweier Grow-Tage (Spec §26).

    Tagesnummern und keine Daten — dieselbe Sprache wie die Timeline („DAY 12", §25). Wer
    einen Grow vergleicht, denkt in Tagen seit dem Start, nicht in Kalenderdaten.

    Bevorzugt wird das **Referenzbild** des Tages. Gibt es keines, wird das erste Bild des
    Tages genommen **und das gesagt** (`note`): ein Vergleich zwischen einer Aufnahme um
    03:00 und einer um 12:00 zeigt vor allem das Licht.
    """
    grow = await session.get(Grow, grow_id)
    if grow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Grow unbekannt")

    sides = []
    for day in (day_a, day_b):
        side = await _side_for_day(session, grow, day, camera_id)
        if side is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Für Tag {day} gibt es keine Aufnahme.",
            )
        sides.append(side)

    return ComparisonOut(left=sides[0], right=sides[1], days_between=abs(day_b - day_a))


async def _side_for_day(
    session: SessionDep, grow: Grow, day: int, camera_id: str | None
) -> ComparisonSide | None:
    """Sucht das Bild eines Grow-Tages: Referenzbild zürst, sonst das erste des Tages."""
    from datetime import timedelta

    wanted = grow.started_at + timedelta(days=day - 1)
    query = (
        select(Image)
        .where(Image.grow_id == grow.id, func.date(Image.captured_at) == wanted)
        .order_by(Image.captured_at)
    )
    if camera_id is not None:
        query = query.where(Image.camera_id == camera_id)

    candidates = list((await session.scalars(query)).all())
    if not candidates:
        return None

    reference = next((image for image in candidates if image.kind is ImageKind.REFERENCE), None)
    chosen = reference or candidates[0]
    note = (
        None
        if reference is not None
        else (
            "Kein Referenzbild an diesem Tag — genommen wurde die erste Aufnahme. "
            "Aufnahmen zu verschiedenen Tageszeiten unterscheiden sich vor allem im Licht."
        )
    )
    return ComparisonSide(
        day=day,
        image_id=chosen.id,
        captured_at=chosen.captured_at,
        kind=chosen.kind,
        note=note,
    )


def _video_support() -> VideoSupport:
    if ffmpeg_available():
        return VideoSupport(available=True)
    # Der Text steht in der Oberfläche. Er nennt darum eine Handlung und keine
    # Messwerte — dieselbe Lehre wie bei den 409-Meldungen in WP-041a. Die Zahlen (148 MB
    # → 567 MB) und die Abwägung stehen in ADR-0010, wo sie hingehören.
    return VideoSupport(
        available=False,
        reason=(
            "Für eine Videodatei fehlt ffmpeg. Es liegt nicht im Image, weil es dessen "
            "Grösse fast vervierfacht — das Timelapse läuft auch ohne. Wer eine Datei "
            "zum Weitergeben braucht, installiert ffmpeg im Container nach: "
            "apt-get install -y ffmpeg"
        ),
    )


@router.get("/{image_id}", response_model=ImageOut, summary="Bild ansehen")
async def get_image(image_id: str, session: SessionDep) -> Image:
    image = await session.get(Image, image_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bild unbekannt")
    return image


@router.get("/{image_id}/file", summary="Bilddatei ausliefern")
async def get_image_file(image_id: str, session: SessionDep, store: ImageStoreDep) -> Response:
    """Liefert die Datei aus.

    **Fehlt die Datei bei vorhandener Zeile, ist das 410 und nicht 404.** Der Unterschied
    ist die ganze Aussage: 404 hiesse „dieses Bild gab es nie", und das wäre eine
    Falschaussage, die den Fehler versteckt. 410 sagt, dass etwas verloren ist, und
    `GET /images/orphans` nennt es beim Namen.
    """
    image = await session.get(Image, image_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bild unbekannt")

    data = store.read(image.path)
    if data is None:
        log.error("Bilddatei fehlt zu vorhandener Zeile", extra={"bild": image_id})
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail=(
                "Das Bild ist in der Datenbank verzeichnet, die Datei fehlt aber im "
                "Medien-Verzeichnis. GET /api/v1/images/orphans nennt alle Fälle dieser "
                "Art."
            ),
        )
    return Response(
        content=data,
        media_type=MEDIA_TYPES[image.image_format.value],
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.delete(
    "/{image_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Bild loeschen",
)
async def delete_image(image_id: str, session: SessionDep, store: ImageStoreDep) -> Response:
    """Löscht ein Bild.

    **Erst die Zeile, dann die Datei** (ADR-0009). Scheitert die Datei, bleibt sie liegen
    und wird geloggt — ein liegengebliebenes Bild ist harmlos, eine fehlende Zeile wäre
    Verlust.

    Ohne Rückfrage: ein einzelnes Bild ist kein Bestand. Die Prüfung aus WP-043 greift
    dort, wo viele auf einmal betroffen wären — beim Löschen eines Grows.
    """
    image = await session.get(Image, image_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Bild unbekannt")

    path = image.path
    await session.delete(image)
    await session.commit()
    store.remove(path)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
