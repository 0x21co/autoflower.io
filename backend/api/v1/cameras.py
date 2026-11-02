"""Kamera-Endpunkte (Spec §26, §44).

Kameras werden **angelegt**, anders als Nodes: sie melden sich nicht selbst an. Wie eine
Kamera technisch erreicht wird, steht ausschliesslich in `driver_type` und
`driver_config` (ADR-0003) — hier steht kein gerätespezifischer Code.

Warum eine eigene Endpunktgruppe und nicht `/devices`: eine Kamera ist eine **Quelle,
kein Aktor**. Die Begründung steht in `media/camera.py`; kurz: sie hat nichts zu
schalten, und sie durch das Actuation Gateway zu ziehen (ADR-0004) belastet den
sicherheitskritischsten Pfad des Projekts mit etwas, das keine Wirkung auf die Anlage
hat.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import AsyncIterator
from datetime import datetime, time, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from api.deps import ContextDep, ImageStoreDep, SessionDep
from api.history_guard import count_rows, refuse_if_history
from api.references import require_grow_zone_node
from core.logging import get_logger
from devices.models import Node
from media.capture import capture, last_capture
from media.models import Camera, Image, ImageKind
from media.storage import ImageRejectedError, probe_format
from media.stream import StreamHub

log = get_logger(__name__)

router = APIRouter(prefix="/cameras", tags=["cameras"])


def pruefe_nachtruhe(
    aktiv: bool | None,
    beginn: time | None,
    ende: time | None,
    referenzstunde: int | None,
) -> None:
    """Eine Nachtruhe muss vollständig, eindeutig und widerspruchsfrei sein (WP-105).

    Drei Fälle, und jeder ist in der Praxis schon passiert:

    * **Eingeschaltet ohne Zeiten** wäre ein Schalter ohne Wirkung. Die Datenbank
      verweigert es ebenfalls (`camera_night_window_complete`); hier steht der Satz, den
      ein Mensch liest.
    * **Beginn gleich Ende** heisst „nie" oder „immer" — beides geraten. Dieselbe
      Überlegung wie beim Lichtplan (`automation/lighting.py`).
    * **Referenzstunde in der Nachtruhe:** dann entstünde nie ein Referenzbild, und das
      merkt man erst nach Tagen an einer Lücke im Vergleich. Lieber jetzt eine klare
      Absage als später eine stille.
    """
    if not aktiv:
        return
    if beginn is None or ende is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Für die Nachtruhe fehlen Beginn und Ende — ohne Zeiten hätte der Schalter "
            "keine Wirkung.",
        )
    if beginn == ende:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Beginn und Ende der Nachtruhe sind gleich — das hiesse den ganzen Tag oder "
            "gar nicht, und beides wäre geraten.",
        )
    if referenzstunde is None:
        return

    referenz = time(referenzstunde)
    drin = beginn <= referenz < ende if beginn < ende else referenz >= beginn or referenz < ende
    if drin:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Die Referenzstunde {referenzstunde}:00 liegt in der Nachtruhe "
            f"({beginn:%H:%M}–{ende:%H:%M}) — dann entstünde nie ein Referenzbild.",
        )


class CameraIn(BaseModel):
    """Eine Kamera anlegen (Spec §26)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$")
    """Sprechende ID wie bei Geräten, z. B. `cam-canopy` (Spec §10)."""

    name: str = Field(min_length=1, max_length=120)
    grow_id: str | None = None
    zone_id: str | None = None
    node_id: str | None = None
    driver_type: str = "simulation"
    driver_config: dict[str, Any] = Field(default_factory=dict)
    interval_minutes: int | None = Field(default=None, gt=0)
    reference_hour: int | None = Field(default=None, ge=0, le=23)
    enabled: bool = True

    night_skip_enabled: bool = False
    """In der Nachtruhe nicht aufnehmen (WP-105).

    Getrennt von den Zeiten, damit man die Nachtruhe aussetzen kann, ohne sie neu
    eintippen zu müssen.
    """

    night_start: time | None = None
    """Beginn der Nachtruhe in Ortszeit, einschliesslich — z. B. `22:00`."""

    night_end: time | None = None
    """Ende der Nachtruhe in Ortszeit, ausschliesslich — z. B. `06:00`.

    Kleiner als `night_start` heisst: das Fenster geht über Mitternacht. Das ist der
    Normalfall, nicht die Ausnahme.
    """

    @model_validator(mode="after")
    def _nachtruhe_ist_vollstaendig(self) -> CameraIn:
        pruefe_nachtruhe(
            self.night_skip_enabled, self.night_start, self.night_end, self.reference_hour
        )
        return self


class CameraUpdate(BaseModel):
    """Änderung an einer Kamera. Nicht mitgesendet heisst unverändert."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    grow_id: str | None = None
    zone_id: str | None = None
    node_id: str | None = None
    driver_type: str | None = None
    driver_config: dict[str, Any] | None = None
    interval_minutes: int | None = Field(default=None, gt=0)
    reference_hour: int | None = Field(default=None, ge=0, le=23)
    enabled: bool | None = None

    night_skip_enabled: bool | None = None
    night_start: time | None = None
    night_end: time | None = None


class CameraOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    grow_id: str | None
    zone_id: str | None
    node_id: str | None
    driver_type: str
    driver_config: dict[str, Any]
    interval_minutes: int | None
    reference_hour: int | None
    enabled: bool
    night_skip_enabled: bool
    night_start: time | None
    night_end: time | None
    last_error: str | None
    last_error_at: datetime | None

    ptz_capable: bool
    """Ob sich diese Kamera schwenken/neigen/zoomen laesst (WP-548).

    **Eigenschaft des Treibers** (`CameraPlugin.ptz`), nicht der Zeile — die
    Oberflaeche zeigt PTZ-Bedienelemente nur, wenn dieses Feld `true` ist, ohne
    `driver_type` zu kennen.
    """

    image_count: int
    last_capture_at: datetime | None
    last_image_id: str | None
    """Die letzte Aufnahme.

    **Abgeleitet, nicht gespeichert** — die Bildtabelle ist die Wahrheit (ADR-0009). Ein
    Feld an der Kamera stimmte nach dem Löschen eines Bildes nicht mehr.

    In der Oberfläche ist das der Beweis, dass die Kamera arbeitet: eine Kameraliste ohne
    Bild sagt nur, dass jemand etwas eingetragen hat.
    """


@router.get("/drivers", summary="Kameratreiber auflisten")
async def list_drivers(context: ContextDep) -> dict[str, Any]:
    """Welche Kameratreiber verfügbar sind und was sie an Konfiguration erwarten.

    Fehler beim Laden werden **mitgeliefert**, nicht verschwiegen: ein Treiber, der sich
    nicht laden liess, ist der wahrscheinlichste Grund dafür, dass eine Kamera fehlt.
    """
    # Das Manifest wird hier von Hand abgebildet und nicht `describe()` durchgereicht:
    # der Plugin-Kern nennt das Feld `key` (er kennt keine Treiber), dieser Endpunkt und
    # `GET /devices/drivers` nennen es seit je `driver_type`. Die Oberfläche benutzt
    # **eine** Form für beide — sie hier umzubenennen wäre eine Änderung an einer
    # öffentlichen Antwort für einen internen Namen.
    return {
        "drivers": [
            {
                "driver_type": plugin.driver_type,
                "version": plugin.version,
                "description": plugin.description,
                "config_schema": plugin.config_schema,
                "remote": plugin.remote,
                "ptz": plugin.ptz,
            }
            for plugin in context.cameras.plugins()
        ],
        "errors": [
            {"source": failure.source, "error": failure.error}
            for failure in context.cameras.errors()
        ],
    }


class AvailableCamera(BaseModel):
    """Eine gefundene, noch nicht eingerichtete Kamera (WP-091)."""

    driver_type: str
    name: str
    config: dict[str, Any]
    usable: bool
    note: str | None
    already_configured: bool
    """Ob schon eine Kamera mit demselben Gerät angelegt ist — sonst legt man sie zweimal
    an und wundert sich, dass beide Aufnahmen scheitern (eine UVC-Kamera erlaubt meist
    nur einen Nutzer gleichzeitig)."""


class AvailableOut(BaseModel):
    cameras: list[AvailableCamera]
    hint: str | None
    """Warum wohl nichts gefunden wurde. **Der Satz, der hier gefehlt hat** — eine leere
    Liste sah aus wie „keine Kamera angeschlossen", während die Kamera am Rechner hing
    und nur der Container sie nicht sah."""


@router.get("/available", response_model=AvailableOut, summary="Angeschlossene Kameras suchen")
async def list_available(session: SessionDep, context: ContextDep) -> AvailableOut:
    """Sucht Kameras, die an dieser Anlage hängen, aber noch nicht eingerichtet sind.

    **Damit niemand einen Gerätepfad erraten muss.** Vorher stand in der Oberfläche ein
    Textfeld mit dem Beispiel `/dev/video0`; wer die Kamera in einen anderen Port
    steckte, hatte danach einen Eintrag, der auf nichts zeigte.

    Vorgeschlagen wird nicht ein Pfad, sondern die **Kennung** der Kamera (Hersteller,
    Modell, Seriennummer, Knoten). Der Pfad dazu wird bei jeder Aufnahme neu gesucht und
    übersteht damit einen Portwechsel (`drivers/camera_v4l2.py:discover`).

    Ein Treiber ohne Suchfunktion wird übersprungen, nicht als Fehler gemeldet: die
    Simulation hat nichts zu finden, und eine IP-Kamera bräuchte einen Netzscan.
    """
    # Verglichen wird ueber die **Kennung** der Kamera, nicht ueber einen Geraetepfad:
    # der wechselt mit dem USB-Port, die Kennung nicht. `device` bleibt als Notausstieg
    # fuer Anlagen, die einen festen Pfad erzwingen.
    belegt = {
        str(wert)
        for row in (await session.scalars(select(Camera))).all()
        for schluessel in ("camera", "device")
        if (wert := dict(row.driver_config).get(schluessel))
    }

    gefunden: list[AvailableCamera] = []
    for plugin in context.cameras.plugins():
        if plugin.discover is None:
            continue
        try:
            treffer = await plugin.discover()
        except Exception as error:  # noqa: BLE001 - ein Treiber darf die Suche nicht kippen
            log.warning(
                "Kamerasuche fehlgeschlagen",
                extra={"treiber": plugin.driver_type, "fehler": str(error)},
            )
            continue
        gefunden.extend(
            AvailableCamera(
                driver_type=item.driver_type,
                name=item.name,
                config=item.config,
                usable=item.usable,
                note=item.note,
                already_configured=any(
                    str(item.config.get(schluessel)) in belegt
                    for schluessel in ("camera", "device")
                    if item.config.get(schluessel)
                ),
            )
            for item in treffer
        )

    hint: str | None = None
    if not gefunden:
        from drivers.camera_v4l2 import diagnose

        hint = diagnose()

    return AvailableOut(cameras=gefunden, hint=hint)


@router.get("", response_model=list[CameraOut], summary="Kameras auflisten")
async def list_cameras(
    session: SessionDep,
    context: ContextDep,
    grow_id: str | None = Query(default=None),
) -> list[CameraOut]:
    query = select(Camera).order_by(Camera.id)
    if grow_id is not None:
        query = query.where(Camera.grow_id == grow_id)
    cameras = list((await session.scalars(query)).all())
    return [await _out(session, camera, context) for camera in cameras]


@router.post(
    "", response_model=CameraOut, status_code=status.HTTP_201_CREATED, summary="Kamera anlegen"
)
async def create_camera(payload: CameraIn, session: SessionDep, context: ContextDep) -> CameraOut:
    """Legt eine Kamera an.

    Der Treiber wird **beim Anlegen geprüft**, nicht erst bei der ersten Aufnahme: eine
    Kamera mit einem Treiber, den es nicht gibt, sieht in der Liste vollständig aus und
    liefert nie ein Bild. Das ist genau die Art Fehler, die man erst Tage später merkt.
    """
    if await session.get(Camera, payload.id) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Eine Kamera mit der ID '{payload.id}' gibt es schon.",
        )
    await require_grow_zone_node(
        session, grow_id=payload.grow_id, zone_id=payload.zone_id, node_id=payload.node_id
    )
    _require_driver(context, payload.driver_type)

    camera = Camera(**payload.model_dump())
    session.add(camera)
    await session.commit()
    log.info("Kamera angelegt", extra={"kamera": camera.id, "treiber": camera.driver_type})
    return await _out(session, camera, context)


@router.get("/{camera_id}", response_model=CameraOut, summary="Kamera ansehen")
async def get_camera(camera_id: str, session: SessionDep, context: ContextDep) -> CameraOut:
    return await _out(session, await _require_camera(session, camera_id), context)


@router.patch("/{camera_id}", response_model=CameraOut, summary="Kamera aendern")
async def update_camera(
    camera_id: str, payload: CameraUpdate, session: SessionDep, context: ContextDep
) -> CameraOut:
    """Ändert eine Kamera.

    `interval_minutes` und `reference_hour` lassen sich hier **nicht auf `NULL`
    zurücksetzen**: `null` ist von „nicht mitgesendet" nicht zu unterscheiden, und ein
    Formular, das ein leeres Feld schickt, würde sonst still die Intervallaufnahme
    abschalten. Zum Abschalten gibt es `DELETE /cameras/{id}/schedule`.
    """
    camera = await _require_camera(session, camera_id)
    changes = payload.model_dump(exclude_unset=True)
    await require_grow_zone_node(
        session,
        grow_id=changes.get("grow_id"),
        zone_id=changes.get("zone_id"),
        node_id=changes.get("node_id"),
    )
    if "driver_type" in changes and changes["driver_type"] is not None:
        _require_driver(context, str(changes["driver_type"]))

    for key, value in changes.items():
        if value is None and key in {
            "interval_minutes",
            "reference_hour",
            # Dieselbe Regel für die Nachtruhe: die Zeiten bleiben stehen, wenn sie nicht
            # mitkommen. Aussetzen geht über `night_skip_enabled = false`, und dann muss
            # sie beim nächsten Einschalten niemand neu eintippen (WP-105).
            "night_start",
            "night_end",
            "night_skip_enabled",
        }:
            continue
        setattr(camera, key, value)

    # **Gegen den Zustand danach geprüft, nicht gegen die Änderung.** Wer nur die
    # Referenzstunde verschiebt, kann sie damit in eine bestehende Nachtruhe schieben —
    # die Änderung für sich sieht harmlos aus, das Ergebnis ist es nicht.
    pruefe_nachtruhe(
        camera.night_skip_enabled, camera.night_start, camera.night_end, camera.reference_hour
    )
    await session.commit()
    return await _out(session, camera, context)


@router.delete("/{camera_id}/schedule", response_model=CameraOut, summary="Zeitplan abschalten")
async def clear_schedule(
    camera_id: str,
    session: SessionDep,
    context: ContextDep,
    interval: bool = Query(default=True),
    reference: bool = Query(default=True),
) -> CameraOut:
    """Schaltet Intervallaufnahme und/oder Referenzbild ab.

    Ein eigener Endpunkt, weil `PATCH` mit `null` nicht von „nicht mitgesendet" zu
    unterscheiden ist. Abschalten ist eine Absicht und soll wie eine aussehen.
    """
    camera = await _require_camera(session, camera_id)
    if interval:
        camera.interval_minutes = None
    if reference:
        camera.reference_hour = None
    await session.commit()
    return await _out(session, camera, context)


@router.post("/{camera_id}/capture", response_model=CameraOut, summary="Jetzt aufnehmen")
async def capture_now(
    camera_id: str,
    session: SessionDep,
    context: ContextDep,
    store: ImageStoreDep,
    kind: ImageKind = Query(default=ImageKind.MANUAL),
) -> CameraOut:
    """Nimmt sofort ein Bild auf (Spec §26: „manuelle Aufnahme").

    Antwortet mit der Kamera, nicht mit dem Bild — und **auch dann mit 200, wenn die
    Aufnahme scheitert**. Der Grund steht dann in `last_error`, und das ist die
    Information, um die es geht: eine Kamera, die kein Bild liefert, ist ein Zustand der
    Anlage und kein Fehler des Aufrufs. Dieselbe Haltung wie beim Ingest und beim
    Profil-Anwenden.

    Eine stillgelegte Kamera nimmt auch hier nicht auf: `enabled = false` heisst
    abgeschaltet, nicht „ausser auf Zuruf".
    """
    camera = await _require_camera(session, camera_id)
    if not camera.enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Die Kamera '{camera.name}' ist stillgelegt. Zum Aufnehmen erst wieder "
                f"einschalten."
            ),
        )

    # **Eine Kamera an einem anderen Rechner laesst sich nicht ausloesen, nur anfordern**
    # (WP-233, ADR-0029). Der Zeitstempel ist die ganze Anforderung; der Node holt ihn
    # beim naechsten Abruf und nimmt auf. Derselbe Knopf, derselbe Endpunkt — der
    # Unterschied steht im Treiber, nicht in der Oberflaeche.
    if context.cameras.require(camera.driver_type).remote:
        camera.capture_requested_at = context.clock.now()
        await session.commit()
        return await _out(session, camera, context)

    result = await capture(
        session,
        camera=camera,
        registry=context.cameras,
        store=store,
        clock=context.clock,
        kind=kind,
        zone=context.settings.zone,
    )
    await session.commit()
    if result.skipped:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=result.skipped)
    return await _out(session, camera, context)


# ── PTZ: Schwenken/Neigen/Zoomen (WP-548) ───────────────────────────────────────


class PtzIn(BaseModel):
    """Ein PTZ-Befehl. Mindestens ein Feld muss gesetzt sein.

    **Keine Positionsangabe, nur Richtung/Geschwindigkeit oder ein Preset.** VISCA ist
    ein Richtungsprotokoll („fahre nach links, bis `stop` kommt"), keine
    Koordinatenangabe — ein Winkelfeld hier wäre eine Zusage, die der Treiber nicht
    einlösen kann.
    """

    model_config = ConfigDict(extra="forbid")

    pan: str | None = Field(default=None, pattern=r"^(left|right|stop)$")
    tilt: str | None = Field(default=None, pattern=r"^(up|down|stop)$")
    zoom: str | None = Field(default=None, pattern=r"^(in|out|stop)$")
    speed: int = Field(default=5, ge=1, le=24)
    preset: int | None = Field(default=None, ge=0, le=254)

    @model_validator(mode="after")
    def _mindestens_ein_befehl(self) -> PtzIn:
        if self.preset is None and self.pan is None and self.tilt is None and self.zoom is None:
            raise ValueError(
                "Mindestens eines von pan/tilt/zoom/preset muss gesetzt sein — ein leerer "
                "Befehl hätte keine Wirkung."
            )
        return self


@router.post("/{camera_id}/ptz", response_model=CameraOut, summary="Kamera schwenken/zoomen")
async def ptz(
    camera_id: str, payload: PtzIn, session: SessionDep, context: ContextDep
) -> CameraOut:
    """Fordert eine PTZ-Bewegung an.

    **Nur eine Anforderung, keine Ausführung von hier aus** — dieselbe Haltung wie bei
    `capture_now` für eine entfernte Kamera: der Edge Node hat keinen eingehenden Port
    (§20) und holt den Befehl beim nächsten Abruf ab
    (`GET /api/v1/ingest/cameras/{id}/config`). **Nur der letzte Befehl zählt**, keine
    Warteschlange — ein gehaltener Joystick überschreibt den vorherigen mit Absicht.

    Kein Fall für das Actuation Gateway (ADR-0004): eine PTZ-Bewegung wirkt auf die
    Kamera, nicht auf Klima oder Pflanze (Entscheidung WP-548).
    """
    camera = await _require_camera(session, camera_id)
    if not context.cameras.require(camera.driver_type).ptz:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Die Kamera '{camera.name}' lässt sich nicht schwenken/neigen/zoomen.",
        )
    if not camera.enabled:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Die Kamera '{camera.name}' ist stillgelegt.",
        )
    camera.ptz_command = payload.model_dump(exclude_none=True)
    camera.ptz_command_requested_at = context.clock.now()
    await session.commit()
    return await _out(session, camera, context)


# ── Live-Ansicht: rollierende Einzelbilder, kein Video (WP-261, ADR-0030) ───────

STREAM_WINDOW = timedelta(seconds=90)
"""Wie lange ein entfernter Edge Node nach einer Anfrage weiter Bilder schickt, ohne
dass sich die Anlage erneut meldet. Wird alle `STREAM_REFRESH_S` Sekunden aufgefrischt,
solange die Live-Ansicht offen bleibt — laeuft das Fenster ab, ohne dass jemand zusieht
(Browser-Tab geschlossen, Verbindung abgerissen), kehrt der Node von selbst in seinen
normalen Abrufsrhythmus zurueck, statt beliebig lange weiterzusenden."""


STREAM_REFRESH_S = 20.0
"""Abstand zwischen zwei Auffrischungen von `stream_requested_until`, waehrend jemand
zusieht. Deutlich kuerzer als `STREAM_WINDOW`, damit ein einzelner verpasster Abruf des
Node (ADR-0029: hoechstens alle 60s) das Fenster nicht ablaufen laesst."""

STREAM_LOCAL_INTERVAL_S = 3.0
"""Abstand zweier Standbilder fuer eine Kamera **am Hub** (kein Edge Node dazwischen).

**Keine gehaltene Verbindung zum Geraet** — jedes Bild oeffnet und schliesst den
Treiber neu, genau wie eine einzelne Aufnahme (`media/capture.py`). Das kostet
Aufnahmezeit gegenueber einer Dauerverbindung, ist aber dieselbe Entscheidung, die dort
schon galt: eine USB-Kamera mit offener Dauerverbindung ist der Zustand, der irgendwann
haengt.
"""

STREAM_BOUNDARY = "motherplant-live"


async def _lokale_aufnahmeschleife(context: Any, hub: StreamHub, camera: Camera) -> None:
    """Erzeugt die Bilder der Live-Ansicht einer Kamera am Hub selbst (WP-261).

    Laeuft, solange `hub.betrachter(camera.id)` mindestens einen Betrachter zaehlt, und
    wird sonst von `StreamHub.abbestellen` abgebrochen. Eine gescheiterte Einzelaufnahme
    beendet die Live-Ansicht nicht — dieselbe Haltung wie bei jeder anderen Aufnahme
    (§21 sinngemaess: ein abgezogenes Kabel ist ein Zustand, kein Absturz).
    """
    while hub.betrachter(camera.id) > 0:
        try:
            driver = context.cameras.create(
                camera.driver_type, camera.id, dict(camera.driver_config), context.clock
            )
            try:
                await driver.connect()
                frame = await driver.capture()
            finally:
                await driver.disconnect()
        except Exception as error:  # noqa: BLE001 - eine gescheiterte Aufnahme beendet die Live-Ansicht nicht
            log.warning(
                "Live-Ansicht: Aufnahme gescheitert",
                extra={"kamera": camera.id, "fehler": str(error)},
            )
        else:
            await hub.veroeffentlichen(camera.id, frame.data)
        await asyncio.sleep(STREAM_LOCAL_INTERVAL_S)


@router.get("/{camera_id}/stream", summary="Live-Ansicht (rollierende Einzelbilder)")
async def stream(
    camera_id: str, request: Request, session: SessionDep, context: ContextDep
) -> StreamingResponse:
    """Eine fortlaufende Live-Ansicht dieser Kamera — als `multipart/x-mixed-replace`.

    **Kein Video, ein rollierendes Einzelbild.** Die Begruendung steht in ADR-0030;
    kurz: ein Edge Node ist ein einschleifiger, blockierender Dienst mit einem
    Abrufstakt von Sekunden (ADR-0029), keine dauerhafte Video-Verbindung. Beide Wege —
    Kamera am Hub und an einem Pi — verhalten sich deshalb absichtlich gleich: ein Bild
    alle paar Sekunden, ausgeliefert als `<img>`-taugliches `multipart/x-mixed-replace`,
    ohne dass die Oberflaeche eigenen Abspielcode braucht.

    **Kein Bild wird abgelegt.** Anders als `POST .../capture` landet hier nichts in der
    Bildtabelle — eine Live-Ansicht ist kein Dokument (§26), sie zeigt nur, was gerade
    ist.

    Fuer eine Kamera an einem Edge Node setzt das Oeffnen `Camera.stream_requested_until`
    auf eine kurze Zukunft und frischt sie auf, solange die Antwort offen bleibt — der
    Node liest das beim naechsten Abruf (hoechstens eine Minute, ADR-0029) und beginnt,
    Bilder zu pushen (`POST /ingest/cameras/{id}/stream-frame`). Fuer eine Kamera am Hub
    startet stattdessen sofort eine eigene Aufnahmeschleife im Prozess.
    """
    camera = await _require_camera(session, camera_id)
    if not camera.enabled:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Die Kamera '{camera.name}' ist stillgelegt. Zum Ansehen erst wieder " f"einschalten.",
        )

    remote = context.cameras.require(camera.driver_type).remote
    if remote:
        camera.stream_requested_until = context.clock.now() + STREAM_WINDOW
        await session.commit()
        context.stream_hub.anfrage_melden(camera.id)

    hub = context.stream_hub
    if remote:
        abonnenten_id, warteschlange = await hub.abonnieren(camera.id)
    else:
        abonnenten_id, warteschlange = await hub.abonnieren_mit_lokalem_lauf(
            camera.id, lambda: _lokale_aufnahmeschleife(context, hub, camera)
        )

    async def bilder() -> AsyncIterator[bytes]:
        letzte_auffrischung = context.clock.now()
        try:
            while True:
                if await request.is_disconnected():
                    return
                try:
                    frame: bytes | None = await asyncio.wait_for(
                        warteschlange.get(), timeout=STREAM_REFRESH_S
                    )
                except TimeoutError:
                    frame = None

                if remote:
                    jetzt = context.clock.now()
                    if jetzt - letzte_auffrischung >= timedelta(seconds=STREAM_REFRESH_S):
                        letzte_auffrischung = jetzt
                        # **Eine eigene, kurzlebige Sitzung.** Die per Dependency
                        # gereichte `session` gehoert dem Request-Zyklus, der laengst
                        # beendet ist, sobald diese Antwort noch Bytes schickt.
                        async with context.database.session_factory() as frische_sitzung:
                            frische_kamera = await frische_sitzung.get(Camera, camera.id)
                            if frische_kamera is not None:
                                frische_kamera.stream_requested_until = jetzt + STREAM_WINDOW
                                await frische_sitzung.commit()
                        hub.anfrage_melden(camera.id)

                if frame is not None:
                    # **Am Inhalt geprueft, nicht geraten** (§2, `media/storage.py`). Ein
                    # Live-Frame traegt keinen eigenen Formatstempel — anders als bei
                    # `Image` gibt es keine Ablage, an der `probe_format` schon gelaufen
                    # waere. Nur die Simulation liefert hier PNG; jede echte Kamera
                    # liefert MJPG/JPEG.
                    try:
                        format_ = probe_format(frame).image_format.value
                    except ImageRejectedError:
                        continue
                    yield (
                        (
                            f"--{STREAM_BOUNDARY}\r\n"
                            f"Content-Type: image/{format_}\r\n"
                            f"Content-Length: {len(frame)}\r\n\r\n"
                        ).encode()
                        + frame
                        + b"\r\n"
                    )
        finally:
            uebrig = await hub.abbestellen(camera.id, abonnenten_id)
            log.debug(
                "Live-Ansicht beendet",
                extra={"kamera": camera.id, "verbleibende_betrachter": uebrig},
            )

    return StreamingResponse(
        bilder(), media_type=f"multipart/x-mixed-replace; boundary={STREAM_BOUNDARY}"
    )


# ── Bildeinstellungen (WP-115) ──────────────────────────────────────────────────


class ControlOut(BaseModel):
    """Eine Steuerung, wie die Kamera sie meldet."""

    name: str
    type: str
    label: str
    min: int | None = None
    max: int | None = None
    step: int | None = None
    default: int | None = None
    value: int | None = None
    inactive: bool = False
    automatic: bool = False
    options: list[dict[str, Any]] = Field(default_factory=list)


class ControlsOut(BaseModel):
    """Was sich an dieser Kamera einstellen lässt, und was eingestellt ist."""

    supported: bool
    controls: list[ControlOut] = Field(default_factory=list)
    saved: dict[str, int] = Field(default_factory=dict)
    saved_night: dict[str, int] = Field(default_factory=dict)
    detail: str = ""

    remote: bool = False
    """Die Kamera haengt an einem anderen Rechner (WP-233).

    **Der Unterschied zu `supported: false` ist der Grund, warum es dieses Feld gibt.**
    Beide Faelle liefern keine Regler, aber sie bedeuten Gegenteiliges: eine Kamera ohne
    Steuerungen hat nichts einzustellen, eine entfernte hat welche — die Anlage kann sie
    nur nicht **abfragen**, weil das Geraet an einem Pi haengt (§20: kein offener Port).

    Die Oberflaeche bietet darum ein freies Feld statt einer Absage. Die Werte gehen an
    denselben Endpunkt und erreichen den Node ueber `GET /ingest/cameras/{id}/config`.
    """


class ControlsIn(BaseModel):
    """Zu speichernde Einstellungen. `night=true` schreibt den Nachtsatz."""

    controls: dict[str, int]
    night: bool = False


class PreviewOut(BaseModel):
    """Ein Probebild mit seiner gemessenen Güte."""

    image: str
    """Das Bild als data-URI — es wird **nicht abgelegt**.

    Ein Probebild ist Werkzeug, kein Dokument: es beim Einstellen in die Bildersammlung
    zu schreiben würde den Timelapse mit zwanzig Fehlversuchen durchsetzen, und genau
    die will beim Vergleich zweier Tage niemand sehen (§26).
    """

    brightness: float
    clipped: float
    crushed: float
    sharpness: float
    usable: bool
    summary: str


class TuneOut(BaseModel):
    """Ergebnis des automatischen Einmessens."""

    controls: dict[str, int]
    tried: int
    summary: str
    preview: PreviewOut | None = None


CONTROLS_STALE_AFTER = timedelta(hours=6)
"""Wie alt eine über den Heartbeat gemeldete Steuerungsliste höchstens sein darf (WP-234).

Ein Heartbeat kommt alle paar Minuten (WP-210); sechs Stunden sind grosszügig gegen
einen einzelnen verpassten Zyklus und trotzdem kurz genug, dass niemand Regler für eine
Kamera sieht, die seit Stunden vom Netz ist — dieselbe Sorge wie bei
`Node.heartbeat_timeout_s`, nur mit einer anderen Frist: online/offline entscheidet
Sekunden, eine Steuerungsliste veraltet langsamer, weil sie sich selten ändert."""


async def _reported_edge_controls(
    session: SessionDep, camera: Camera, *, now: datetime
) -> tuple[list[dict[str, Any]], str | None]:
    """Zuletzt über den Heartbeat gemeldete Steuerungen des Node dieser Kamera (WP-234).

    `plugin.controls()` kann eine entfernte Kamera nicht selbst befragen (kein offener
    Port, WP-233) — die Werte kommen stattdessen aus `Node.extra["edge"]["controls"]`,
    wo `POST /ingest/nodes/{id}/heartbeat` sie ablegt. Gibt `([], None)` zurück, wenn nie
    gemeldet, und `([], Hinweistext)`, wenn die letzte Meldung zu alt ist — beides
    unterscheidbar von „hat wirklich nichts zum Einstellen".
    """
    if camera.node_id is None:
        return [], None
    node = await session.get(Node, camera.node_id)
    if node is None:
        return [], None
    edge = (node.extra or {}).get("edge") or {}
    controls = edge.get("controls")
    gemeldet_at_roh = edge.get("gemeldet_at")
    if not controls or not gemeldet_at_roh:
        return [], None
    gemeldet_at = datetime.fromisoformat(gemeldet_at_roh)
    alter = now - gemeldet_at
    if alter > CONTROLS_STALE_AFTER:
        tage = alter.days
        wie_lange = (
            f"{tage} Tag(en)" if tage >= 1 else f"{int(alter.total_seconds() // 3600)} Stunden"
        )
        return [], (
            f"Zuletzt gemeldet vor {wie_lange} — das ist zu lange her, um die Regler "
            "zuverlässig anzuzeigen."
        )
    return list(controls), None


async def _controls_of(
    context: Any, session: SessionDep, camera: Camera, *, now: datetime
) -> tuple[list[dict[str, Any]], str | None]:
    """Steuerungen einer Kamera — lokal befragt oder zuletzt vom Node gemeldet.

    Gibt zusätzlich einen Hinweistext zurück (z. B. bei veralteter Meldung), den der
    Aufrufer in `ControlsOut.detail` weiterreichen kann.
    """
    plugin = context.cameras.require(camera.driver_type)
    if plugin.controls is not None:
        gemeldet: list[dict[str, Any]] = await plugin.controls(dict(camera.driver_config))
        if gemeldet:
            return gemeldet, None
    if plugin.remote:
        return await _reported_edge_controls(session, camera, now=now)
    return [], None


@router.get(
    "/{camera_id}/controls", response_model=ControlsOut, summary="Bildeinstellungen abfragen"
)
async def camera_controls(camera_id: str, session: SessionDep, context: ContextDep) -> ControlsOut:
    """Welche Bildeinstellungen diese Kamera kennt — **von ihr erfragt** (WP-115).

    Die Oberfläche baut ihr Formular daraus und kennt selbst keine einzige
    Kamera-Eigenschaft. Dasselbe Muster wie beim Kanalformular in WP-111: was das Gerät
    meldet, erscheint; was es nicht meldet, gibt es nicht. Eine feste Liste wäre auf
    genau einem Kameramodell richtig — Wertebereiche und Ausstattung unterscheiden sich
    erheblich.
    """
    camera = await _require_camera(session, camera_id)
    try:
        gemeldet, hinweis = await _controls_of(context, session, camera, now=context.clock.now())
    except Exception as error:  # noqa: BLE001
        log.warning(
            "Kameraeinstellungen nicht lesbar",
            extra={"kamera": camera.id, "fehler": str(error)},
        )
        return ControlsOut(
            supported=False,
            detail="Die Kamera antwortet gerade nicht. Steckt sie noch am Rechner?",
        )

    if not gemeldet:
        # **Entfernt ist nicht dasselbe wie „bietet nichts"** (WP-233). Eine Kamera am
        # Edge Node hat sehr wohl Fokus und Belichtung — nur kann niemand von hier aus
        # danach fragen, solange der Node noch nichts über den Heartbeat gemeldet hat
        # oder die letzte Meldung zu alt ist (WP-234, `hinweis`). Die Absage waere hier
        # eine Falschaussage.
        if context.cameras.require(camera.driver_type).remote:
            return ControlsOut(
                supported=False,
                remote=True,
                detail=hinweis
                or (
                    "Diese Kamera haengt an einem Edge Node. Ihre Einstellungen lassen "
                    "sich von hier setzen, aber nicht abfragen — der Node holt sie beim "
                    "naechsten Abruf (hoechstens eine Minute) und wendet sie an."
                ),
                saved={str(k): int(v) for k, v in (camera.controls or {}).items()},
                saved_night={str(k): int(v) for k, v in (camera.controls_night or {}).items()},
            )
        return ControlsOut(
            supported=False,
            detail="Diese Kamera bietet nichts zum Einstellen an.",
            saved={str(k): int(v) for k, v in (camera.controls or {}).items()},
            saved_night={str(k): int(v) for k, v in (camera.controls_night or {}).items()},
        )

    return ControlsOut(
        supported=True,
        controls=[ControlOut(**eintrag) for eintrag in gemeldet],
        # **`remote` bleibt wahr, auch mit Reglern.** Es beschreibt, wo die Kamera
        # haengt, nicht ob die Anlage etwas darüber weiss (WP-234) — die Oberfläche
        # zeigt trotzdem die echten Regler, weil `supported` das entscheidet.
        remote=context.cameras.require(camera.driver_type).remote,
        saved={str(k): int(v) for k, v in (camera.controls or {}).items()},
        saved_night={str(k): int(v) for k, v in (camera.controls_night or {}).items()},
    )


@router.put(
    "/{camera_id}/controls", response_model=CameraOut, summary="Bildeinstellungen speichern"
)
async def save_controls(
    camera_id: str, payload: ControlsIn, session: SessionDep, context: ContextDep
) -> CameraOut:
    """Speichert einen Satz Einstellungen — für Tag oder für Nacht.

    **Ein Wert ausserhalb des gemeldeten Bereichs wird abgewiesen, nicht stillschweigend
    gesetzt** (WP-234). Für eine Steuerung ohne bekannte Grenzen (z. B. nie gemeldet, oder
    ein Optionsfeld statt eines Bereichs) wird nichts geprüft — dieselbe Zurückhaltung wie
    beim Rest der Anlage: fehlendes Wissen ist kein Freibrief zum Raten, aber auch kein
    Grund, einen sonst gültigen Wert abzulehnen.
    """
    camera = await _require_camera(session, camera_id)
    werte = {str(name): int(wert) for name, wert in payload.controls.items()}

    gemeldet, _hinweis = await _controls_of(context, session, camera, now=context.clock.now())
    grenzen = {eintrag["name"]: eintrag for eintrag in gemeldet}
    for name, wert in werte.items():
        eintrag = grenzen.get(name)
        if eintrag is None:
            continue
        minimum, maximum = eintrag.get("min"), eintrag.get("max")
        if minimum is not None and wert < minimum:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"'{name}' ist zu klein: {wert}, erlaubt sind mindestens {minimum}.",
            )
        if maximum is not None and wert > maximum:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"'{name}' ist zu gross: {wert}, erlaubt sind höchstens {maximum}.",
            )

    if payload.night:
        camera.controls_night = werte
    else:
        camera.controls = werte
    await session.commit()
    return await _out(session, camera, context)


async def _probe(context: Any, camera: Camera, controls: dict[str, int]) -> PreviewOut:
    """Nimmt **ohne Ablegen** ein Bild mit den übergebenen Einstellungen auf und misst es."""
    from media.quality import messen

    config = dict(camera.driver_config)
    if controls:
        config["controls"] = controls
    driver = context.cameras.create(camera.driver_type, camera.id, config, context.clock)
    try:
        await driver.connect()
        frame = await driver.capture()
    finally:
        await driver.disconnect()

    guete = messen(frame.data)
    return PreviewOut(
        image="data:image/jpeg;base64," + base64.b64encode(frame.data).decode("ascii"),
        brightness=guete.helligkeit,
        clipped=guete.ausgebrannt,
        crushed=guete.abgesoffen,
        sharpness=guete.schaerfe,
        usable=guete.brauchbar,
        summary=guete.beschreiben(),
    )


@router.post("/{camera_id}/preview", response_model=PreviewOut, summary="Probebild")
async def preview(
    camera_id: str, payload: ControlsIn, session: SessionDep, context: ContextDep
) -> PreviewOut:
    """Ein Probebild mit den übergebenen Einstellungen, ohne es abzulegen.

    **Sofortwirkung ist der Kern der Bedienbarkeit.** Ohne sie wäre jede Einstellung
    Raten: man schiebt einen Regler, speichert, wartet auf die nächste Intervallaufnahme
    und sieht das Ergebnis eine Viertelstunde später — für einen Laien unzumutbar, und
    für jeden anderen mühsam.
    """
    camera = await _require_camera(session, camera_id)
    try:
        return await _probe(context, camera, payload.controls)
    except Exception as error:
        log.warning("Probebild gescheitert", extra={"kamera": camera.id, "fehler": str(error)})
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Von dieser Kamera kam gerade kein Bild. Steckt sie noch am Rechner?",
        ) from error


@router.post("/{camera_id}/tune", response_model=TuneOut, summary="Belichtung einmessen")
async def tune(
    camera_id: str, session: SessionDep, context: ContextDep, night: bool = Query(default=False)
) -> TuneOut:
    """Sucht die beste Belichtung selbst — **der eigentliche Wert für den Kunden**.

    Wer vom Growing keine Ahnung hat, weiss auch nicht, wie ein richtig belichtetes Blatt
    aussieht. Ein Formular mit Schiebereglern hilft ihm nicht; ein Knopf, der es
    ausprobiert, schon.

    **Wie es arbeitet:** Belichtungsautomatik und Autofokus aus, dann eine Reihe von
    Aufnahmen über den Belichtungsbereich, jede gemessen (ausgebrannte Fläche, abgesoffene
    Fläche, mittlere Helligkeit, Schärfe), und die beste gewinnt. Die Stufen sind
    **geometrisch verteilt**, nicht gleichmässig: Belichtung wirkt multiplikativ, und
    zwischen 3 und 100 liegen mehr sichtbare Unterschiede als zwischen 1900 und 2000.

    Gespeichert wird nichts — das Ergebnis geht an die Oberfläche zurück, wo der Benutzer
    es ansieht und übernimmt oder verwirft. Ein Knopf, der ungefragt die Einstellung
    ändert, mit der die Anlage gerade aufnimmt, wäre ein Ärgernis.
    """
    from media.quality import bewerten, messen

    camera = await _require_camera(session, camera_id)
    controls, _hinweis = await _controls_of(context, session, camera, now=context.clock.now())
    gemeldet = {eintrag["name"]: eintrag for eintrag in controls}
    belichtung = gemeldet.get("exposure_time_absolute")
    if belichtung is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Diese Kamera lässt die Belichtung nicht von Hand einstellen.",
        )

    basis: dict[str, int] = {}
    # Automatik zuerst abschalten — sonst nimmt die Kamera keinen der Werte an, und die
    # ganze Reihe bestünde aus demselben Bild.
    if "auto_exposure" in gemeldet:
        handbetrieb = [
            option["value"]
            for option in gemeldet["auto_exposure"].get("options", [])
            if "manuell" in str(option.get("label", "")).lower()
            or "manual" in str(option.get("label", "")).lower()
        ]
        basis["auto_exposure"] = handbetrieb[0] if handbetrieb else 1
    if "focus_automatic_continuous" in gemeldet:
        # Autofokus aus: auf gleichförmigem, im Luftzug bewegtem Blattwerk findet er
        # keinen Anker und macht die Schärfemessung von Bild zu Bild unvergleichbar.
        basis["focus_automatic_continuous"] = 0

    unten = max(1, int(belichtung.get("min") or 1))
    oben = max(unten + 1, int(belichtung.get("max") or 1000))
    stufen = sorted({int(round(unten * (oben / unten) ** (i / 7))) for i in range(8)})

    bester: dict[str, int] = {}
    beste_punkte = float("-inf")
    beste_guete = None
    versucht = 0
    for wert in stufen:
        kandidat = {**basis, "exposure_time_absolute": wert}
        try:
            driver = context.cameras.create(
                camera.driver_type,
                camera.id,
                {**camera.driver_config, "controls": kandidat},
                context.clock,
            )
            await driver.connect()
            try:
                frame = await driver.capture()
            finally:
                await driver.disconnect()
            guete = messen(frame.data)
        except Exception as error:  # noqa: BLE001
            log.warning(
                "Einmessen: eine Stufe scheiterte",
                extra={"kamera": camera.id, "wert": wert, "fehler": str(error)},
            )
            continue

        versucht += 1
        punkte = bewerten(guete)
        if punkte > beste_punkte:
            beste_punkte, bester, beste_guete = punkte, kandidat, guete

    if not bester:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Von dieser Kamera kam während des Einmessens kein Bild.",
        )

    del night  # Der Satz wird beim Speichern gewaehlt, nicht beim Messen.
    vorschau = None
    try:
        vorschau = await _probe(context, camera, bester)
    except Exception:  # noqa: BLE001
        log.warning("Einmessen: Vorschau gescheitert", extra={"kamera": camera.id})

    zustand = beste_guete.beschreiben() if beste_guete is not None else ""
    return TuneOut(
        controls=bester,
        tried=versucht,
        summary=f"{versucht} Aufnahmen verglichen. {zustand}",
        preview=vorschau,
    )


@router.delete(
    "/{camera_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Kamera entfernen",
)
async def delete_camera(
    camera_id: str, session: SessionDep, force: bool = Query(default=False)
) -> Response:
    """Entfernt eine Kamera.

    Ihre **Bilder bleiben** (`image.camera_id` ist `SET NULL`) — sie sind Historie (§41)
    und hängen nicht daran, dass das Gerät noch existiert. Die Prüfung aus WP-043
    nennt trotzdem die Zahl: wer eine Kamera mit 400 Aufnahmen entfernt, verliert die
    Zuordnung, und das soll er wissen, bevor es passiert.
    """
    camera = await _require_camera(session, camera_id)
    await refuse_if_history(
        session,
        force=force,
        what="Kamera",
        identifier=camera.name,
        counts={
            "Aufnahmen (bleiben, verlieren aber die Zuordnung)": await count_rows(
                session, Image, camera_id=camera_id
            )
        },
        instead=(
            "Ohne Verlust der Zuordnung: die Kamera stilllegen — sie nimmt dann nicht " "mehr auf."
        ),
    )
    await session.delete(camera)
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ── Hilfen ──────────────────────────────────────────────────────────────────────


async def _require_camera(session: SessionDep, camera_id: str) -> Camera:
    camera = await session.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Kamera unbekannt")
    return camera


def _require_driver(context: ContextDep, driver_type: str) -> None:
    if driver_type not in context.cameras.available():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Kameratreiber '{driver_type}' ist nicht verfügbar. "
                f"Vorhanden: {', '.join(context.cameras.available()) or 'keiner'}."
            ),
        )


async def _out(session: SessionDep, camera: Camera, context: ContextDep) -> CameraOut:
    """Baut die Antwort und leitet die Angaben zur letzten Aufnahme ab."""
    count = await count_rows(session, Image, camera_id=camera.id)
    when = await last_capture(session, camera.id)
    newest = None
    if when is not None:
        newest = await session.scalar(
            select(Image.id)
            .where(Image.camera_id == camera.id)
            .order_by(Image.captured_at.desc())
            .limit(1)
        )
    return CameraOut(
        **{field: getattr(camera, field) for field in CameraOut.model_fields if field in _COLUMNS},
        ptz_capable=context.cameras.require(camera.driver_type).ptz,
        image_count=count,
        last_capture_at=when,
        last_image_id=newest,
    )


_COLUMNS = frozenset(
    {
        "id",
        "name",
        "grow_id",
        "zone_id",
        "node_id",
        "driver_type",
        "driver_config",
        "interval_minutes",
        "reference_hour",
        "enabled",
        "night_skip_enabled",
        "night_start",
        "night_end",
        "last_error",
        "last_error_at",
    }
)
