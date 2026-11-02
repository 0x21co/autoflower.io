"""Timelapse: Bildfolge und optionaler Videoexport (Spec §26, ADR-0010).

**Der Standardweg ist die Bildfolge.** Dieses Modul stellt zusammen, welche Bilder in
welcher Reihenfolge zu einem Timelapse gehören; abgespielt wird im Browser. Das braucht
nichts ausser dem Browser und läuft auf einem frischen Clone (Spec §49).

Der **Videoexport** braucht ffmpeg, und ffmpeg liegt nicht im Image: gemessen 419 MB
Zuwachs auf 148 MB Basis (ADR-0010). Fehlt es, sagt der Endpunkt das — kein leerer
Download.

**Warum das Referenzbild der Standard ist:** ein Timelapse aus allen Bildern zeigt vor
allem das Licht an- und ausgehen, die Pflanze ist darin die kleinere Bewegung. Aus den
täglichen Referenzbildern (§26: „Daily reference 12:00") entsteht das Wachstum, weil jede
Aufnahme zur gleichen Tageszeit entstand.
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from media.models import Image, ImageKind
from media.storage import ImageStore

log = get_logger(__name__)

FFMPEG = "ffmpeg"

DEFAULT_FPS = 8.0
"""Bilder je Sekunde im Video.

Acht, weil ein Timelapse aus täglichen Referenzbildern bei 90 Tagen dann rund elf
Sekunden lang ist — kurz genug, um es ganz anzusehen, langsam genug, um Veränderungen zu
erkennen. Bei 25 fps wären es dreieinhalb Sekunden und niemand sähe etwas.
"""


@dataclass(frozen=True, slots=True)
class Frame:
    """Ein Bild in der Folge — **ohne Bilddaten**.

    Die Daten holt die Oberfläche einzeln über `GET /images/{id}/file`. Alles in einer
    Antwort wären bei 4.500 Bildern à 2 MB rund 9 GB (ADR-0009, ADR-0010).
    """

    image_id: str
    captured_at: datetime
    day: int
    """Tagesnummer im Grow, wie in der Timeline (Spec §25) — „DAY 12", nicht ein Datum."""

    kind: ImageKind
    path: str
    """Relativer Pfad. Nur für den Videoexport, der die Dateien braucht; der Endpunkt
    gibt ihn nicht nach draussen (ADR-0009)."""


def ffmpeg_available() -> bool:
    """Ob ein Videoexport möglich ist.

    Wird an zwei Stellen gebraucht: in `GET /health` und in der Antwort des
    Bildfolge-Endpunkts, damit die Oberfläche den Export-Knopf nur zeigt, wenn er etwas
    tut. Ein Knopf, der in einen Fehler führt, ist schlechter als keiner.
    """
    return shutil.which(FFMPEG) is not None


async def frames(
    session: AsyncSession,
    *,
    grow_id: str,
    started_at: date,
    kind: ImageKind | None = ImageKind.REFERENCE,
    camera_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    hour: int | None = None,
    zone: ZoneInfo | None = None,
    limit: int = 5000,
) -> list[Frame]:
    """Die Bildfolge, chronologisch.

    `hour` wählt je Tag die Aufnahme, die dieser **Ortszeit**-Stunde am nächsten liegt.
    Damit lässt sich aus Intervallbildern nachträglich eine Referenzreihe bilden, wenn
    niemand vorher ein Referenzbild eingerichtet hat — und ein Timelapse zur gleichen
    Tageszeit ist der Unterschied zwischen sichtbarem Wachstum und flackerndem Licht.
    """
    query = select(Image).where(Image.grow_id == grow_id).order_by(Image.captured_at).limit(limit)
    if kind is not None:
        query = query.where(Image.kind == kind)
    if camera_id is not None:
        query = query.where(Image.camera_id == camera_id)
    if since is not None:
        query = query.where(Image.captured_at >= since)
    if until is not None:
        query = query.where(Image.captured_at <= until)

    rows = list((await session.scalars(query)).all())
    if hour is not None:
        rows = _closest_per_day(rows, hour, zone or ZoneInfo("UTC"))

    # **Die Tagesnummer gehoert in dieselbe Zone wie die Auswahl darueber** (WP-125).
    # `_closest_per_day` rechnet seit jeher in Ortszeit — die Nummer daneben tat es nicht,
    # und ein UTC-Datum verschiebt in Mitteleuropa alles vor 02:00 auf den Vortag.
    tagzone = zone or ZoneInfo("UTC")

    return [
        Frame(
            image_id=image.id,
            captured_at=image.captured_at,
            day=(image.captured_at.astimezone(tagzone).date() - started_at).days + 1,
            kind=image.kind,
            path=image.path,
        )
        for image in rows
    ]


def _closest_per_day(rows: list[Image], hour: int, zone: ZoneInfo) -> list[Image]:
    """Je Kalendertag die Aufnahme, die der gewünschten Stunde am nächsten liegt.

    Der Tag ist **Ortszeit**: „die Aufnahme von Dienstag um 12" meint den Kalendertag der
    Anlage. In UTC gerechnet fiele eine Aufnahme um 23:30 Ortszeit in den Folgetag und
    verdrängte dort die richtige — dieselbe Falle wie beim Lichtplan (WP-010) und bei den
    Bildpfaden (WP-028a).
    """
    best: dict[date, tuple[float, Image]] = {}
    for image in rows:
        local = image.captured_at.astimezone(zone)
        distance = abs((local.hour * 60 + local.minute) - hour * 60)
        current = best.get(local.date())
        if current is None or distance < current[0]:
            best[local.date()] = (distance, image)
    return [image for _, image in (best[day] for day in sorted(best))]


async def render_video(
    store: ImageStore, sequence: list[Frame], *, fps: float = DEFAULT_FPS
) -> bytes:
    """Baut ein MP4 aus der Bildfolge. Setzt voraus, dass ffmpeg vorhanden ist.

    ffmpeg bekommt eine **Concat-Liste** und nicht ein Muster wie `%05d.png`: die Dateien
    heissen nach ihrer ID und liegen nach Datum in Unterverzeichnissen (ADR-0009). Sie
    dafür umzubenennen oder zu kopieren wäre bei 4.500 Bildern ein zweites Mal dieselben
    Gigabyte.

    `-vf scale` erzwingt gerade Kantenlängen: H.264 kann keine ungeraden, und eine Kamera
    mit 1919 Pixeln Breite lässt ffmpeg sonst mit einem Fehler abbrechen, der wie ein
    Fehler des Hubs aussieht.
    """
    if not sequence:
        raise ValueError("keine Bilder")

    with tempfile.TemporaryDirectory() as work:
        listing = Path(work) / "frames.txt"
        seconds = 1.0 / fps
        lines = []
        for frame in sequence:
            absolute = store.root / frame.path
            # Concat-Format: Pfad und Dauer je Bild. Einfache Anführungszeichen im Pfad
            # gäbe es nur, wenn ein Pfad von aussen käme — er kommt aus der ID.
            lines.append(f"file '{absolute}'")
            lines.append(f"duration {seconds:.6f}")
        # Das letzte Bild braucht seinen Pfad zweimal, sonst schneidet ffmpeg es weg.
        lines.append(f"file '{store.root / sequence[-1].path}'")
        listing.write_text("\n".join(lines) + "\n")

        target = Path(work) / "timelapse.mp4"
        process = await asyncio.create_subprocess_exec(
            FFMPEG,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-pix_fmt",
            "yuv420p",
            "-r",
            f"{fps:g}",
            str(target),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await process.communicate()
        if process.returncode != 0 or not target.exists():
            # Die Meldung von ffmpeg weitergeben, nicht ersetzen: „Export fehlgeschlagen"
            # ohne Grund ist der Anfang einer langen Suche.
            raise RuntimeError(stderr.decode(errors="replace").strip() or "ffmpeg schlug fehl")

        data = target.read_bytes()

    log.info(
        "Timelapse erzeugt",
        extra={"bilder": len(sequence), "bytes": len(data), "fps": fps},
    )
    return data
