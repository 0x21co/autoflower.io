"""Aufnehmen: manuell, im Intervall und als tägliches Referenzbild (Spec §26).

**Der Zustand steht in der Datenbank, nicht im Speicher.** Wann eine Kamera das letzte
Mal aufgenommen hat, leitet sich aus der Bildtabelle ab (`max(captured_at)` je Kamera und
Art). Ein Feld im Scheduler wäre schneller und falsch: nach einem Neustart des Hubs
stünde es auf „nie", und eine Kamera mit Stundentakt nähme sofort wieder auf. Nach einem
Stromausfall um 11:59 würde ausserdem das Referenzbild von 12:00 übersprungen, weil
niemand mehr weiss, dass es fehlt.

Dieselbe Haltung wie in ADR-0009: die Datenbankzeile ist die Wahrheit.

**Fehler werden festgehalten, nicht verschluckt.** Eine Kamera, die seit drei Tagen
nichts liefert, ist sonst nicht von einer zu unterscheiden, die nichts liefern soll.
`Camera.last_error` trägt den Grund, und ein Ereignis in der Timeline (§25) macht es
sichtbar.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import Clock
from core.logging import get_logger
from core.models import new_id
from grow.models import EventSource, GrowEvent
from media.camera import CameraRegistry
from media.models import Camera, Image, ImageKind
from media.storage import ImageStore, probe_format

log = get_logger(__name__)

UTC_ZONE = ZoneInfo("UTC")
"""Rückfall, wenn kein Aufrufer eine Ortszeit mitgibt.

Der Zeitplaner kennt die Zone der Anlage und reicht sie durch; eine Aufnahme von Hand
über die API braucht sie nur für die Wahl zwischen Tag- und Nachteinstellung, und dort
ist UTC eine vertretbare Näherung — schlimmstenfalls greift der Nachtsatz eine Stunde
zu früh."""


@dataclass(frozen=True, slots=True)
class CaptureResult:
    """Was eine Aufnahme ergeben hat — auch wenn sie nichts ergeben hat.

    Wie beim Ingest und beim Profil-Anwenden: **was nicht passiert ist, steht mit Grund
    da**, statt als Fehlercode ohne Einzelheiten. Der Zyklus läuft über alle Kameras,
    und eine, die nicht dran ist, ist kein Fehler.
    """

    camera_id: str
    image_id: str | None
    kind: ImageKind | None
    skipped: str | None = None
    """Warum nicht aufgenommen wurde. `None`, wenn aufgenommen wurde."""

    error: str | None = None
    """Warum es scheiterte. Ein Fehler ist kein Übersprungen."""

    @property
    def ok(self) -> bool:
        return self.image_id is not None


async def last_capture(
    session: AsyncSession, camera_id: str, kind: ImageKind | None = None
) -> datetime | None:
    """Zeitpunkt der letzten Aufnahme dieser Kamera, optional je Art."""
    query = select(func.max(Image.captured_at)).where(Image.camera_id == camera_id)
    if kind is not None:
        query = query.where(Image.kind == kind)
    moment: datetime | None = await session.scalar(query)
    return moment


async def capture(
    session: AsyncSession,
    *,
    camera: Camera,
    registry: CameraRegistry,
    store: ImageStore,
    clock: Clock,
    kind: ImageKind = ImageKind.MANUAL,
    zone: ZoneInfo = UTC_ZONE,
) -> CaptureResult:
    """Nimmt ein Bild auf und legt es ab.

    Reihenfolge wie in ADR-0009: **erst die Datei, dann die Zeile**, und scheitert die
    Zeile, wird die Datei zurückgenommen.

    Ein Treiber wird je Aufnahme aufgebaut und wieder abgebaut. Das ist eine Entscheidung
    gegen einen Verbindungspool: eine Kamera wird alle zehn Minuten gebraucht, nicht
    dauernd, und eine offene Verbindung über Stunden ist bei USB- und Netzwerkkameras
    genau der Zustand, der irgendwann hängt. Kostet ein paar Millisekunden je Aufnahme.
    """
    if camera.grow_id is None:
        return CaptureResult(
            camera_id=camera.id,
            image_id=None,
            kind=None,
            skipped=(
                "Die Kamera ist keinem Grow zugeordnet. Ein Bild ohne Grow wäre ein Bild "
                "ohne Bedeutung."
            ),
        )

    driver = None
    try:
        driver = registry.create(
            camera.driver_type, camera.id, driver_config_for(camera, clock.now(), zone), clock
        )
        await driver.connect()
        frame = await driver.capture()
        probe = probe_format(frame.data)
        store.check_size(frame.data)
    except Exception as error:  # noqa: BLE001
        # Auch ein unerwarteter Fehler darf den Zyklus nicht mitnehmen: eine Kamera ist
        # eine Quelle, und eine kaputte Quelle stoppt keinen Grow.
        await _remember_error(session, camera, error, clock)
        log.warning(
            "Aufnahme gescheitert",
            extra={"kamera": camera.id, "fehler": str(error)},
        )
        return CaptureResult(camera_id=camera.id, image_id=None, kind=kind, error=str(error))
    finally:
        if driver is not None:
            await driver.disconnect()

    moment = clock.now()
    image_id = new_id()
    relative = store.relative_path(image_id, moment, probe.image_format)
    store.write(relative, frame.data)
    try:
        session.add(
            Image(
                id=image_id,
                grow_id=camera.grow_id,
                zone_id=camera.zone_id,
                camera_id=camera.id,
                captured_at=moment,
                kind=kind,
                image_format=probe.image_format,
                width=probe.width,
                height=probe.height,
                size_bytes=len(frame.data),
                path=relative,
                caption=None,
            )
        )
        if camera.last_error is not None:
            # Eine gelungene Aufnahme löscht den alten Fehler. Sonst steht dort ewig ein
            # Problem, das es nicht mehr gibt — und niemand glaubt der Anzeige noch.
            camera.last_error = None
            camera.last_error_at = None
        await session.flush()
    except Exception:
        store.discard(relative)
        raise

    log.info(
        "Aufnahme abgelegt",
        extra={"kamera": camera.id, "bild": image_id, "art": kind.value, "bytes": len(frame.data)},
    )
    return CaptureResult(camera_id=camera.id, image_id=image_id, kind=kind)


async def _remember_error(
    session: AsyncSession, camera: Camera, error: Exception, clock: Clock
) -> None:
    """Hält den Fehler an der Kamera fest und meldet ihn **einmal** in der Timeline.

    Einmal, nicht in jedem Zyklus: eine Kamera mit ausgestecktem Kabel würde sonst alle
    zehn Minuten ein Ereignis erzeugen — dieselbe Lehre wie bei den 7.800 Audit-Zeilen
    aus WP-042. Der Wechsel von „ging" zu „geht nicht" ist die Nachricht, nicht der
    Zustand.
    """
    first_failure = camera.last_error is None
    camera.last_error = str(error)
    camera.last_error_at = clock.now()
    if first_failure and camera.grow_id is not None:
        session.add(
            GrowEvent(
                grow_id=camera.grow_id,
                occurred_at=clock.now(),
                type="camera_failed",
                source=EventSource.SYSTEM,
                title=f"Kamera '{camera.name}' liefert kein Bild",
                note=str(error),
                zone_id=camera.zone_id,
                subject_type="camera",
                subject_id=camera.id,
            )
        )
    await session.flush()


def driver_config_for(camera: Camera, now: datetime, zone: ZoneInfo) -> dict[str, Any]:
    """Treiberkonfiguration samt der Bildeinstellungen, die **jetzt** gelten (WP-115).

    Tag oder Nacht entscheidet dasselbe Fenster, das seit WP-105 die Nachtruhe steuert.
    Ein zweites Fenster nur für die Belichtung wäre eine zweite Wahrheit über dieselbe
    Frage — und die beiden würden auseinanderlaufen, sobald jemand eines davon ändert.

    **Ein leerer Nachtsatz bedeutet „auch nachts der Tagsatz", nicht „nachts nichts".**
    Wer keine Nachtwerte pflegt, hat keine zweite Einstellung gewollt; ihm die Kamera
    nachts auf Automatik zurückfallen zu lassen, wäre genau der überbelichtete Zustand,
    gegen den dieses Paket gebaut ist.
    """
    config = dict(camera.driver_config)
    nachts = in_night_window(camera, now, zone)
    controls = dict(camera.controls or {})
    if nachts and camera.controls_night:
        controls = dict(camera.controls_night)
    if controls:
        config["controls"] = controls
    return config


def in_night_window(camera: Camera, now: datetime, zone: ZoneInfo) -> bool:
    """Ob jetzt Nachtruhe ist — dann wird nicht aufgenommen (WP-105).

    **Der Anlass war ein schwarzes Bild.** Eine Webcam ohne Infrarot liefert in der
    Dunkelphase eine schwarze Fläche. Die kostet Platz, steht im Zeitraffer als Loch und
    macht den Vergleich zweier Tage schlechter, statt ihn zu ergänzen.

    **Das Fenster darf über Mitternacht gehen, und das ist der Normalfall** — eine
    Blütephase fährt 12/12, die Nacht liegt also typischerweise um Mitternacht herum. Ist
    `night_end` kleiner als `night_start`, liegt Mitternacht dazwischen; dann ist innerhalb
    des Fensters, wer **vor** dem Ende **oder nach** dem Beginn liegt. Genau hier steckt
    der Fehler, den man einmal macht: mit `start <= jetzt < end` wäre 23:00 bei
    22:00–06:00 draussen, und die Nachtruhe hätte nie gegriffen.

    **Beginn zählt dazu, Ende nicht.** Damit ergeben 22:00–06:00 und 06:00–22:00 zusammen
    genau einen Tag und keine Minute gehört zweimal. Um 06:00 wird wieder aufgenommen.

    Ortszeit, wie `reference_hour`: „ab 22 Uhr" heisst 22 Uhr vor Ort.
    """
    if not camera.night_skip_enabled:
        return False
    if camera.night_start is None or camera.night_end is None:
        # Sollte die Datenbank verhindern (`camera_night_window_complete`). Wenn doch:
        # **nicht** unterdrücken. Eine halbe Einstellung darf keine Bilder verschlucken.
        return False

    jetzt = now.astimezone(zone).time()
    beginn, ende = camera.night_start, camera.night_end
    if beginn < ende:
        return beginn <= jetzt < ende
    return jetzt >= beginn or jetzt < ende


async def due_kind(
    session: AsyncSession, camera: Camera, now: datetime, zone: ZoneInfo
) -> tuple[ImageKind, str] | None:
    """Entscheidet, ob und was jetzt aufgenommen werden soll.

    Reine Entscheidung, ohne Nebenwirkung — damit sie sich testen lässt, ohne eine
    Kamera zu bauen.

    **Das Referenzbild hat Vorrang.** Fallen beide zusammen, ist das Referenzbild das
    wichtigere: es ist der Vergleichspunkt zwischen den Tagen (§26), und ein
    Intervallbild gibt es zehn Minuten später wieder.
    """
    if not camera.enabled or camera.grow_id is None:
        return None

    # **Vor beiden Aufnahmearten**, auch vor dem Referenzbild: ein schwarzes Referenzbild
    # ist der schlechtere Vergleichspunkt, nicht der bessere. Liegt die Referenzstunde in
    # der Nachtruhe, entsteht an dem Tag keins — der Endpunkt weist beim Einrichten darauf
    # hin, statt es hier stillschweigend zu erledigen (`api/v1/cameras.py`).
    if in_night_window(camera, now, zone):
        return None

    if camera.reference_hour is not None:
        local = now.astimezone(zone)
        wanted = datetime.combine(local.date(), time(camera.reference_hour), tzinfo=zone)
        if local >= wanted:
            last = await last_capture(session, camera.id, ImageKind.REFERENCE)
            if last is None or last.astimezone(zone).date() < local.date():
                return ImageKind.REFERENCE, f"Referenzbild {camera.reference_hour}:00"

    if camera.interval_minutes is not None:
        last = await last_capture(session, camera.id, ImageKind.INTERVAL)
        if last is None:
            return ImageKind.INTERVAL, "erste Intervallaufnahme"
        if now - last >= timedelta(minutes=camera.interval_minutes):
            return ImageKind.INTERVAL, f"alle {camera.interval_minutes} min"

    return None


async def request_reference(
    session: AsyncSession, camera: Camera, now: datetime, zone: ZoneInfo
) -> str | None:
    """Fordert das Referenzbild einer entfernten Kamera an, wenn es fällig ist.

    Der Hub kann eine Kamera an einem anderen Rechner nicht auslösen, nur anfordern
    (`Camera.capture_requested_at`, ADR-0029). `due_kind` entscheidet für diese Kameras
    nicht, weil es den Treiber als nächstes aufriefe — hier wird dieselbe Frage für die
    Referenzstunde beantwortet und als Anforderung gesetzt.

    **Einmal je Tag.** Die Anforderung bleibt in der Konfiguration stehen, bis der Node sie
    abholt; sie jeden Durchlauf neu zu setzen, würde dort jedes Mal eine neue Aufnahme
    auslösen. `reference_requested_on` hält fest, für welchen Tag schon angefordert ist.
    Das nächste Bild des Nodes wird beim Ingest als Referenzbild abgelegt
    (`capture_kind`).

    Liefert den Grund zurück, wenn angefordert wurde, sonst `None`.
    """
    if not camera.enabled or camera.grow_id is None or camera.reference_hour is None:
        return None
    if in_night_window(camera, now, zone):
        return None

    local = now.astimezone(zone)
    wanted = datetime.combine(local.date(), time(camera.reference_hour), tzinfo=zone)
    if local < wanted:
        return None
    today = local.date().isoformat()
    if camera.extra.get("reference_requested_on") == today:
        return None
    last = await last_capture(session, camera.id, ImageKind.REFERENCE)
    if last is not None and last.astimezone(zone).date() >= local.date():
        return None

    camera.capture_requested_at = now
    camera.extra = {**camera.extra, "reference_requested_on": today, "capture_kind": "reference"}
    return f"Referenzbild {camera.reference_hour}:00 angefordert"
