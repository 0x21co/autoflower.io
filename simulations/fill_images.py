"""Erzeugte Bilder fuer einen Grow (WP-028a, Spec §26, §49).

Ohne Kamera keine Bilder — und damit keine Moeglichkeit, die Ablage, die Timeline oder
spaeter das Timelapse anzusehen. Spec §49 verlangt, dass alles ohne Hardware lauffaehig
ist; dieses Skript ist der Anfang davon. Der **Kamera-Treiber** selbst gehoert nach
WP-028b: dort wird aufgenommen, hier wird nur eingespeist.

Die Bilder kommen aus **demselben Generator wie die Simulationskamera**
(`drivers/camera_simulation.render`, WP-028b). Zwei Generatoren fuer dasselbe Bild waeren
zwei Wahrheiten darueber, wie ein Simulationsbild aussieht — und die eine wuerde
irgendwann angepasst und die andere nicht.

Der Unterschied zur Kamera ist der Weg: dieses Skript schreibt **direkt** in die Ablage
und legt einen ganzen Zeitraum auf einmal an. Die Kamera nimmt einzeln und ueber den
normalen Weg auf (`media/capture.py`). Fuer „gib mir 14 Tage Bilder, damit ich ein
Timelapse ansehen kann" ist das Skript der richtige Weg; fuer alles, was das Aufnehmen
selbst prueft, die Kamera.

Ausfuehren:

    docker compose -f docker/docker-compose.yml run --rm backend \
        python /simulations/fill_images.py

Optionen ueber Umgebungsvariablen:
    IMAGES_GROW=<id>        Grow (Standard: der neueste)
    IMAGES_DAYS=14          Anzahl Tage
    IMAGES_PER_DAY=2        Aufnahmen je Tag
    IMAGES_HOUR=12          Uhrzeit des taeglichen Referenzbildes (Spec §26)

Fuer eine echte Aufnahme ueber den normalen Weg gibt es stattdessen
`POST /api/v1/cameras/{id}/capture` und den Kamera-Scheduler.
"""

from __future__ import annotations

import asyncio
import os
from datetime import datetime, time, timedelta

from sqlalchemy import select

import core.registry  # noqa: F401 — registriert alle ORM-Modelle
from core.config import get_settings
from core.database import Database
from core.logging import configure_logging, get_logger
from core.models import new_id
from drivers.camera_simulation import render
from grow.models import Grow
from media.models import Camera, Image, ImageFormat, ImageKind
from media.storage import ImageStore

log = get_logger("simulation")

WIDTH, HEIGHT = 320, 240
CAMERA_ID = "sim-cam-01"


async def _exists(session: object, camera_id: str, when: datetime, kind: ImageKind) -> bool:
    """Ob es fuer diesen Tag und diese Art schon eine Aufnahme dieser Kamera gibt."""
    from sqlalchemy import func

    found = await session.scalar(  # type: ignore[attr-defined]
        select(Image.id).where(
            Image.camera_id == camera_id,
            Image.kind == kind,
            func.date(Image.captured_at) == when.date(),
        )
    )
    return found is not None


async def main() -> None:
    settings = get_settings()
    store = ImageStore(settings)
    database = Database(settings)
    days = int(os.environ.get("IMAGES_DAYS", "14"))
    per_day = int(os.environ.get("IMAGES_PER_DAY", "2"))
    reference_hour = int(os.environ.get("IMAGES_HOUR", "12"))

    async with database.session_factory() as session:
        grow_id = os.environ.get("IMAGES_GROW")
        if grow_id:
            grow = await session.get(Grow, grow_id)
        else:
            grow = (
                await session.scalars(select(Grow).order_by(Grow.number.desc()).limit(1))
            ).first()
        if grow is None:
            raise SystemExit("Kein Grow vorhanden — erst einen anlegen.")

        # Die Bilder brauchen eine Kamera: `image.camera_id` ist seit WP-028b ein
        # Fremdschluessel, damit „Bilder dieser Kamera" nicht auf etwas zeigen kann, das
        # es nicht gibt. Beim ersten Lauf hat das genau hier zugeschlagen — richtig so.
        camera = await session.get(Camera, CAMERA_ID)
        if camera is None:
            camera = Camera(
                id=CAMERA_ID,
                name="Simulationskamera",
                grow_id=grow.id,
                driver_type="simulation",
                driver_config={"width": WIDTH, "height": HEIGHT},
            )
            session.add(camera)
            await session.flush()

        start = grow.started_at
        written = 0
        files: list[str] = []
        for day in range(days):
            # Die Flaeche waechst ueber den Zeitraum von 10 % auf 90 % — genau die
            # Groesse, die §27 spaeter messen soll („um 17 % gestiegen").
            coverage = 0.1 + 0.8 * (day / max(1, days - 1))
            for shot in range(per_day):
                hour = reference_hour if shot == 0 else (reference_hour + 6) % 24
                # Ortszeit: `relative_path` legt nach dem Kalendertag der Anlage ab, und
                # ein Referenzbild „12:00" ist 12 Uhr vor Ort gemeint (Spec §26).
                midnight = datetime.combine(start, time(), tzinfo=settings.zone)
                when = midnight + timedelta(days=day, hours=hour)
                kind = ImageKind.REFERENCE if shot == 0 else ImageKind.INTERVAL

                if await _exists(session, camera.id, when, kind):
                    # Idempotent: „lege 14 Tage an" zweimal ausgefuehrt ergibt 14 Bilder,
                    # nicht 28. Doppelte Referenzbilder eines Tages saehen im Timelapse
                    # wie ein Fehler des Timelapse aus — im echten Betrieb kann es sie
                    # nicht geben (`media.capture.due_kind` laesst eines je Tag zu).
                    continue

                data = render(WIDTH, HEIGHT, coverage=coverage)
                image_id = new_id()
                relative = store.relative_path(image_id, when, ImageFormat.PNG)
                store.write(relative, data)
                files.append(relative)
                session.add(
                    Image(
                        id=image_id,
                        grow_id=grow.id,
                        camera_id=camera.id,
                        captured_at=when,
                        kind=kind,
                        image_format=ImageFormat.PNG,
                        width=WIDTH,
                        height=HEIGHT,
                        size_bytes=len(data),
                        path=relative,
                        caption=f"Canopy Tag {day + 1} ({coverage * 100:.0f} % Deckung)",
                    )
                )
                written += 1
        try:
            await session.commit()
        except Exception:
            # Reihenfolge aus ADR-0009: die Dateien sind schon geschrieben. Kommt die
            # Zeile nicht zustande, werden sie zurueckgenommen — sonst waechst das Volume
            # mit jedem fehlgeschlagenen Lauf.
            for relative in files:
                store.discard(relative)
            raise

    log.info("%d Bilder fuer Grow #%d '%s' abgelegt.", written, grow.number, grow.name)
    log.info("Ablage: %s (ADR-0009 — Dateien, keine Blobs)", store.root)
    log.info("Ansehen: GET /api/v1/images?grow_id=%s", grow.id)


if __name__ == "__main__":
    # Ohne diesen Aufruf schreibt der Logger nichts, und das Skript laeuft still durch —
    # genau so ist es beim ersten Probelauf passiert. `run_scenario.py` macht es ebenso.
    configure_logging(level="INFO", fmt="text")
    asyncio.run(main())
