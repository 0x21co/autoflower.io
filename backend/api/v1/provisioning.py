"""Einen ESP32 am Kabel in Betrieb nehmen (WP-166b2, ADR-0024, Spec §2, §49, §77).

**Der Hub flasht, nicht der Browser.** Das Board kommt per USB an den Hub, die Oberfläche
stösst den Vorgang an. Web Serial schied an zwei Punkten aus: es verlangt einen Secure
Context (die Anlage läuft in der Vorgabe unter `http://`, ADR-0017), und es hätte die
Broker-Zugangsdaten aus der API herausgezwungen (§58). Beides steht in ADR-0024.

Der Ablauf, den diese Endpunkte tragen:

1. `GET /provisioning/boards` — was hängt am Hub? Chip und MAC, **nie ein Gerätepfad**.
2. `POST .../flash` — das Factory-Image des passenden Releases schreiben.
3. `POST .../provision` — die Konfiguration über das Zeilenprotokoll aus WP-166a setzen,
   den Node über seine MAC vorablegen, neu starten.
4. `GET .../output` — mitlesen, was das Board sagt.
5. Und dann: **warten, bis er sich beim Hub meldet.** Erst das ist die Bestätigung
   (`Node.commissioning`), nicht was auf der seriellen Leitung stand.

**Was der Hub von sich aus beisteuert, ist der eigentliche Gewinn.** Den öffentlichen
Signierschlüssel dieser Anlage und die Broker-Zugangsdaten muss so niemand abschreiben — und
gerade der Schlüssel ist der Wert, den man vergisst, bis Monate später ein Node als Einziger
kein Update annimmt (WP-166a.2).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from api.deps import ContextDep, SessionDep, require_admin
from core.config import NodeTransport
from core.errors import DriverError
from core.firmware_signing import SigningKeyError, load_private_key, public_key_raw_point
from core.logging import get_logger
from devices.models import FirmwareRelease, Node
from devices.node_registry import upsert_node, vorhandene_kennung
from devices.node_setup import NodeSetup, SetupReport
from devices.provisioning import AttachedBoard, BoardAccess, FlashProgress

log = get_logger(__name__)

router = APIRouter(prefix="/provisioning", tags=["provisioning"])


def board_access(context: ContextDep) -> BoardAccess:
    """Der Treiber für diese Anlage — echt oder simuliert (Spec §49).

    **Der Import steht in der Funktion**, nicht oben: `drivers/` importiert `devices/`, und
    andersherum wäre es ein Kreis. Dasselbe Muster wie bei `drivers.camera_v4l2.diagnose`
    in `api/v1/cameras.py`.
    """
    if context.settings.is_simulation:
        from drivers import esp32_simulation

        return esp32_simulation.BOARD_ACCESS
    from drivers import esp32_serial

    return esp32_serial.BOARD_ACCESS


class BoardOut(BaseModel):
    key: str
    label: str
    chip: str | None
    mac: str | None
    target: str | None
    usable: bool
    note: str | None
    known_node_id: str | None = None
    """Der Node, der zu dieser MAC schon angelegt ist. **Damit niemand ein Board zweimal
    einrichtet** — und damit ein Board, das wieder ans Kabel kommt, als dasselbe erkennbar
    ist."""


class BoardsOut(BaseModel):
    boards: list[BoardOut]
    hint: str | None = None
    """Warum nichts gefunden wurde. „Nichts gefunden" ist die häufigste Antwort und die
    nutzloseste — dieselbe Rolle wie bei der Kamerasuche."""

    simulated: bool = False


class NodeTransportOut(BaseModel):
    """Was der Einrichtungsweg auf ein Board schreiben soll (WP-211)."""

    transport: str
    """`MQTT` oder `API` — der Schalter `MOTHERPLANT_NODE_TRANSPORT`."""

    settings: dict[str, str]
    """Die Schluessel-Wert-Paare fuer `SET`, ohne die geraetespezifischen.

    Der Aufrufer ergaenzt `node.id`, `node.grow`, `wifi.ssid` und `wifi.password` — die
    kennt nur er. Alles, was die **Anlage** ueber sich weiss, steht hier.
    """

    problem: str | None = None
    """Warum dieser Weg gerade nicht geht, im Wortlaut fuer den Benutzer.

    **Nicht ein Fehler, sondern ein Zustand.** Der Aufrufer soll ihn anzeigen und das
    Einrichten verweigern — eine halb beschriebene Konfiguration ist schlimmer als keine:
    der Node startet, findet niemanden und meldet nichts.
    """


@router.get(
    "/node-transport",
    response_model=NodeTransportOut,
    summary="Worueber ein neuer Node senden soll",
)
async def node_transport(request: Request, context: ContextDep) -> NodeTransportOut:
    """Die anlagenseitige Node-Konfiguration — **eine Stelle, zwei Aufrufer** (WP-211).

    Bis hierher stand sie in der Oberflaeche: `frontend/app/setup/node/page.tsx` schrieb
    `"api.host": window.location.hostname` fest hinein. Das war unter ADR-0026 richtig, weil
    es genau einen Weg gab — mit dem Schalter waeren es zwei Fassungen derselben Frage
    geworden, und die zweite ist die, die man beim Aendern vergisst.

    **Die Anlage weiss, wie sie erreichbar ist; der Browser weiss es nicht.** Er kennt nur
    die Adresse, unter der die Oberflaeche laeuft — in Form A ist das nicht der Broker, und
    hinter einem Reverse Proxy ist es auch nicht der API-Port.

    **Ein Geheimnis ist dabei** (`mqtt.password`), darum `admin` (dieselbe Schwelle wie das
    Einrichten selbst) — und darum steht es nicht in `/health`.
    """
    require_admin(request, "die Node-Konfiguration lesen")
    einstellungen: dict[str, str] = {}
    problem: str | None = None
    transport = context.settings.node_transport

    if transport is NodeTransport.MQTT:
        host = (context.settings.node_mqtt_host or "").strip()
        if not host:
            problem = (
                "Diese Anlage weiss nicht, unter welchem Namen ein Node ihren Broker "
                "erreicht (MOTHERPLANT_NODE_MQTT_HOST ist leer). Ohne ihn wuerde der Node "
                "mit einer Adresse aufgesetzt, die es nicht gibt. Setze den Namen, oder "
                "stelle MOTHERPLANT_NODE_TRANSPORT auf API."
            )
        else:
            einstellungen["mqtt.host"] = host
            einstellungen["mqtt.port"] = str(context.settings.node_mqtt_port)
            # **TLS, sobald der Port nicht 1883 ist.** Ueber eine oeffentliche Leitung ist
            # Klartext genau das, wovor `/health` seit WP-038c1 warnt; im Heimnetz an 1883
            # ist er die dokumentierte Vorgabe (ADR-0008, „eine Box, ein Heimnetz").
            einstellungen["mqtt.tls"] = (
                "false" if context.settings.node_mqtt_port == 1883 else "true"
            )
            if context.settings.mqtt_username:
                einstellungen["mqtt.user"] = context.settings.mqtt_username
            if context.settings.mqtt_password:
                einstellungen["mqtt.password"] = context.settings.mqtt_password
            elif context.settings.node_mqtt_port != 1883:
                problem = (
                    "Der Broker hat keine Zugangsdaten (MQTT_PASSWORD ist leer). Ueber eine "
                    "oeffentliche Leitung waere er damit fuer jeden offen. Setze "
                    "MQTT_PASSWORD, oder stelle MOTHERPLANT_NODE_TRANSPORT auf API."
                )
    else:
        # **Nur der Hostname, ohne Schema und ohne Pfad.** Die Firmware weist alles andere
        # ab (`core/node_config.cpp`), statt eine Adresse zu bauen, die richtig aussieht
        # und nie ankommt.
        host = (context.settings.node_mqtt_host or "").strip()
        einstellungen["api.host"] = host
        if not host:
            problem = (
                "Diese Anlage weiss nicht, unter welchem Namen ein Node sie erreicht "
                "(MOTHERPLANT_NODE_MQTT_HOST ist leer). Der Aufrufer kann den Namen der "
                "Oberflaeche einsetzen, wenn er derselbe ist."
            )

    # **Der Signierschluessel gehoert dazu** (WP-221). Er ist pro Anlage verschieden, ein
    # generisch gebautes Abbild kann ihn nicht mitbringen (ADR-0018), und ohne ihn nimmt der
    # Node **kein** OTA-Update dieser Anlage an. Das faellt erst Monate spaeter auf, wenn er
    # als Einziger auf einer alten Version steht — der Node sagt es beim Start
    # (`MissingConfig`), und genau diese Zeile liest ein Kunde nie.
    #
    # **Hier und nicht in der Oberflaeche:** derselbe Grund wie fuer den Transportweg. Was
    # die Anlage ueber sich weiss, sagt die Anlage. Der Weg ueber den Hub setzt ihn seit
    # WP-166a (`befehl_provision` weiter unten); im Browser fehlte er.
    #
    # **Fehlt der Schluessel, ist das kein `problem`.** Ein Node ohne ihn laeuft, misst und
    # liefert — er kann nur nicht aktualisiert werden. Das Einrichten daran zu hindern waere
    # unverhaeltnismaessig; der Node nennt es beim Start selbst.
    if context.settings.firmware_signing_key is not None:
        try:
            einstellungen["ota.public_key"] = public_key_raw_point(
                load_private_key(context.settings.firmware_signing_key)
            ).hex()
        except SigningKeyError as fehler:
            log.warning(
                "Signierschluessel nicht lesbar — der Node wird ohne eingerichtet",
                extra={"grund": str(fehler)},
            )

    return NodeTransportOut(transport=str(transport), settings=einstellungen, problem=problem)


@router.get("/boards", response_model=BoardsOut, summary="Angeschlossene Boards suchen")
async def list_boards(session: SessionDep, context: ContextDep) -> BoardsOut:
    zugriff = board_access(context)
    try:
        gefunden = await zugriff.discover()
    except DriverError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(error)
        ) from error

    bekannt = {
        node.mac_address: node.id
        for node in (await session.scalars(select(Node).where(Node.mac_address.is_not(None)))).all()
        if node.mac_address
    }
    boards = [
        BoardOut(
            key=board.key,
            label=board.label,
            chip=board.chip,
            mac=board.mac,
            target=board.target,
            usable=board.usable,
            note=board.note,
            known_node_id=bekannt.get(board.mac or ""),
        )
        for board in gefunden
    ]

    hint: str | None = None
    if not boards and not context.settings.is_simulation:
        from drivers.esp32_serial import diagnose

        hint = diagnose()
    return BoardsOut(boards=boards, hint=hint, simulated=context.settings.is_simulation)


async def _find_board(context: ContextDep, key: str) -> AttachedBoard:
    zugriff = board_access(context)
    for board in await zugriff.discover():
        if board.key == key:
            return board
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail=(
            f"Kein Board '{key}' am Hub. Kabel noch dran? Die Kennung gilt nur, solange das "
            "Board steckt — nach dem Umstecken ist es ein neues."
        ),
    )


class FlashRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_id: str


async def _release_for_board(
    session: SessionDep, board: AttachedBoard, release_id: str
) -> FirmwareRelease:
    """Das Release zu diesem Board — oder ein Fehler, der sagt, warum nicht.

    **Ein unpassendes Image wird verweigert, nicht geschrieben** (WP-166b.1a). Der Atom Lite
    und das NodeMCU tragen andere Peripherie; das falsche Image ergibt ein Board, das nicht
    startet oder still Unsinn misst — beides sieht nach defekter Hardware aus.
    """
    release = await session.get(FirmwareRelease, release_id)
    if release is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release unbekannt")
    if release.factory_binary is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Release {release.target} {release.version} hat kein Factory-Image und taugt "
                "damit nur fuer ein Update, nicht fuer ein leeres Board (WP-166b1)."
            ),
        )
    if board.target is not None and board.target != release.target:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Das Board ist ein '{board.target}', das Release ist fuer '{release.target}'. "
                "Ein unpassendes Image ergibt ein Board, das nicht startet oder still Unsinn "
                "misst — deshalb wird es nicht geschrieben."
            ),
        )
    return release


def _target_note(board: AttachedBoard, release: FirmwareRelease) -> str | None:
    """**Wo der Chip keine sichere Aussage zulässt, wird nicht geraten** — dann geht das
    Schreiben durch, und die Antwort sagt, dass nicht geprüft werden konnte."""
    if board.target is not None:
        return None
    return (
        "Das Board-Ziel liess sich nicht sicher bestimmen — es wurde nicht geprueft, ob "
        f"'{release.target}' dazu passt."
    )


class FlashOut(BaseModel):
    written_bytes: int
    target: str
    version: str
    note: str | None = None


@router.post("/boards/{key}/flash", response_model=FlashOut, summary="Factory-Image schreiben")
async def flash_board(
    key: str, request: Request, payload: FlashRequest, session: SessionDep, context: ContextDep
) -> FlashOut:
    """Schreibt das Factory-Image eines Releases ab Offset 0 auf ein leeres Board.

    **Ein unpassendes Image wird verweigert, nicht geschrieben** (WP-166b.1a). Der Atom Lite
    und das NodeMCU tragen andere Peripherie; das falsche Image ergibt ein Board, das nicht
    startet oder still Unsinn misst. Wo der Chip keine sichere Aussage über das Ziel zulässt,
    wird **nicht geraten** — dann geht es durch, und die Antwort sagt, dass nicht geprüft
    werden konnte.
    """
    require_admin(request, "ein Board flashen")
    board = await _find_board(context, key)
    if not board.usable:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Das Board '{key}' ist nicht ansprechbar: {board.note or 'kein Grund genannt'}",
        )

    release = await _release_for_board(session, board, payload.release_id)
    note = _target_note(board, release)
    assert release.factory_binary is not None  # `_release_for_board` hat es geprüft

    zugriff = board_access(context)
    try:
        await zugriff.write_factory_image(key, release.factory_binary)
    except DriverError as error:
        # **Der Fehler endet hier.** Wird während des Schreibens das Kabel gezogen, bekommt
        # esptool einen Fehler; er darf den Vorgang beenden, nicht das Backend
        # (WP-166-Spike).
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    log.info(
        "Board geflasht",
        extra={"board": key, "target": release.target, "version": release.version},
    )
    return FlashOut(
        written_bytes=len(release.factory_binary),
        target=release.target,
        version=release.version,
        note=note,
    )


@router.post(
    "/boards/{key}/flash/stream",
    summary="Factory-Image schreiben, mit Fortschritt",
    response_class=StreamingResponse,
)
async def flash_board_stream(
    key: str, request: Request, payload: FlashRequest, session: SessionDep, context: ContextDep
) -> StreamingResponse:
    """Dasselbe wie `/flash`, nur meldet es unterwegs, wie weit es ist.

    **Ein Fortschrittsbalken ist hier keine Zierde.** Das Schreiben dauert je nach Board und
    Baudrate eine halbe bis anderthalb Minuten. Ohne Rückmeldung sieht das aus wie ein
    hängender Vorgang, und der nächste Griff ist der zum USB-Stecker — mitten im Schreiben,
    mit einem halb beschriebenen Board als Ergebnis.

    Zeilenweise JSON (NDJSON) statt Server-Sent Events: der Empfänger ist kein
    `EventSource`, sondern ein `fetch`, das ohnehin Zeilen zerlegt. SSE brächte ein
    Rahmenformat mit, das hier niemand braucht.

    **Die Prüfungen laufen vor der ersten Zeile.** Ein unpassendes Image oder ein fehlendes
    Release wird mit einem gewöhnlichen HTTP-Fehler abgelehnt — ein Fehler, der erst im
    Datenstrom auftaucht, käme mit Status 200 und sähe für jeden Zwischenspeicher wie Erfolg
    aus.
    """
    require_admin(request, "ein Board flashen")
    board = await _find_board(context, key)
    release = await _release_for_board(session, board, payload.release_id)
    image = release.factory_binary
    assert image is not None  # `_release_for_board` hat es geprüft

    zugriff = board_access(context)
    ereignisse: asyncio.Queue[str] = asyncio.Queue()
    schleife = asyncio.get_running_loop()

    def melde(fortschritt: FlashProgress) -> None:
        # `on_progress` läuft im selben Task wie der Schreibvorgang; die Warteschlange ist
        # threadsicher genug für den Fall, dass ein Treiber es doch aus einem Thread ruft.
        schleife.call_soon_threadsafe(
            ereignisse.put_nowait, json.dumps({"percent": round(fortschritt.percent, 1)})
        )

    async def lauf() -> AsyncIterator[str]:
        aufgabe = asyncio.create_task(zugriff.write_factory_image(key, image, melde))
        try:
            while True:
                fertig, _ = await asyncio.wait(
                    {aufgabe, asyncio.ensure_future(ereignisse.get())},
                    return_when=asyncio.FIRST_COMPLETED,
                    timeout=1.0,
                )
                while not ereignisse.empty():
                    yield ereignisse.get_nowait() + "\n"
                if aufgabe in fertig or aufgabe.done():
                    break
                if not fertig:
                    # **Ein Lebenszeichen im Leerlauf.** Ohne es hält ein Reverse Proxy die
                    # Verbindung für tot und schliesst sie mitten im Schreibvorgang.
                    yield json.dumps({"tick": True}) + "\n"
            await aufgabe
        except DriverError as error:
            # **Der Fehler endet hier** (WP-166-Spike): ein gezogenes Kabel beendet den
            # Vorgang, nicht das Backend.
            yield json.dumps({"error": str(error)}) + "\n"
            return
        except asyncio.CancelledError:
            aufgabe.cancel()
            raise
        ergebnis = FlashOut(
            written_bytes=len(image),
            target=release.target,
            version=release.version,
            note=_target_note(board, release),
        )
        log.info(
            "Board geflasht (Datenstrom)",
            extra={"board": key, "target": release.target, "version": release.version},
        )
        yield json.dumps({"result": ergebnis.model_dump()}) + "\n"

    return StreamingResponse(lauf(), media_type="application/x-ndjson")


class ProvisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(min_length=1, max_length=60)
    """Die Kennung, unter der sich der Node meldet — zugleich der Primärschlüssel des
    Node-Eintrags. Zwei Nodes unter derselben ID veröffentlichen auf dieselben Topics und
    überschreiben sich gegenseitig, ohne Fehlermeldung."""

    name: str | None = None
    values: dict[str, str] = Field(default_factory=dict)
    """Zusätzliche oder überschreibende Schlüssel des Einrichtungsprotokolls (WP-166a).
    Was hier steht, gewinnt gegen die Vorgaben des Hubs."""

    include_hub_defaults: bool = True
    """Broker-Zugangsdaten und den Signierschlüssel dieser Anlage mitgeben. Ausschalten ist
    für den Fall gedacht, dass ein Node bewusst gegen einen anderen Hub laufen soll."""

    reboot: bool = True


class ProvisionOut(BaseModel):
    node_id: str
    mac: str | None
    saved: bool
    applied: dict[str, str]
    errors: list[str]
    missing: list[str]
    log: list[str]
    commissioning: str
    """`pending`, bis der Node sich beim Hub gemeldet hat. **Die serielle Ausgabe ist keine
    Bestätigung** — sie sagt nur, dass der Node den Befehl verstanden hat."""


def _hub_defaults(context: ContextDep) -> dict[str, str]:
    """Was der Hub über sich selbst weiss und ein Node wissen muss.

    **`mqtt.host` steht bewusst nicht darin.** Der Hub kennt seine eigene Adresse im LAN
    nicht verlässlich: in der Vorgabe heisst der Broker `mqtt` — ein Docker-Netzwerkname, den
    kein ESP32 auflösen kann. Ihn hier zu erraten hiesse, einen Node auszuliefern, der sich
    nie meldet und dabei richtig konfiguriert aussieht. Er muss mitgegeben werden.
    """
    werte: dict[str, str] = {}
    einstellungen = context.settings
    if einstellungen.mqtt_username:
        werte["mqtt.user"] = einstellungen.mqtt_username
    if einstellungen.mqtt_password:
        werte["mqtt.password"] = einstellungen.mqtt_password
    werte["mqtt.port"] = str(einstellungen.mqtt_port)
    # **TLS ausdruecklich mitschreiben, nicht der Firmware ueberlassen.** Ein Board, das vorher
    # mit TLS (Port 8883) eingerichtet war, behaelt `mqtt.tls=true` — und schickt dann an
    # Port 1883 einen TLS-Handshake, den der Broker als „protocol error" abweist. Dasselbe
    # Muster wie im Browser-Weg (`node_transport`): ab Port != 1883 TLS, sonst Klartext.
    werte["mqtt.tls"] = "false" if einstellungen.mqtt_port == 1883 else "true"

    if einstellungen.firmware_signing_key is not None:
        try:
            schluessel = load_private_key(einstellungen.firmware_signing_key)
        except SigningKeyError:
            log.warning("Signierschluessel unlesbar — der Node bekommt keinen mit")
        else:
            # **Der Wert, den man vergisst.** Ohne ihn nimmt der Node kein OTA-Update dieser
            # Anlage an, und das fällt erst Monate später auf (WP-166a.2).
            werte["ota.public_key"] = public_key_raw_point(schluessel).hex()
    return werte


@router.post("/boards/{key}/provision", response_model=ProvisionOut, summary="Node einrichten")
async def provision_board(
    key: str,
    request: Request,
    payload: ProvisionRequest,
    session: SessionDep,
    context: ContextDep,
) -> ProvisionOut:
    """Schreibt die Konfiguration über die serielle Leitung und legt den Node an.

    **Der Node wird über seine MAC angelegt, nicht über seinen Namen.** Die MAC steht vor der
    Einrichtung fest; alles andere ist eine Absicht, die noch scheitern kann. Kommt dasselbe
    Board später wieder ans Kabel, ist es daran wiederzuerkennen.

    **Angekommen ist der Node damit noch nicht.** `commissioning` bleibt `pending`, bis er
    sich über MQTT meldet — die serielle Ausgabe sagt nur, dass er den Befehl verstanden hat.
    """
    require_admin(request, "einen Node einrichten")
    board = await _find_board(context, key)

    # **Ein Board, das der Hub schon kennt, behaelt seine Id** (WP-177).
    #
    # Gesucht wird ueber die MAC — sie ist die Eigenschaft des Geraets, alles andere ist eine
    # Absicht. Findet sich dabei ein Eintrag mit einer *anderen* Id, gewinnt die vorhandene.
    # An ihr haengen Messwerte, Aktoren und die MQTT-Topics; sie zu wechseln, waehrend der
    # Node bereits unter ihr redet, ergaebe zwei Wahrheiten. Am 2026-09-05 am Kabel genau so
    # beobachtet: die Firmware nahm die neue Id an, die Datenbank behielt die alte, und die
    # Antwort meldete Erfolg.
    #
    # **Umbenennen ist damit kein Teil des Einrichtens.** Wer wirklich eine neue Id will,
    # entfernt den Node zuerst (WP-168) — dann ist es ein neues Geraet, und das ist ehrlicher
    # als eine Id, die sich unter laufenden Messreihen aendert (vgl. UX-026 bei Grows).
    bekannt = await vorhandene_kennung(session, board.mac)
    node_id = bekannt if bekannt is not None else payload.node_id
    id_beibehalten = bekannt is not None and bekannt != payload.node_id

    werte: dict[str, str] = {}
    if payload.include_hub_defaults:
        werte.update(_hub_defaults(context))
    werte["node.id"] = node_id
    werte.update(payload.values)
    # Auch ein `values`-Eintrag darf die Id nicht umbiegen — sonst waere die Regel oben eine
    # Empfehlung und keine.
    werte["node.id"] = node_id

    if not werte.get("mqtt.host"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "mqtt.host fehlt. Der Hub kennt seine eigene Adresse im LAN nicht "
                "verlaesslich — in der Vorgabe heisst der Broker 'mqtt', und das kann kein "
                "ESP32 aufloesen. Ohne diesen Wert bekaeme der Node eine Konfiguration, die "
                "richtig aussieht und nie ankommt."
            ),
        )

    zugriff = board_access(context)
    try:
        async with zugriff.console(key) as konsole:
            setup = NodeSetup(konsole)
            report: SetupReport = await setup.apply(werte)
            mac = board.mac
            if report.saved and payload.reboot:
                # Der Neustart ist zugleich die Probe: der Banner nennt die MAC, und dass sie
                # dieselbe ist, belegt, dass die Konfiguration auf **diesem** Board gelandet
                # ist. Bei mehreren angesteckten Boards ist das keine Selbstverständlichkeit.
                gemeldet = await setup.reboot_and_read_mac()
                if gemeldet is not None:
                    mac = gemeldet
    except DriverError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error

    node = await _upsert_node(
        session,
        payload,
        mac,
        context.clock.now(),
        saved=report.saved,
        node_id=node_id,
        # **Das Build-Ziel des Boards an den Node** (WP-209). Es ist hier bekannt und wird
        # ein paar Zeilen weiter oben sogar gegen das Release geprueft — gespeichert wurde
        # es nie, und darum blieb `Node.kind` auf `esp32` stehen, waehrend Releases ihr
        # echtes Ziel trugen. Kein Release passte je zu einem Node.
        kind=board.target,
    )
    if id_beibehalten:
        report.errors.append(
            f"Dieses Board ist dem Hub schon als '{node_id}' bekannt (MAC {mac}). Es behaelt "
            f"diese Kennung; '{payload.node_id}' wurde nicht geschrieben. Wer wirklich eine "
            "neue Kennung will, entfernt den Node zuerst — an der alten haengen Messwerte, "
            "Aktoren und die MQTT-Topics."
        )
    await session.commit()

    log.info(
        "Node eingerichtet",
        extra={
            "node": payload.node_id,
            "mac": mac,
            "gespeichert": report.saved,
            "fehler": len(report.errors),
        },
    )
    return ProvisionOut(
        node_id=node.id,
        mac=mac,
        saved=report.saved,
        applied=report.applied,
        errors=report.errors,
        missing=report.missing,
        log=report.log_lines,
        commissioning=node.commissioning,
    )


async def _upsert_node(
    session: SessionDep,
    payload: ProvisionRequest,
    mac: str | None,
    jetzt: datetime,
    *,
    saved: bool,
    node_id: str | None = None,
    kind: str | None = None,
) -> Node:
    """Duenne Huelle um `devices.node_registry.upsert_node`.

    **Die Regel gehoert nicht hierher.** Seit ADR-0026 legt auch der Browser-Weg Nodes an,
    und der kommt ohne serielle Leitung an — zwei Wege duerfen nicht zwei Vorstellungen
    davon haben, wann zwei Boards dasselbe Geraet sind.
    """
    return await upsert_node(
        session,
        node_id=node_id or payload.node_id,
        name=payload.name,
        mac=mac,
        jetzt=jetzt,
        provisioned=saved,
        kind=kind,
    )


class ConsoleOut(BaseModel):
    lines: list[str]


@router.get("/boards/{key}/output", response_model=ConsoleOut, summary="Serielle Ausgabe mitlesen")
async def read_output(
    key: str,
    request: Request,
    context: ContextDep,
    seconds: Annotated[float, Query(ge=0.1, le=30.0)] = 3.0,
) -> ConsoleOut:
    """Liest mit, was das Board gerade sagt.

    **Die Sofortkontrolle, die jede Anleitung ersetzt** (WP-166c): solange das Kabel noch am
    Hub hängt, laufen die Messwerte im selben Fenster mit. Ein falsch gestecktes Kabel fällt
    dort auf und nicht drei Tage später im Zelt.

    Bewusst kein Datenstrom, sondern ein begrenztes Fenster: eine offene Verbindung je
    Betrachter würde den Port belegen, und ein belegter Port sieht beim nächsten Vorgang aus
    wie ein Board, das nicht antwortet.

    **Admin, wie die Nachbar-Endpunkte in dieser Datei** (WP-504): `_hub_defaults()` schreibt
    `mqtt.password` und den Firmware-Signierschlüssel im Klartext über genau diese serielle
    Leitung — `flash`/`provision`/`node-transport` verlangen deshalb ausdrücklich `admin`
    (siehe deren Kommentare), dieser Endpunkt liest dieselbe Leitung mit, hatte aber gar
    keine Prüfung und war damit mit blossem Leserecht erreichbar.
    """
    require_admin(request, "die serielle Ausgabe eines Boards mitzulesen")
    zugriff = board_access(context)
    zeilen: list[str] = []
    try:
        async with zugriff.console(key) as konsole:
            ende = asyncio.get_running_loop().time() + seconds
            while asyncio.get_running_loop().time() < ende:
                zeile = await konsole.read_line(0.5)
                if zeile is None:
                    continue
                zeilen.append(zeile)
                if len(zeilen) >= 500:
                    break
    except DriverError as error:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(error)) from error
    return ConsoleOut(lines=zeilen)
