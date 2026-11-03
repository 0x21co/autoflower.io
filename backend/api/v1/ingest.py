"""Der Weg, auf dem ein Camera Edge Node seine Bilder loswird (WP-216).

Briefing: `docs/CAMERA_EDGE_NODE.md`, §12–§16 und §22. Die Gegenseite steht im selben
Repository unter `edge/camera-node/motherplant_edge/uploader.py` — **sie war zuerst da**,
und die Pfade und Feldnamen hier richten sich nach ihr, nicht umgekehrt.

Vier Endpunkte:

```text
POST /api/v1/ingest/cameras/{camera_id}/images          multipart/form-data
POST /api/v1/ingest/nodes/{node_id}/heartbeat           application/json
GET  /api/v1/ingest/cameras/{camera_id}/config          application/json
POST /api/v1/ingest/cameras/{camera_id}/stream-frame    multipart/form-data
```

**Der vierte ist die Live-Ansicht** (WP-261, ADR-0030): ein Einzelbild, das die Anlage
sofort an Betrachter weiterreicht und **nicht** ablegt — kein `Image`, keine
`capture_id`. Der Node sendet es nur, solange `KameraEinstellungen.stream_requested_until`
in der Zukunft liegt.

**Der dritte ist der Rueckweg** (WP-233, ADR-0029): bis dahin ging jede Verbindung vom Pi
zur Anlage, aber nie eine Einstellung zurueck. Wer in der Oberflaeche den Fokus der Kamera
verstellte, schrieb ihn in die Datenbank — und der Pi las weiter seine oertliche Datei.
Der Node fragt seine Einstellungen jetzt ab, statt dass jemand sie ihm hinstellt.

**Eine eigene Endpunktgruppe und nicht `POST /images`.** Der bestehende Bildpfad ist für
einen angemeldeten Menschen gebaut: er nimmt `grow_id` als Formularfeld entgegen und
verlangt eine Sitzung. Beides ist hier falsch. Ein Node hat keine Sitzung, sondern ein
Token (ADR-0008) — und **welcher Grow** gemeint ist, darf er nicht sagen dürfen: das
ergibt sich aus der Kamera, die ihm zugeordnet ist. Ein Feld, in dem ein Gerät seinen
Grow selbst benennt, wäre der Weg, in den Grow eines anderen Kunden zu schreiben (§16).

**Kein eigenes Bildmodell** (§14.3). Was hier ankommt, wird ein reguläres `Image` mit
`kind=INTERVAL` und geht durch dieselbe Ablage wie jede andere Aufnahme
(`media/storage.py`, ADR-0009). Timeline, Timelapse, Vergleich und Bildauswertung sehen
danach keinen Unterschied — und genau das ist der Zweck: der Pi ist eine weitere
Bildquelle, kein zweites System.

**Die Statuscodes sind Teil der Schnittstelle.** Der Uploader auf dem Pi teilt Antworten
in „später nochmal" und „sichtbarer Fehler" (`uploader.PERMANENT_STATUS`,
`TEMPORARY_STATUS`); was hier gewählt wird, entscheidet, ob eine Aufnahme wartet oder
verlorengeht. Jeder Code unten steht mit dieser Wirkung dabei.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from api.deps import ContextDep, ImageStoreDep, SessionDep
from api.node_auth import HEADER, NodeDep
from core.logging import get_logger
from core.models import new_id
from devices.models import Node
from devices.node_registry import mark_node_seen
from media.models import Camera, Image, ImageKind
from media.storage import ImageRejectedError, ImageTooLargeError, probe_format
from observations.models import SourceType
from observations.service import SourceEvent, assign_source

log = get_logger(__name__)

router = APIRouter(prefix="/ingest", tags=["ingest"])

ZUKUNFT_TOLERANZ = timedelta(minutes=15)
"""Wie weit ein `captured_at` in der Zukunft liegen darf, bevor es abgelehnt wird.

Nicht null: die Uhr eines Raspberry Pi ohne Batterie stellt sich per NTP, und ein paar
Sekunden Versatz gegen die Cloud sind normal. Aber auch nicht beliebig — ein Bild mit
einem Zeitstempel von morgen steht in der Timeline vor allen echten Aufnahmen und
verschiebt jeden Vergleich, ohne dass jemand die Ursache findet.
"""

VERGANGENHEIT_GRENZE = timedelta(days=365)
"""Wie alt eine Aufnahme höchstens sein darf.

**Bewusst grosszügig.** Der Node holt nach einem Netzausfall nach, und die Warteschlange
darf Tage alt sein; sie deswegen zu verwerfen wäre genau der Verlust, gegen den sie
gebaut ist. Ein Jahr trennt trotzdem sicher den Nachholfall von einer Uhr, die nach einem
Stromausfall auf 1970 steht — und ein Bild mit dem Datum 1970 landet in einem
Verzeichnis, in dem es niemand je wieder sucht.
"""


class BildAngenommen(BaseModel):
    """Die Quittung für eine Aufnahme.

    `duplicate` ist keine Kosmetik: der Node soll unterscheiden können, ob er gerade
    etwas Neues abgeliefert hat oder eine Wiederholung, deren Antwort beim ersten Mal
    verlorengegangen ist. Beides ist Erfolg — er nimmt die Aufnahme aus der Warteschlange
    —, aber nur das zweite gehört ins Log.
    """

    image_id: str
    capture_id: str
    duplicate: bool
    grow_id: str


class HeartbeatIn(BaseModel):
    """Was ein Edge Node über sich meldet (§22).

    **Unbekannte Felder werden verworfen statt abgelehnt** (Pydantic-Vorgabe `ignore`).
    Ein Node mit neuerer Runtime schickt irgendwann ein Feld mehr; würde die Cloud darauf
    mit 422 antworten, verlöre sie den Zustand genau des Geräts, das voraus ist — und der
    Uploader sähe einen dauerhaften Fehler. Ein Heartbeat ist eine Meldung, kein Vertrag.
    """

    model_config = ConfigDict(extra="ignore")

    runtime_version: str | None = None
    uptime_seconds: int | None = Field(default=None, ge=0)

    # ── Was ein ESP32-Node meldet (WP-210) ──────────────────────────────────────
    #
    # **Dieselben Feldnamen wie über MQTT** (`core/mqtt_codec.cpp`,
    # `BuildStatusPayload`). Die Firmware hat genau **einen** Erzeuger für ihre
    # Statusmeldung; nur der Transportweg unterscheidet sich (ADR-0026). Zwei
    # Payload-Formate für dieselbe Meldung wären zwei Wahrheiten, und die zweite ist
    # die, die man beim Ändern vergisst.
    #
    # **`firmware` ist nicht `runtime_version`.** Das ist keine Doppelung, sondern der
    # Unterschied, den WP-216 ausdrücklich festgehalten hat: `runtime_version` ist die
    # Python-Version eines Camera Edge Node und gehört **nicht** in
    # `Node.firmware_version` — diese Spalte vergleicht WP-209 mit dem Firmware-Katalog.
    # Ein ESP32 meldet dagegen genau die Zahl, die dort verglichen werden soll.

    firmware: str | None = Field(default=None, max_length=40)
    """Die Firmware-Version eines Node — landet in `Node.firmware_version`.

    Die Länge ist die der Spalte (`String(40)`). Ohne Grenze käme ein längerer Wert erst
    in der Datenbank an die Wand, und aus einer Meldung würde ein 500.
    """

    rssi: int | None = None
    uptime_s: int | None = Field(default=None, ge=0)
    free_heap: int | None = Field(default=None, ge=0)
    last_capture_at: datetime | None = None
    last_upload_at: datetime | None = None
    queued_images: int | None = Field(default=None, ge=0)
    spool_bytes: int | None = Field(default=None, ge=0)
    camera_connected: bool | None = None
    dropped_images: int | None = Field(default=None, ge=0)
    last_error: str | None = None

    # ── Was die Kamera kann (WP-234) ─────────────────────────────────────────────
    #
    # Braucht keinen eigenen Handhabungscode: beide Felder landen wie jedes andere
    # Edge-Feld unverändert in `Node.extra["edge"]`, zusammen mit `gemeldet_at` — genau
    # der Weg, den `api/v1/cameras.py::_reported_edge_controls` liest.

    controls: list[dict[str, Any]] | None = None
    """Wie `motherplant_camera.controls.parse_controls` sie liefert — dieselbe Form wie
    `ControlOut` (`api/v1/cameras.py`), damit `camera_controls()` sie ohne Übersetzung
    weiterreichen kann."""

    formats: list[dict[str, Any]] | None = None
    """Unterstützte MJPG-Auflösungen. Noch ungenutzt (Auflösungsauswahl folgt), aber
    additiv mitgemeldet, damit ein Node sie nicht zweimal ausliefern muss."""


class HeartbeatAngenommen(BaseModel):
    node_id: str
    status: str


# ── Bild ────────────────────────────────────────────────────────────────────────


@router.post(
    "/cameras/{camera_id}/images",
    response_model=BildAngenommen,
    status_code=status.HTTP_201_CREATED,
    summary="Aufnahme eines Edge Node entgegennehmen",
)
async def ingest_image(
    camera_id: str,
    request: Request,
    node: NodeDep,
    context: ContextDep,
    session: SessionDep,
    store: ImageStoreDep,
    image: Annotated[UploadFile, File(description="JPEG, PNG oder WebP")],
    capture_id: Annotated[str, Form(min_length=1, max_length=64)],
    captured_at: Annotated[datetime, Form()],
    width: Annotated[int | None, Form()] = None,
    height: Annotated[int | None, Form()] = None,
    sha256: Annotated[str | None, Form()] = None,
    runtime_version: Annotated[str | None, Form()] = None,
) -> Any:
    """Nimmt eine Aufnahme an und legt sie ab.

    **Die Prüfkette läuft serverseitig und in dieser Reihenfolge** (§16):

    1. **Token → Node.** `require_node` (ADR-0008). Ohne belegten Node ist hier Schluss —
       anders als beim Messwertpfad, wo eine namenlose Einspeisung im Heimnetz erlaubt
       ist. Ein Bild braucht eine Kamera, eine Kamera gehört einem Node, und „irgendwer"
       ist keine Zuordnung.
    2. **Kamera existiert** → sonst 404.
    3. **Kamera gehört diesem Node** (`Camera.node_id`) → sonst 403. Das ist die Zeile,
       die verhindert, dass ein Token die Kamera eines anderen bespielt.
    4. **Grow aus der Kamera**, nie aus der Anfrage.

    Erst danach das Bild: Größe, Format am Inhalt (ADR-0009), Prüfsumme, Zeitstempel.

    **Die Länge der `capture_id` steht am Feld und nicht in der Prüfkette.** Sie muss in
    `String(64)` passen; ohne die Angabe wäre eine zu lange Kennung kein 422, sondern ein
    500 aus der Datenbank — ein Fehler des Absenders, den die Anlage als eigenen meldet.
    """
    node_id = _node_or_401(node)
    context.image_ingest_throttle.check(node_id, 1)

    camera = await session.get(Camera, camera_id)
    if camera is None:
        # 404 ist für den Uploader endgültig, und das ist richtig: eine Kamera, die es
        # nicht gibt, gibt es beim nächsten Versuch auch nicht. Der Fehler steht dann am
        # Node sichtbar an, statt still eine Warteschlange volllaufen zu lassen.
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Kamera '{camera_id}' ist unbekannt.")

    if camera.node_id is None or camera.node_id != node_id:
        # **Ohne Angabe, wem sie gehört.** Wer sie nicht bespielen darf, muss auch nicht
        # erfahren, welcher Node es dürfte.
        log.warning(
            "Bild-Ingest für fremde Kamera abgelehnt",
            extra={"kamera": camera_id, "node": node_id},
        )
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Die Kamera '{camera_id}' ist diesem Node nicht zugeordnet.",
        )

    if not camera.enabled:
        # Stillgelegt heisst „nimm nicht auf" (WP-043). 403 ist endgültig, der Node hört
        # auf zu senden und zeigt den Grund an — das ist gewollt: eine stillgelegte Kamera,
        # die weiter Bilder in die Warteschlange legt, füllt die Karte des Pi.
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Die Kamera '{camera_id}' ist stillgelegt und nimmt keine Bilder an.",
        )

    if camera.grow_id is None:
        # **409 und nicht 422**, und der Unterschied ist die ganze Absicht: 409 steht in
        # keiner der beiden Listen des Uploaders und gilt dort als „später nochmal". Die
        # Aufnahmen bleiben also in der Warteschlange, bis jemand die Kamera einem Grow
        # zuordnet — und kommen dann nach. Ein Bild ohne Grow wäre ein Bild ohne
        # Bedeutung (ADR-0009), aber der Mangel ist behebbar und darf keine Bilder kosten.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Die Kamera '{camera_id}' ist keinem Grow zugeordnet. Bis dahin gibt es "
            "keinen Ort, an den das Bild gehört — die Aufnahme kann später erneut "
            "geschickt werden.",
        )

    moment = _pruefe_zeitpunkt(captured_at, jetzt=context.clock.now())

    data = await image.read()
    try:
        store.check_size(data)
        probe = probe_format(data)
    except ImageTooLargeError as error:
        # **Zwei Codes für zwei Fälle.** „Zu gross" ist 413 und trifft eine Grenze, die in
        # der Konfiguration steht (`MOTHERPLANT_MAX_IMAGE_MB`); „kein erkennbares Bild" ist
        # 422 und trifft den Inhalt. Der Node zeigt daraus zwei verschiedene Sätze an, und
        # beim ersten hilft eine Zahl in der Cloud, beim zweiten nicht. Unterschieden wird
        # an der Klasse, nicht am Text der Meldung.
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(error)) from error
    except ImageRejectedError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error

    _pruefe_summe(sha256, data)

    vorhanden = await session.scalar(select(Image).where(Image.capture_id == capture_id))
    if vorhanden is not None:
        # **Die Wiederholung eines angekommenen Bildes ist kein Fehler**, sondern der
        # Normalfall an einer Leitung, die abreisst (§12). Dieselbe Antwort wie beim ersten
        # Mal, damit der Node die Aufnahme aus der Warteschlange nimmt.
        return _quittung(vorhanden, duplicate=True)

    # Hat der Hub das Referenzbild angefordert (`media/capture.request_reference`), ist das
    # nächste Bild dieses: sonst fände der Scheduler am selben Tag keins und forderte nie
    # wieder an, und der Zeitraffer hätte kein Tagesbild.
    art = ImageKind.INTERVAL
    if camera.extra.get("capture_kind") == "reference":
        art = ImageKind.REFERENCE
        camera.extra = {k: v for k, v in camera.extra.items() if k != "capture_kind"}

    image_id = new_id()
    relative = store.relative_path(image_id, moment, probe.image_format)
    store.write(relative, data)
    zeile = Image(
        id=image_id,
        grow_id=camera.grow_id,
        zone_id=camera.zone_id,
        camera_id=camera.id,
        captured_at=moment,
        kind=art,
        image_format=probe.image_format,
        # **Die Abmessungen aus der Datei schlagen die aus dem Formular.** Was der Node
        # mitschickt, ist eine Behauptung; was in den ersten Bytes steht, ist das Bild.
        # Als Rückfall dienen die gemeldeten Zahlen — `probe` darf die Größe schuldig
        # bleiben, und dann ist eine plausible Angabe besser als keine.
        width=probe.width if probe.width is not None else width,
        height=probe.height if probe.height is not None else height,
        size_bytes=len(data),
        path=relative,
        capture_id=capture_id,
        extra={
            "ingest": {
                "node_id": node_id,
                "runtime_version": runtime_version or "",
                "sha256": sha256 or "",
            }
        },
    )
    session.add(zeile)
    try:
        # **Erst die Datei, dann die Zeile** (ADR-0009): oben geschrieben, hier festgemacht.
        await session.flush()
        await mark_node_seen(
            session, node_id=node_id, jetzt=context.clock.now(), ip_address=_absender(request)
        )
        await session.commit()
    except IntegrityError:
        # **Zwei Wiederholungen gleichzeitig.** Die `unique`-Bedingung auf `capture_id`
        # entscheidet, und zwar dort, wo geschrieben wird — eine Abfrage davor kann das
        # nicht, weil sie in beiden Anfragen leer zurückkommt. Der Verlierer nimmt seine
        # Datei zurück und antwortet mit der Zeile, die es schon gibt.
        await session.rollback()
        store.discard(relative)
        vorhanden = await session.scalar(select(Image).where(Image.capture_id == capture_id))
        if vorhanden is None:
            raise
        return _quittung(vorhanden, duplicate=True)
    except Exception:
        await session.rollback()
        store.discard(relative)
        raise

    log.info(
        "Edge-Aufnahme abgelegt",
        extra={
            "kamera": camera.id,
            "node": node_id,
            "bild": image_id,
            "bytes": len(data),
        },
    )

    # **Best Effort, nach dem Bild ist sicher.** Die Aufnahme selbst steht bereits fest
    # abgelegt und quittiert (WP-216); die Einordnung in eine `PlantObservation` ist ein
    # zweiter, unabhängiger Schreibvorgang (WP-245/246). Schlägt er an der Datenbank fehl
    # (Constraint-Konflikt, abgebrochene Verbindung), verliert der Kunde keine Aufnahme —
    # nur die Zuordnung fehlt und wird geloggt, nicht verschluckt.
    try:
        await assign_source(
            session,
            grow_id=camera.grow_id,
            zone_id=camera.zone_id,
            event=SourceEvent(SourceType.CANOPY_RGB, moment, ref=image_id),
        )
        await session.commit()
    except SQLAlchemyError:
        await session.rollback()
        log.warning(
            "Beobachtungszuordnung für Edge-Aufnahme fehlgeschlagen",
            extra={"kamera": camera.id, "node": node_id, "bild": image_id},
        )

    return _quittung(zeile, duplicate=False)


# ── Heartbeat ───────────────────────────────────────────────────────────────────


@router.post(
    "/nodes/{node_id}/heartbeat",
    response_model=HeartbeatAngenommen,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Zustand eines Edge Node melden",
)
async def ingest_heartbeat(
    node_id: str,
    meldung: HeartbeatIn,
    request: Request,
    node: NodeDep,
    context: ContextDep,
    session: SessionDep,
) -> Any:
    """Nimmt den Zustand eines Edge Node entgegen (§22).

    **Der Online-Zustand geht durch `mark_node_seen`** und nirgends sonst. Es gibt schon
    drei Wege, auf denen ein Node „ich bin da" sagt (MQTT-`status`, Messwerte über HTTPS,
    jetzt der Heartbeat); ein vierter Ort, an dem `Node.status` gesetzt wird, wäre die
    vierte Wahrheit über dieselbe Frage. WP-210 soll diese Stelle mitbenutzen.

    **Die Edge-Zahlen liegen in `Node.extra`** und nicht in eigenen Spalten. Sie sind
    Anzeige, kein Fachdatum: nichts regelt danach, und niemand rechnet damit. `extra` ist
    genau dafür da (`HasMetadata`) und kostet keine Migration.

    **`runtime_version` landet nicht in `Node.firmware_version`.** Diese Spalte vergleicht
    WP-209 mit dem Firmware-Katalog (`FirmwareRelease.target == Node.kind`); eine
    Python-Version dort hiesse, der Oberfläche ein ESP32-Update für einen Raspberry Pi
    anzubieten. Die Runtime-Version des Edge Node ist eine andere Größe mit demselben
    Namen.
    """
    absender = _node_or_401(node)
    if absender != node_id:
        # Der Pfad sagt, über wen gemeldet wird; das Token sagt, wer meldet. Gehen die
        # auseinander, meldet ein Node über einen anderen — und das ist nie ein Tippfehler,
        # der sich lohnt zu erraten.
        log.warning(
            "Heartbeat für fremden Node abgelehnt",
            extra={"pfad": node_id, "token": absender},
        )
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Das Token gehört zu einem anderen Node.",
        )

    eintrag = await session.get(Node, node_id)
    if eintrag is None:
        # Ein gültiges Token ohne Node gibt es nur, wenn er zwischen Prüfung und Schreiben
        # verschwindet. Dann ist 404 die ehrliche Antwort.
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Node '{node_id}' ist unbekannt.")

    gemeldet = meldung.model_dump(exclude_none=True)
    for feld in ("last_capture_at", "last_upload_at"):
        wert = gemeldet.get(feld)
        if isinstance(wert, datetime):
            gemeldet[feld] = wert.isoformat()

    # **Zwei Melder, ein Endpunkt** (WP-210). Ein ESP32 meldet `firmware`, `rssi`,
    # `uptime_s`, `free_heap`; ein Camera Edge Node seine Runtime-Zahlen. Was zu wem
    # gehört, entscheidet der Feldname — und die ESP32-Zahlen landen **genau dort, wo der
    # MQTT-Weg sie hinschreibt** (`devices/telemetry.py`): oben in `extra`, nicht unter
    # `edge`. Zwei Formen derselben Meldung sähe die Oberfläche als zwei Geräteklassen.
    node_zahlen = {
        feld: gemeldet.pop(feld) for feld in ("rssi", "uptime_s", "free_heap") if feld in gemeldet
    }
    firmware = gemeldet.pop("firmware", None)

    # **Neu zuweisen, nicht hineinschreiben.** JSONB-Spalten merken eine Änderung nur an
    # einem neuen Objekt; ein `extra["edge"] = …` auf dem geladenen Dict wird beim Commit
    # nicht mitgenommen und ist danach spurlos weg.
    aktualisiert: dict[str, Any] = {**(eintrag.extra or {}), **node_zahlen}
    # **`edge` nur, wenn die Edge-Runtime etwas gemeldet hat.** Ein ESP32 füllt diesen
    # Zweig sonst mit einem Zeitstempel und nichts weiter — und in der Übersicht sähe er
    # danach aus wie ein Kamera-Knoten ohne Kamera.
    if gemeldet:
        aktualisiert["edge"] = {**gemeldet, "gemeldet_at": context.clock.now().isoformat()}
    eintrag.extra = aktualisiert

    if firmware is not None:
        # **Der Grund, warum es diesen Weg gibt** (WP-209, Befund 1): über MQTT schreibt
        # der `status`-Pfad die Version fort, der HTTPS-Weg hatte keinen. Ein Node in
        # Form B lieferte Messwerte und stand dabei auf „Firmware noch nicht gemeldet" —
        # und ohne Version gibt es keinen Versionsvergleich, also kein OTA.
        eintrag.firmware_version = firmware
    await mark_node_seen(
        session, node_id=node_id, jetzt=context.clock.now(), ip_address=_absender(request)
    )
    await session.commit()
    return HeartbeatAngenommen(node_id=node_id, status=eintrag.status.value)


# ── Hilfen ──────────────────────────────────────────────────────────────────────


def _node_or_401(node: str | None) -> str:
    """Die Node-Id oder 401 — **hier gibt es kein „dann eben ohne"**.

    `require_node` gibt `None` zurück, wenn ohne Token eingespeist wurde und
    `MOTHERPLANT_REQUIRE_NODE_TOKEN` das erlaubt. Für Messwerte im Heimnetz ist das eine
    bewusste Bequemlichkeit; hier nicht: der ganze Endpunkt entscheidet anhand des Nodes,
    welche Kamera und welcher Grow gemeint sind. Ohne Node gibt es nichts zu entscheiden.
    """
    if node is None:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            f"Dieser Weg verlangt immer ein Node-Token: Header {HEADER} setzen. "
            "Ein Token erzeugt POST /api/v1/nodes/{node_id}/token.",
            headers={"WWW-Authenticate": HEADER},
        )
    return node


def _pruefe_zeitpunkt(captured_at: datetime, *, jetzt: datetime) -> datetime:
    """Prüft `captured_at` auf Plausibilität und gibt ihn zeitzonenbehaftet zurück.

    **Ohne Zeitzone gilt UTC.** Ein naiver Zeitstempel ist eine Angabe ohne Bezug; ihn als
    Ortszeit der Cloud zu lesen hiesse, dass dasselbe Bild je nach Standort des Servers zu
    einer anderen Stunde in der Timeline steht. Die Edge-Runtime schickt eine Zone mit —
    diese Zeile ist die Regel für alles, was es nicht tut.

    Verworfen wird nur, was nicht sein kann: eine Aufnahme aus der Zukunft und eine, deren
    Datum nach einem Uhrverlust auf 1970 steht. Alles dazwischen ist Nachholen.
    """
    moment = captured_at if captured_at.tzinfo is not None else captured_at.replace(tzinfo=UTC)
    if moment > jetzt + ZUKUNFT_TOLERANZ:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"captured_at liegt in der Zukunft ({moment.isoformat()}). Die Uhr des Node "
            "geht falsch — ein Bild von morgen steht in der Timeline vor allen echten "
            "Aufnahmen.",
        )
    if moment < jetzt - VERGANGENHEIT_GRENZE:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"captured_at liegt mehr als {VERGANGENHEIT_GRENZE.days} Tage zurück "
            f"({moment.isoformat()}). Das ist keine nachgeholte Aufnahme mehr, sondern "
            "eine Uhr ohne gesetztes Datum.",
        )
    return moment


def _pruefe_summe(sha256: str | None, data: bytes) -> None:
    """Vergleicht die gemeldete Prüfsumme mit den empfangenen Bytes (§14.1).

    **Der Node bildet sie über die Datei in seiner Warteschlange.** Stimmt sie hier nicht,
    ist entweder unterwegs etwas verlorengegangen oder die gepufferte Datei ist beschädigt
    — und der zweite Fall behebt sich durch Wiederholen nie, weil dieselben Bytes dieselbe
    Summe ergeben. Darum 422 (endgültig) und nicht 503: eine Aufnahme, die nie ankommen
    kann, soll am Node als Fehler stehen und nicht ewig in der Schlange kreisen.

    Fehlt die Angabe, wird nichts geprüft. Das Feld ist freiwillig, und ein Absender, der
    keine Summe schickt, behauptet auch keine.
    """
    if not sha256:
        return
    tatsaechlich = hashlib.sha256(data).hexdigest()
    if tatsaechlich != sha256.strip().lower():
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Die Prüfsumme passt nicht zu den empfangenen Bytes: gemeldet "
            f"{sha256[:16]}…, empfangen {tatsaechlich[:16]}….",
        )


class KameraEinstellungen(BaseModel):
    """Was die Anlage ueber eine Kamera bestimmt (§9.4, WP-233).

    **Nur was die Anlage weiss, nicht was das Geraet weiss.** Aufloesung, Geraetekennung
    und Warmlaufbilder bleiben in der oertlichen Datei des Nodes: sie haengen an der
    Kamera, die dort steckt, und niemand in der Oberflaeche kann sie richtiger wissen.
    Was hier steht, ist die fachliche Entscheidung — wann aufgenommen wird, wie das Bild
    eingestellt sein soll, und ob gerade ein Testfoto ansteht.
    """

    model_config = ConfigDict(from_attributes=True)

    enabled: bool
    interval_minutes: int | None
    night_skip_enabled: bool
    night_start: time | None
    night_end: time | None
    controls: dict[str, int]
    controls_night: dict[str, int]
    capture_requested_at: datetime | None
    """Wann zuletzt ein Testfoto angefordert wurde, oder `null`.

    Der Node vergleicht mit dem Stand, den er zuletzt erledigt hat. Er meldet **nicht**
    zurueck, dass er fertig ist — der Beleg ist das Bild, das kurz darauf eintrifft.
    """

    stream_requested_until: datetime | None = None
    """Bis wann jemand die Live-Ansicht sehen will, oder `null` (WP-261, ADR-0030).

    **Additiv**, wie `formats` in `HeartbeatIn`: ein Node, der dieses Feld nicht kennt,
    ignoriert es einfach und liefert nie Live-Bilder — kein Fehler, nur keine
    Live-Ansicht. Solange dieser Zeitpunkt in der Zukunft liegt, pusht der Node bei
    jedem Durchgang ein Einzelbild an `POST .../stream-frame`; er merkt sich dazu
    nichts, sondern vergleicht bei jedem Durchgang neu gegen seine Uhr.
    """

    ptz_command: dict[str, Any] | None = None
    """Der zuletzt angeforderte Schwenk/Neige/Zoom-Befehl, oder `null` (WP-548).

    **Additiv**, wie `stream_requested_until`: ein Node ohne PTZ-Unterstützung
    ignoriert das Feld. Der Node vergleicht `ptz_command_requested_at` gegen seinen
    zuletzt ausgeführten Stand (lokal, wie beim Takt in `fernkonfig`) — hier steht nur
    der letzte Wunsch, keine Warteschlange.
    """

    ptz_command_requested_at: datetime | None = None
    """Wann `ptz_command` zuletzt gesetzt wurde, oder `null` (WP-548)."""


@router.get(
    "/cameras/{camera_id}/config",
    response_model=KameraEinstellungen,
    summary="Einstellungen einer Kamera abrufen (fuer den Edge Node)",
)
async def camera_config(camera_id: str, node: NodeDep, session: SessionDep) -> KameraEinstellungen:
    """Die Einstellungen, die der Edge Node anwenden soll.

    **Der Node fragt, die Anlage schickt nicht** (ADR-0029). Ein Pi hat keinen offenen
    Port (§20, §24); jede Verbindung geht von ihm aus. Das ist keine Einschraenkung,
    sondern die Eigenschaft, die ihn hinter jedem Router ohne Portfreigabe betreibbar
    macht.

    Dieselbe Pruefkette wie beim Bild-Ingest und in derselben Reihenfolge: Token → Node,
    Kamera existiert, Kamera gehoert **diesem** Node. Die Einstellungen einer fremden
    Kamera zu lesen ist harmloser als sie zu bespielen, aber es waere trotzdem eine
    Auskunft ueber eine fremde Anlage.

    **Auch eine stillgelegte Kamera antwortet**, statt mit 403 abzuweisen: der Node soll
    `enabled: false` sehen und aufhoeren aufzunehmen. Wuerde die Antwort verweigert,
    behielte er seinen letzten Stand und nimmt weiter auf — das Gegenteil dessen, was das
    Stilllegen bewirken soll.
    """
    node_id = _node_or_401(node)

    camera = await session.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Kamera '{camera_id}' ist unbekannt.")

    if camera.node_id is None or camera.node_id != node_id:
        log.warning(
            "Einstellungsabruf fuer fremde Kamera abgelehnt",
            extra={"kamera": camera_id, "node": node_id},
        )
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Die Kamera '{camera_id}' ist diesem Node nicht zugeordnet.",
        )

    return KameraEinstellungen.model_validate(camera)


# ── Live-Ansicht: der Weckruf (WP-450, ADR-0034) ────────────────────────────────

STREAM_WAIT_MAX_S = 25.0
"""Laengste Wartezeit einer einzelnen Anfrage. **Unter 30 s**, der Vorgabe des
Next.js-Rewrite (`proxyTimeout`, ADR-0031), durch den dieser Pfad laeuft: eine kurze,
regulaer beendete Antwort ist genau der Fall, den er kann."""

STREAM_WAIT_TAKT_S = 5.0
"""Nachpruefung waehrend des Wartens. Das Wecken selbst kommt ueber `StreamHub` (ohne
Datenbank); diese Pruefung faengt nur ab, was der Speicher nicht weiss — etwa ein
zweiter Backend-Prozess, der die Ansicht geoeffnet hat."""


class StreamWartenAntwort(BaseModel):
    stream_requested_until: datetime | None


@router.get(
    "/cameras/{camera_id}/stream-wait",
    response_model=StreamWartenAntwort,
    summary="Auf eine Live-Anfrage warten (fuer den Edge Node)",
)
async def stream_wait(
    camera_id: str,
    node: NodeDep,
    session: SessionDep,
    context: ContextDep,
    bekannt: datetime | None = None,
    wartezeit_s: Annotated[float, Query(alias="timeout")] = STREAM_WAIT_MAX_S,
) -> StreamWartenAntwort:
    """Antwortet, sobald sich `stream_requested_until` gegenueber `bekannt` aendert —
    oder nach `timeout` Sekunden mit dem unveraenderten Wert.

    **Der Node fragt, die Anlage schickt nicht** (ADR-0029): eine Anfrage, die etwas
    offen bleibt, ist der Weg zu einem Node ohne offenen Port, der ohne neue
    Abhaengigkeit und ohne gehaltene Verbindung auskommt. Ohne diesen Weg erfaehrt der
    Node erst beim Konfigurationsabruf (bis zu 60 s), dass jemand zusieht.

    Dieselbe Pruefkette wie `config`: Token → Node, Kamera existiert, Kamera gehoert
    diesem Node.
    """
    node_id = _node_or_401(node)
    camera = await session.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Kamera '{camera_id}' ist unbekannt.")
    if camera.node_id is None or camera.node_id != node_id:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Die Kamera '{camera_id}' ist diesem Node nicht zugeordnet.",
        )
    # **Die Datenbankverbindung sofort zurueckgeben.** Die Sitzung dieses Requests haelt
    # sonst — schon durch die Token-Pruefung — eine Verbindung aus dem Pool, solange die
    # Antwort wartet, also bis zu 25 s je Kamera. Der Pool hat nur `database_pool_size`
    # (Vorgabe 10): wenige wartende Kameras blockierten jeden anderen Zugriff.
    await session.rollback()

    if bekannt is not None and bekannt.tzinfo is None:
        bekannt = bekannt.replace(tzinfo=UTC)
    hub = context.stream_hub
    # Echte Zeit, nicht `context.clock`: gewartet wird auf eine Antwort im Netz, und eine
    # Testuhr, die nicht weiterlaeuft, liesse diese Schleife nie enden.
    schleife = asyncio.get_running_loop()
    ende = schleife.time() + max(0.0, min(wartezeit_s, STREAM_WAIT_MAX_S))
    while True:
        ereignis = hub.anfrage_ereignis(camera_id)  # vor dem Lesen, sonst geht ein Wecken verloren
        async with context.database.session_factory() as kurz:
            frisch = await kurz.get(Camera, camera_id)
            wert = frisch.stream_requested_until if frisch is not None else None
        if wert is not None and wert.tzinfo is None:
            wert = wert.replace(tzinfo=UTC)
        rest = ende - schleife.time()
        if wert != bekannt or rest <= 0:
            return StreamWartenAntwort(stream_requested_until=wert)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(ereignis.wait(), timeout=min(STREAM_WAIT_TAKT_S, rest))


# ── Live-Ansicht: ein Einzelbild pushen (WP-261, ADR-0030) ──────────────────────────


@router.post(
    "/cameras/{camera_id}/stream-frame",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Ein Bild fuer die Live-Ansicht entgegennehmen",
)
async def ingest_stream_frame(
    camera_id: str,
    request: Request,
    node: NodeDep,
    context: ContextDep,
    session: SessionDep,
    store: ImageStoreDep,
    image: Annotated[UploadFile, File(description="JPEG, ein einzelnes Live-Bild")],
) -> Response:
    """Nimmt ein einzelnes Bild fuer die Live-Ansicht entgegen — **legt es nicht ab**.

    **Dieselbe Pruefkette wie beim Bild-Ingest** (Token → Node, Kamera existiert, Kamera
    gehoert diesem Node) — ein Live-Bild ist keine Ausnahme von §16, nur weil es nicht
    dauerhaft gespeichert wird. Anders als dort **kein** `capture_id`, kein
    `captured_at`, keine Prüfsumme: ein Live-Frame hat keine Historie, mit der er
    abgeglichen werden müsste, und die naechste Sekunde ueberschreibt ihn ohnehin.

    Antwortet **204 ohne Rumpf**, auch wenn gerade niemand zusieht — der Node soll
    weiterhin bei jedem Durchgang senden, solange `stream_requested_until` in der
    Zukunft liegt; ob wirklich ein Browser offen ist, geht ihn nichts an (dasselbe
    Prinzip wie beim Heartbeat: der Absender kennt nur seinen eigenen Zustand).
    """
    node_id = _node_or_401(node)
    context.image_ingest_throttle.check(node_id, 1)

    camera = await session.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Kamera '{camera_id}' ist unbekannt.")
    if camera.node_id is None or camera.node_id != node_id:
        log.warning(
            "Live-Bild fuer fremde Kamera abgelehnt",
            extra={"kamera": camera_id, "node": node_id},
        )
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f"Die Kamera '{camera_id}' ist diesem Node nicht zugeordnet.",
        )

    data = await image.read()
    try:
        store.check_size(data)
        probe_format(data)
    except ImageTooLargeError as error:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, str(error)) from error
    except ImageRejectedError as error:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(error)) from error

    await context.stream_hub.veroeffentlichen(camera_id, data)
    await mark_node_seen(
        session, node_id=node_id, jetzt=context.clock.now(), ip_address=_absender(request)
    )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _quittung(image: Image, *, duplicate: bool) -> BildAngenommen:
    return BildAngenommen(
        image_id=image.id,
        capture_id=image.capture_id or "",
        duplicate=duplicate,
        grow_id=image.grow_id,
    )


def _absender(request: Request) -> str | None:
    """Die Adresse des Nodes — nur zur Anzeige, nie als Berechtigung.

    Dieselbe Überlegung wie in `api/v1/measurements.py`: `X-Real-IP` setzt unser eigenes
    nginx und überschreibt damit, was ein Client mitschickt; `X-Forwarded-For` wird
    angehängt und ist deshalb vorbelegbar.
    """
    echt = request.headers.get("X-Real-IP")
    if echt:
        return echt[:45]
    return request.client.host[:45] if request.client is not None else None
