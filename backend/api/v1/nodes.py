"""Node-Endpunkte (Spec §6, §44).

Nodes werden nicht angelegt, sondern entdeckt: sobald ein Node sein Meta-Topic
veröffentlicht, trägt `devices/telemetry.py` ihn ein. Deshalb gibt es hier kein
`POST /nodes` — das wäre eine zweite Wahrheit neben der Hardware.

**Ein `DELETE` gibt es trotzdem** (WP-168), und aus demselben Grund: was entdeckt wird,
wird auch wieder entdeckt. Ein Node, der einmal gesprochen hat, stand bisher für immer in
der Liste — ein Testboard, eine vertippte Kennung, die beiden Nodes des Beispiel-Grows.
Löschen ist hier keine Aussage über die Hardware, sondern ein Aufräumen der Liste: meldet
sich der Node wieder, ist er wieder da.

Gebraucht wird die Liste an zwei Stellen: die Einrichtung muss zeigen, welche Nodes
überhaupt zur Auswahl stehen (ein Sensor mit erfundenem Node bekommt nie Werte), und
die Node-Übersicht aus Spec §59 braucht Status und Firmware-Stand.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from api.deps import ContextDep, SessionDep, require_admin
from core.errors import DriverError
from core.logging import get_logger
from core.secrets import hash_token, new_token
from devices.firmware import latest_available, passende_ziele
from devices.models import Device, FirmwareRelease, Node, NodeStatus
from devices.mqtt_auth import mosquitto_hash
from devices.mqtt_auth_store import schreibe_broker_dateien
from devices.node_registry import upsert_node, vorhandene_kennung
from media.models import Camera
from sensors.models import Sensor

log = get_logger(__name__)

router = APIRouter(prefix="/nodes", tags=["nodes"])


class NodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    location: str | None
    kind: str
    status: NodeStatus
    firmware_version: str | None
    available_firmware: str | None
    ip_address: str | None
    last_seen_at: datetime | None
    heartbeat_timeout_s: int
    sensor_count: int
    """Wie viele Sensoren an diesem Node hängen — ohne die Zahl sieht ein
    frisch entdeckter Node aus wie ein eingerichteter."""

    has_token: bool
    """Ob für diesen Node ein Token gesetzt ist (ADR-0008).

    Nur ob, nie welches: gespeichert ist ein Hash, und der Klartext ist nach dem
    Erzeugen nicht mehr zu bekommen.
    """

    mac_address: str | None
    """Die MAC des Boards, wenn der Node am Kabel eingerichtet wurde (WP-166b2)."""

    commissioning: str
    """`unknown`, `pending` oder `confirmed`.

    **`confirmed` heisst: der Node hat sich beim Hub gemeldet** — nicht, dass die serielle
    Ausgabe beim Einrichten gut aussah. Ein Flash-Vorgang ohne Rückmeldung lässt den
    Benutzer im Dunkeln, und genau dort bricht es ab (WP-166, Akzeptanzkriterium 3).
    """


@router.get("", response_model=list[NodeOut], summary="Nodes auflisten")
async def list_nodes(
    session: SessionDep,
    node_status: NodeStatus | None = Query(default=None, alias="status"),
) -> list[NodeOut]:
    query = select(Node).order_by(Node.id)
    if node_status is not None:
        query = query.where(Node.status == node_status)
    nodes = list((await session.scalars(query)).all())

    rows = (
        await session.execute(
            select(Sensor.node_id, func.count())
            .where(Sensor.node_id.is_not(None))
            .group_by(Sensor.node_id)
        )
    ).all()
    counts: dict[str, int] = {node_id: count for node_id, count in rows if node_id is not None}
    releases_by_target = await _releases_by_target(session)
    return [
        _out(
            node,
            counts.get(node.id, 0),
            # **Nicht nur `node.kind`** (WP-209). Ein Node aus dem Altbestand traegt den
            # Vorgabewert `esp32`, Releases tragen ihr Build-Ziel (`esp32dev`,
            # `m5stack-atom`) — der Vergleich traf darum nie, und die Oberflaeche sagte
            # „fuer den Typ esp32 ist noch keine Version verfuegbar", egal wie viele im
            # Katalog lagen. `passende_ziele` loest das fuer den Altbestand ueber die
            # Familie; neue Nodes tragen ihr echtes Ziel.
            [
                release
                for ziel in passende_ziele(node.kind)
                for release in releases_by_target.get(ziel, ())
            ],
        )
        for node in nodes
    ]


@router.get("/{node_id}", response_model=NodeOut, summary="Node ansehen")
async def get_node(node_id: str, session: SessionDep) -> NodeOut:
    node = await session.get(Node, node_id)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node unbekannt")
    count = await session.scalar(
        select(func.count()).select_from(Sensor).where(Sensor.node_id == node_id)
    )
    # Dieselbe Zuordnung wie in `list_nodes` — zwei Fassungen davon waeren eine zu viel,
    # und die zweite ist die, die man beim Aendern vergisst (WP-209).
    releases = (
        await session.scalars(
            select(FirmwareRelease).where(
                FirmwareRelease.target.in_(sorted(passende_ziele(node.kind)))
            )
        )
    ).all()
    return _out(node, count or 0, releases)


async def _releases_by_target(session: SessionDep) -> dict[str, list[FirmwareRelease]]:
    """Alle Releases auf einen Rutsch, gruppiert nach `target` — sonst eine Abfrage je
    Node in `list_nodes`."""
    releases = (await session.scalars(select(FirmwareRelease))).all()
    by_target: dict[str, list[FirmwareRelease]] = {}
    for release in releases:
        by_target.setdefault(release.target, []).append(release)
    return by_target


def _out(node: Node, sensor_count: int, releases: Iterable[FirmwareRelease]) -> NodeOut:
    """`model_validate` kennt kein `update` — Sensorzahl und verfügbares Update kommen aus
    weiteren Abfragen und müssen darum von Hand dazu."""
    return NodeOut(
        id=node.id,
        name=node.name,
        location=node.location,
        kind=node.kind,
        status=node.status,
        firmware_version=node.firmware_version,
        available_firmware=latest_available(node.firmware_version, releases),
        ip_address=node.ip_address,
        last_seen_at=node.last_seen_at,
        heartbeat_timeout_s=node.heartbeat_timeout_s,
        sensor_count=sensor_count,
        has_token=node.token_hash is not None,
        mac_address=node.mac_address,
        commissioning=node.commissioning,
    )


class NodeTokenOut(BaseModel):
    """Ein neu erzeugtes Node-Token (ADR-0008)."""

    node_id: str

    token: str
    """Der Klartext — **einmal**. Er wird nicht gespeichert und ist danach nicht mehr
    zu bekommen. Wer ihn verliert, erzeugt ein neues."""

    note: str = (
        "Dieses Token wird nur hier angezeigt. Gespeichert ist nur ein Hash. "
        "Es gehört in die Node-Firmware als Header X-Node-Token."
    )


class NodeRegisterRequest(BaseModel):
    node_id: str = Field(min_length=1, max_length=60)
    """Die Kennung, unter der sich der Node meldet — zugleich der Primaerschluessel."""

    name: str | None = None
    mac_address: str | None = None
    """Die MAC des Boards, wenn sie bekannt ist.

    **Sie ist die Eigenschaft des Geraets, die Kennung nur die Beschriftung.** Mit ihr
    erkennt der Hub ein zweites Einrichten desselben Boards und legt keinen zweiten Eintrag
    an — beim Erstflash im Browser nennt der ROM-Loader sie, bevor die Firmware startet.
    """

    target: str | None = None
    """Das **Build-Ziel** des geflashten Images (`esp32dev`, `m5stack-atom`) — WP-209.

    Der Aufrufer weiss es: er hat das Release ausgewaehlt, dessen Factory-Image er
    geschrieben hat. Es gehoert an den Node, damit kuenftige Updates ihn finden; ohne das
    bliebe `Node.kind` auf `esp32` stehen und **kein Release wuerde je passen**.

    Optional, damit ein aelterer Aufrufer weiter funktioniert — dann greift die
    Familienzuordnung fuer den Altbestand (`devices/firmware.passende_ziele`).
    """


class NodeRegisterOut(BaseModel):
    node_id: str
    kennung_beibehalten: bool
    """`true` heisst: dieses Board war unter einer **anderen** Kennung bekannt und behaelt
    sie. Der Aufrufer muss das anzeigen — sonst hat er einen Node unter einem Namen
    eingerichtet, den die Anlage nicht benutzt."""


@router.post(
    "",
    response_model=NodeRegisterOut,
    status_code=status.HTTP_201_CREATED,
    summary="Node anmelden (ohne serielle Leitung)",
)
async def register_node(
    payload: NodeRegisterRequest, request: Request, session: SessionDep, context: ContextDep
) -> NodeRegisterOut:
    """Meldet einen Node an, der **nicht** ueber den Hub eingerichtet wurde (ADR-0026).

    **Warum es das neben `/provisioning/.../provision` gibt.** Der Weg ueber den Hub setzt
    voraus, dass das Board am selben Rechner steckt wie das Backend; ein Backend im
    Rechenzentrum erreicht kein `/dev/ttyUSB*`. Beim Erstflash im Browser laeuft die serielle
    Seite beim Kunden, und nur das Ergebnis kommt hier an.

    **Dieselbe Anlege-Regel wie dort** (`devices/node_registry.py`): gesucht wird zuerst
    ueber die MAC, dann ueber die Kennung. Umbenennen ist kein Teil des Einrichtens — an
    einer Kennung haengen Messwerte, Aktoren und Topics.

    **`provisioned_at` wird gesetzt**, denn der Aufrufer ruft erst auf, nachdem die
    Konfiguration auf dem Board gespeichert ist. Ein Node, der hier auftaucht, ist
    beschrieben — er ist damit noch nicht erreichbar, und das sagt `status`.
    """
    require_admin(request, "einen Node anmelden")

    bekannt = await vorhandene_kennung(session, payload.mac_address)
    node_id = bekannt if bekannt is not None else payload.node_id
    node = await upsert_node(
        session,
        node_id=node_id,
        name=payload.name,
        mac=payload.mac_address,
        jetzt=context.clock.now(),
        provisioned=True,
        kind=payload.target,
    )
    await session.commit()
    log.info(
        "Node angemeldet",
        extra={"node": node.id, "mac": payload.mac_address, "ueber": "browser"},
    )
    return NodeRegisterOut(
        node_id=node.id, kennung_beibehalten=bekannt is not None and bekannt != payload.node_id
    )


@router.post(
    "/{node_id}/token",
    response_model=NodeTokenOut,
    status_code=status.HTTP_201_CREATED,
    summary="Node-Token erzeugen",
)
async def create_node_token(
    node_id: str, request: Request, session: SessionDep, context: ContextDep
) -> NodeTokenOut:
    """Erzeugt ein Token und **ersetzt** ein vorhandenes (ADR-0008).

    Ersetzen und nicht daneben legen: zwei gültige Tokens für einen Node heissen, dass
    man nicht mehr weiss, wer schreibt. Ein verlorenes Token wird nicht
    wiederhergestellt — es gibt keinen Weg dazu, und das ist beabsichtigt.

    **Die Rollenprüfung steht auch hier, nicht nur in der Middleware.** Ein Token
    auszustellen ist der Zugang zum Ingest-Pfad; solange `/api/v1/nodes/` in
    `OPEN_PREFIXES` stand, war dieser Endpunkt ohne jede Anmeldung erreichbar. Zwei
    Prüfungen an derselben Frage sind hier billiger als die Annahme, die andere greife —
    genau wie bei `/ota` und bei der Benutzerverwaltung.
    """
    require_admin(request, "ein Node-Token erzeugen")

    node = await session.get(Node, node_id)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node unbekannt")

    token = new_token()
    node.token_hash = hash_token(token)
    # **Derselbe Klartext, zwei Derivate** (WP-213, ADR-0028). Der Broker prueft mit seinem
    # eigenen Verfahren, und das laesst sich aus `token_hash` nicht ableiten — also jetzt,
    # solange der Klartext existiert. Danach nie wieder: `POST /token` ist der **einzige**
    # Moment, in dem ein Broker-Konto entstehen kann.
    node.mqtt_password_hash = mosquitto_hash(token)
    await session.commit()
    await _broker_dateien(session, context)
    # Absichtlich **kein** Log-Eintrag mit dem Token. Auch nicht gekürzt: die ersten
    # Zeichen eines Geheimnisses sind ein Teil des Geheimnisses.
    log.info("Node-Token erzeugt", extra={"node": node_id})
    return NodeTokenOut(node_id=node_id, token=token)


@router.delete(
    "/{node_id}/token",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Node-Token entfernen",
)
async def delete_node_token(
    node_id: str, request: Request, session: SessionDep, context: ContextDep
) -> Response:
    """Entfernt das Token.

    Danach speist der Node ohne Token ein — was nur durchgeht, wenn
    `MOTHERPLANT_REQUIRE_NODE_TOKEN` aus ist. Das ist der Weg, einen Node
    ausser Betrieb zu nehmen, ohne ihn zu löschen.

    Rollenprüfung wie beim Erzeugen: einem Node das Token zu entziehen bringt ihn zum
    Schweigen, und ein stummer Sensor ist der Anfang einer Blindflug-Sperre (§35).
    """
    require_admin(request, "ein Node-Token entfernen")

    node = await session.get(Node, node_id)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node unbekannt")
    node.token_hash = None
    # **Beide Derivate zusammen.** Ein Node, dessen Token entzogen ist und dessen
    # Broker-Konto weiterlebt, koennte weiter einspeisen — genau der Zustand, den niemand
    # sieht, und der Grund fuer „ein Geheimnis je Node" in ADR-0028.
    node.mqtt_password_hash = None
    await session.commit()
    await _broker_dateien(session, context)
    log.info("Node-Token entfernt", extra={"node": node_id})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/{node_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Node entfernen",
)
async def delete_node(
    node_id: str, request: Request, session: SessionDep, context: ContextDep
) -> Response:
    """Entfernt einen Node aus der Liste (WP-168).

    **Nodes werden entdeckt, nicht angelegt** — und genau deshalb muss es einen Weg
    heraus geben. Ein Node, der einmal gesprochen hat, stand bisher für immer in der
    Liste: ein Testboard von gestern, ein Node mit vertippter Kennung, die beiden Nodes
    des Beispiel-Grows. Löschen liess sich keiner, und die Übriggebliebenen haben auf
    dieser Anlage wochenlang jeden Seed-Lauf zum Scheitern gebracht (WP-167).

    **Das Löschen ist keine Aussage über die Hardware — meldet sich der Node wieder,
    trägt `devices/telemetry.py` ihn erneut ein, mit derselben Kennung.** Das macht
    diesen Schritt ungefährlich und ist der Grund, warum er keine Namensbestätigung
    braucht wie das Löschen eines Grows (UX-021). **Genau deshalb wird hier zusätzlich
    das Broker-Konto des Nodes entzogen** (dieselbe Wirkung wie `DELETE .../token`,
    WP-311b): ein Node, der aus Sicht der Datenbank offline war, aber physisch noch
    läuft (Board eingesteckt, aber „nicht mehr in Benutzung"), veröffentlicht seinen
    nächsten Heartbeat trotzdem — vorher mit gültigen Zugangsdaten, und der Node stand
    Sekunden später wieder in der Liste, ohne dass eine neue Zeile in diesem Log
    auftauchte. Für "kommt garantiert nicht wieder" reicht Löschen jetzt allein.

    **Ein Node mit Sensoren, Geräten oder Kameras wird nicht gelöscht** (409). Er ist die
    Herkunftsangabe dieser Einträge; ihn wegzunehmen liesse sie ohne Quelle zurück. Wer
    das wirklich will, löst die Zuordnung zuerst — dann sagt die Oberfläche auch, was sie
    tut, statt es im Löschen zu verstecken.

    **Ein Node, der gerade online ist, wird ebenfalls nicht gelöscht** (409). Er wäre in
    Sekunden wieder da, und ein Löschen, das nichts löscht, sieht aus wie ein Fehler. Wer
    ihn loswerden will, nimmt ihm erst das Token oder schaltet ihn ab.
    """
    require_admin(request, "einen Node entfernen")

    node = await session.get(Node, node_id)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node unbekannt")

    if node.status is NodeStatus.ONLINE:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Node '{node_id}' ist online und würde sich sofort wieder eintragen. "
                "Nimm ihm zuerst das Token oder schalte ihn ab."
            ),
        )

    # **Die Zahlen gehören in den Satz, nicht in ein Feld daneben.** So macht es das
    # Löschen eines Sensors seit WP-043, und die Oberfläche zeigt die Meldung im Wortlaut:
    # „2 Sensoren" ist ein Aufbau, „12 Sensoren" ist ein Versehen.
    haengt_daran = [
        (await _zaehle(session, Sensor, node_id), "Sensor", "Sensoren"),
        (await _zaehle(session, Device, node_id), "Gerät", "Geräte"),
        (await _zaehle(session, Camera, node_id), "Kamera", "Kameras"),
    ]
    benannt = [
        f"{anzahl} {einzahl if anzahl == 1 else mehrzahl}"
        for anzahl, einzahl, mehrzahl in haengt_daran
        if anzahl
    ]
    if benannt:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"An Node '{node_id}' hängen noch {' und '.join(benannt)}. "
                "Diese Einträge brauchen ihren Node als Herkunftsangabe. Löse die "
                "Zuordnung zuerst oder lösche sie — unter Einstellungen, Feld „Node“."
            ),
        )

    hatte_zugang = node.token_hash is not None or node.mqtt_password_hash is not None
    await session.delete(node)
    await session.commit()
    if hatte_zugang:
        # **Erst nach dem Commit** — `_broker_dateien` liest den aktuellen Stand der
        # Datenbank neu, und der gelöschte Node darf darin nicht mehr vorkommen.
        await _broker_dateien(session, context)
    log.info("Node entfernt", extra={"node": node_id})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


async def _zaehle(session: SessionDep, modell: type[Sensor | Device | Camera], node_id: str) -> int:
    return (
        await session.scalar(
            select(func.count()).select_from(modell).where(modell.node_id == node_id)
        )
    ) or 0


class OtaTriggerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_id: str
    grow: str
    """Das `{grow}`-Segment aus `docs/MQTT.md` — die dreistellige Grow-Nummer oder die
    vollständige UUID. Wird nicht aus dem Node erraten: ein Node ist nicht an genau einen
    Grow gebunden (`devices/models.Node` hat kein `grow_id`), der Betreiber weiss es."""

    base_url: str
    """Vom Node aus erreichbare Adresse des Hubs, z. B. `http://192.168.1.50:8000` —
    dieselbe Adresse, die auch bei `scripts/certs.sh HOSTS=` steht. Kommt vom Aufrufer,
    nicht aus einer Konfiguration: das Backend kennt seine eigene, von aussen erreichbare
    Adresse grundsätzlich nicht."""


class OtaTriggerOut(BaseModel):
    topic: str
    payload: dict[str, str]


@router.post("/{node_id}/ota", response_model=OtaTriggerOut, summary="Firmware-Update anstossen")
async def trigger_ota(
    node_id: str,
    payload: OtaTriggerIn,
    request: Request,
    session: SessionDep,
    context: ContextDep,
) -> OtaTriggerOut:
    """Stösst ein signiertes Firmware-Update per MQTT an (Spec §59, WP-039b, ADR-0018).

    Veröffentlicht nur den **Befehl** — Version, Bezugsadresse, Prüfsumme, Signatur. Der
    Node lädt und flasht selbst, und prüft die Signatur, bevor er auch nur ein Byte der
    Datei lädt (`firmware/esp32/src/ota.cpp`). Kein Rollout ohne dieselbe Rolle wie beim
    Registrieren eines Release.
    """
    require_admin(request, "ein Firmware-Update anstossen")

    node = await session.get(Node, node_id)
    if node is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Node unbekannt")
    release = await session.get(FirmwareRelease, payload.release_id)
    if release is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Release unbekannt")
    if release.target != node.kind:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Release ist für '{release.target}', Node '{node_id}' ist '{node.kind}'.",
        )

    command = {
        "version": release.version,
        "url": f"{payload.base_url.rstrip('/')}/api/v1/firmware/releases/{release.id}/binary",
        "sha256": release.checksum_sha256,
        "signature": release.signature,
    }
    topic = f"grow/{payload.grow}/node/{node_id}/ota"
    try:
        await context.mqtt.publish(topic, command, qos=1, retain=False)
    except DriverError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"MQTT nicht verbunden, Update nicht angestossen: {error}",
        ) from error
    log.info(
        "Firmware-Update angestossen",
        extra={"node": node_id, "release": release.id, "version": release.version},
    )
    return OtaTriggerOut(topic=topic, payload=command)


# ── Datenfluss (WP-131) ─────────────────────────────────────────────────────────


class SensorTraffic(BaseModel):
    """Ein Sensor dieses Nodes und wann er zuletzt etwas geliefert hat."""

    sensor_id: str
    name: str
    quantity: str
    last_value_at: datetime | None
    values_24h: int
    buckets: list[int]
    """Dieselbe Reihe wie `NodeTraffic.buckets`, aber nur für diesen Sensor — der Node
    kann sie aus mehreren Sensoren aufsummieren, eine einzelne Messgrösse (WP-270,
    `/ueberwachung`) braucht ihre eigene."""

    bucket_seconds: int


class NodeTraffic(BaseModel):
    """Was ein Node in den letzten 24 Stunden tatsächlich geschickt hat."""

    node_id: str
    name: str
    status: NodeStatus
    ip_address: str | None
    firmware_version: str | None

    last_seen_at: datetime | None
    """Aus dem Heartbeat. Sagt „der Node lebt", nicht „er liefert" — eine Kamera
    ohne Sensoren hat nur diese Angabe."""

    last_value_at: datetime | None
    """Der jüngste Messwert **irgendeines** Sensors dieses Nodes. Das ist die
    Auskunft, um die es geht: ein Node, der Heartbeats schickt und keine Werte,
    sieht in jeder Statusanzeige gesund aus."""

    values_24h: int
    buckets: list[int]
    """Messwerte je Zeitfenster, älteste zuerst. Feste Länge, Lücken sind `0` —
    **eine fehlende Stunde muss als Null dastehen und nicht als kürzere Liste**,
    sonst verschwindet genau das aus dem Diagramm, wofür es gebaut ist (WP-114)."""

    bucket_seconds: int
    sensors: list[SensorTraffic]


class TrafficOut(BaseModel):
    """Der Datenfluss der ganzen Anlage."""

    window_hours: int
    bucket_seconds: int
    generated_at: datetime

    broker_connected: bool
    broker_received: int
    broker_published: int
    """Zähler des MQTT-Clients. **Sie beginnen beim Neustart des Backends bei
    null und kennen keinen einzelnen Node** — sie beantworten „lebt der Broker",
    nicht „sendet dieser Node". Als einzige Quelle wären sie irreführend, darum
    stehen sie neben den Node-Zahlen und nicht an ihrer Stelle."""

    nodes: list[NodeTraffic]


@router.get("/traffic/overview", response_model=TrafficOut, summary="Datenfluss der Nodes")
async def traffic(
    session: SessionDep,
    context: ContextDep,
    hours: int = Query(default=24, ge=1, le=168),
    buckets: int = Query(default=48, ge=6, le=288),
) -> TrafficOut:
    """Wer hat wann wie viel geliefert (Spec §7, §37, WP-131).

    **Es wird nichts erhoben, nur gezählt.** Jeder Messwert trägt seinen Zeitstempel und
    über `sensor.node_id` seinen Node; `time_bucket()` macht daraus eine Rate — dieselbe
    Timescale-Funktion, mit der `sensors/repository.py` die Verlaufskurven zeichnet.

    **Und genau deshalb reicht diese Auskunft weiter als ein Live-Zähler.** „Seit drei
    Stunden nichts mehr" ist die Aussage, auf die es ankommt, und ein Zähler, der beim
    Neustart bei null beginnt, kann sie prinzipiell nicht geben. Der wichtigste Teil der
    Reihe ist die Lücke, nicht der Balken.

    Gezählt wird **`measurement`, nicht `derived_metric`**: VPD und Verwandte entstehen im
    Hub beim Ingest (WP-114) und kämen als Verkehr eines Nodes an, der sie nie geschickt
    hat.
    """
    from sqlalchemy import text

    jetzt = context.clock.now()
    start = jetzt - timedelta(hours=hours)
    bucket_seconds = max(60, int(hours * 3600 / buckets))

    alle = list((await session.scalars(select(Node).order_by(Node.name))).all())
    sensoren = list(
        (await session.scalars(select(Sensor).where(Sensor.node_id.is_not(None)))).all()
    )
    je_node: dict[str, list[Sensor]] = {}
    for sensor in sensoren:
        if sensor.node_id is not None:
            je_node.setdefault(sensor.node_id, []).append(sensor)

    # Eine Abfrage für alle Sensoren, nicht eine je Sensor: eine Anlage mit zwanzig
    # Sensoren wären sonst zwanzig Durchläufe über eine Hypertable.
    zaehlung = text(
        """
        SELECT sensor_id,
               time_bucket(make_interval(secs => :bucket), time) AS bucket,
               count(*) AS anzahl
          FROM measurement
         WHERE time >= :start AND time < :ende
         GROUP BY sensor_id, bucket
        """
    )
    rohdaten = (
        await session.execute(zaehlung, {"bucket": bucket_seconds, "start": start, "ende": jetzt})
    ).all()

    letzter = text("SELECT sensor_id, max(time) AS zuletzt FROM measurement GROUP BY sensor_id")
    zuletzt_je_sensor: dict[str, datetime] = {
        str(zeile.sensor_id): zeile.zuletzt for zeile in (await session.execute(letzter)).all()
    }

    # Das Raster steht **vor** den Daten fest, damit eine leere Stunde eine Null wird und
    # nicht ein fehlender Punkt (WP-114: eine leere Reihe verschwand still aus dem
    # Diagramm, und deshalb blieben drei Fehler darüber unentdeckt).
    anzahl_buckets = max(1, int(hours * 3600 // bucket_seconds))
    raster_start = jetzt - timedelta(seconds=anzahl_buckets * bucket_seconds)

    def index_von(zeitpunkt: datetime) -> int | None:
        versatz = int((zeitpunkt - raster_start).total_seconds() // bucket_seconds)
        return versatz if 0 <= versatz < anzahl_buckets else None

    je_sensor_reihe: dict[str, list[int]] = {}
    for zeile in rohdaten:
        sid = str(zeile.sensor_id)
        stelle = index_von(zeile.bucket)
        if stelle is None:
            continue
        reihe = je_sensor_reihe.setdefault(sid, [0] * anzahl_buckets)
        reihe[stelle] += int(zeile.anzahl)

    ausgabe: list[NodeTraffic] = []
    for node in alle:
        eigene = je_node.get(node.id, [])
        reihe = [0] * anzahl_buckets
        sensor_zeilen: list[SensorTraffic] = []
        for sensor in eigene:
            eigene_reihe = je_sensor_reihe.get(sensor.id, [0] * anzahl_buckets)
            for stelle, wert in enumerate(eigene_reihe):
                reihe[stelle] += wert
            sensor_zeilen.append(
                SensorTraffic(
                    sensor_id=sensor.id,
                    name=sensor.name,
                    quantity=sensor.sensor_type_id,
                    last_value_at=zuletzt_je_sensor.get(sensor.id),
                    values_24h=sum(eigene_reihe),
                    buckets=list(eigene_reihe),
                    bucket_seconds=bucket_seconds,
                )
            )

        zeitpunkte = [
            zeile.last_value_at for zeile in sensor_zeilen if zeile.last_value_at is not None
        ]
        ausgabe.append(
            NodeTraffic(
                node_id=node.id,
                name=node.name,
                status=node.status,
                ip_address=node.ip_address,
                firmware_version=node.firmware_version,
                last_seen_at=node.last_seen_at,
                last_value_at=max(zeitpunkte) if zeitpunkte else None,
                values_24h=sum(reihe),
                buckets=reihe,
                bucket_seconds=bucket_seconds,
                sensors=sorted(sensor_zeilen, key=lambda zeile: zeile.name),
            )
        )

    # Der Broker ist optional (`MOTHERPLANT_MQTT_ENABLED=false`) — eine Auskunft ueber den
    # Datenfluss darf daran nicht scheitern, sonst faellt die ganze Ansicht aus, wenn
    # genau der Teil fehlt, ueber den sie berichten soll.
    verbunden = False
    empfangen = 0
    gesendet = 0
    if context.settings.mqtt_enabled:
        verbunden = context.mqtt.connected
        statistik = context.mqtt.statistics
        empfangen = statistik["received"]
        gesendet = statistik["published"]

    return TrafficOut(
        window_hours=hours,
        bucket_seconds=bucket_seconds,
        generated_at=jetzt,
        broker_connected=verbunden,
        broker_received=empfangen,
        broker_published=gesendet,
        nodes=ausgabe,
    )


async def _broker_dateien(session: SessionDep, context: ContextDep) -> None:
    """Die Broker-Dateien neu schreiben (WP-213, ADR-0028).

    **Ein Fehlschlag hier nimmt das Token nicht zurueck.** Es ist erzeugt, der Aufrufer hat
    es, und der Node wird es bekommen; was fehlt, ist sein Broker-Konto — nachholbar mit dem
    naechsten Schreibvorgang oder einem Neustart des Backends. Andersherum waere schlimmer:
    ein 500 auf einen Aufruf, der bereits gewirkt hat, und ein Node ohne Token, weil eine
    Datei nicht schreibbar war.
    """
    try:
        await schreibe_broker_dateien(
            session,
            verzeichnis=context.settings.mqtt_auth_dir,
            dienst=context.settings.mqtt_username,
            dienst_passwort=context.settings.mqtt_password,
        )
    except OSError as fehler:
        log.error(
            "Broker-Zugangsdaten nicht geschrieben — der Node kommt nicht an den Broker",
            extra={"grund": str(fehler)},
        )
