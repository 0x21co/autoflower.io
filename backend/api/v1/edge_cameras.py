"""Einen Camera Edge Node in einem Zug einrichten (WP-218).

**Was hier zusammengefasst wird und warum das mehr ist als Bequemlichkeit.** Nach WP-216
steht der Ingest bereit, aber der Weg dorthin waren drei Aufrufe: Node anlegen, Kamera
anlegen und zuordnen, Token erzeugen. Drei Aufrufe heissen drei Gelegenheiten, auf halber
Strecke aufzuhören — und die Zwischenstände sind alle stumm:

* **Node ohne Kamera:** der Pi bekommt 404 und hört auf zu senden.
* **Kamera ohne `node_id`:** 403 bei jedem Bild, mit einer Meldung, die absichtlich nicht
  verrät, welchem Node sie gehört (§16). Niemand sieht, was fehlt.
* **Alles da, kein Token:** der Pi kommt gar nicht erst an der Anmeldung vorbei.

Darum **ein** Endpunkt und **eine** Transaktion: entweder steht alles, oder nichts.

**Warum eine eigene Datei.** Der Vorgang gehört weder ganz zu `nodes.py` noch ganz zu
`cameras.py` — er legt in beiden Tabellen an. In eine der beiden gelegt, wüsste die andere
nichts davon; hier steht er unter seinem eigenen Namen, mit der Begründung daneben.

**Was hier nicht passiert: aufnehmen.** Die Kamera bekommt `driver_type="edge"` und
**keinen** Zeitplan. Die Begründung steht in `drivers/camera_edge.py`; kurz: den Takt
bestimmt der Pi, und zwei Zeitpläne für dieselbe Kamera wären zwei Wahrheiten.
"""

from __future__ import annotations

from datetime import datetime, time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from api.deps import SessionDep, require_admin
from api.references import require_grow_zone_node
from core.logging import get_logger
from core.secrets import hash_token, new_token
from devices.models import Node
from media.models import Camera

log = get_logger(__name__)

router = APIRouter(prefix="/edge-cameras", tags=["cameras"])

EDGE_DRIVER = "edge"
EDGE_KIND = "raspberrypi"


class EdgeCameraIn(BaseModel):
    """Was für einen Camera Edge Node gebraucht wird — und nicht mehr."""

    model_config = ConfigDict(extra="forbid")

    node_id: str = Field(
        min_length=1, max_length=60, pattern=r"^[a-z0-9][a-z0-9-]*$", examples=["edge-zelt-01"]
    )
    """Die Kennung des Pi. Dieselbe Schreibweise wie bei Geräten und Kameras (Spec §10):
    Kleinbuchstaben, Ziffern, Bindestriche. Sie taucht später in Pfaden und Topics auf."""

    node_name: str | None = Field(default=None, max_length=120)
    """Der Klarname für die Liste. Fehlt er, gilt die Kennung — ein Node ohne Namen wäre
    eine Zeile, die niemand zuordnen kann."""

    camera_id: str = Field(
        min_length=1, max_length=64, pattern=r"^[a-z0-9][a-z0-9-]*$", examples=["cam-canopy"]
    )
    camera_name: str | None = Field(default=None, max_length=120)

    grow_id: str | None = None
    """Zu welchem Grow die Aufnahmen gehören.

    **Darf fehlen, und das kostet keine Bilder.** Ohne Grow antwortet der Ingest mit 409;
    der Pi hält die Aufnahmen in seiner Warteschlange und liefert nach, sobald die
    Zuordnung steht (WP-216). Wer den Pi vor dem Grow aufstellt, verliert nichts.
    """

    zone_id: str | None = None

    replace_token: bool = False
    """Ein vorhandenes Token ersetzen (ADR-0008).

    **Standardmässig aus, und das ist die wichtigste Vorgabe hier.** Ein neues Token macht
    einen laufenden Pi sofort stumm: er bekommt 401, das ist für ihn endgültig, und er
    hört auf zu senden. Das darf nicht der Nebeneffekt eines zweiten Klicks auf dasselbe
    Formular sein — also erst ein 409 mit einem Satz dazu, was passieren würde.
    """

    # ── Wann der Pi aufnimmt (WP-227, WP-547) ───────────────────────────────────
    #
    # **Der Startwert beim Einrichten, nicht mehr die einzige Quelle.** Bis WP-547 galt:
    # der Takt gehoert dem Pi (WP-218), `kamera.interval_minutes` bleibt `None`, und der
    # Scheduler der Anlage (`media/scheduler.py`) sieht diese Kamera nie. Das gilt fuer
    # den Scheduler weiterhin unveraendert (er kann eine entfernte Kamera ohnehin nicht
    # ausloesen, `CameraPlugin.remote`) — aber die Oberflaeche darf seit WP-547 einen
    # Takt an der Kamera setzen, den der Node ueber `GET /api/v1/ingest/cameras/{id}/
    # config` abholt und anwendet, genau wie die Bild-`controls` seit WP-233. Hier beim
    # Einrichten bleibt `interval_minutes` trotzdem `None`: der YAML-Wert ist der
    # Startwert, bis jemand in der Oberflaeche etwas einstellt.

    interval_minutes: int = Field(default=60, ge=1, le=1440)
    """Startwert fuer den Abstand zweier Aufnahmen, in die oertliche YAML geschrieben.

    **Gilt, bis die Anlage etwas anderes sagt.** Die Kamera selbst bekommt beim
    Einrichten keinen Wert (`kamera.interval_minutes` bleibt `None`) — erst ein
    ausdrueckliches Einstellen in der Oberflaeche ueberschreibt diesen Startwert auf dem
    Pi (WP-547).
    """

    heartbeat_interval_minutes: int = Field(default=5, ge=1, le=1440)
    """Wie oft der Pi seinen Zustand meldet — und **woraus die Anlage ihre Frist ableitet**
    (WP-228).

    **Der Anlass ist ein Node, der lief und offline hiess.** `Node.heartbeat_timeout_s`
    steht auf 60 s: der Wert kommt von einem ESP32, der alle 30 s eine Statusmeldung
    schickt. Die Edge-Runtime meldet sich alle **fuenf Minuten** (`HeartbeatConfig`), war
    damit dauerhaft „offline", und der Wachhund schrieb im selben Takt eine Warnung —
    `Node ohne Heartbeat, age_s 73.4`, alle fuenf Minuten, seit dem ersten Tag.

    Die Frist wird deshalb hier **berechnet und nicht geraten**: zwei verpasste Meldungen
    plus eine Minute Luft. Eine verpasste ist Funk, zwei sind ein Zustand.
    """

    night_skip_enabled: bool = False
    night_start: time | None = None
    night_end: time | None = None
    """Die Nachtruhe — **dieselbe Einstellung wie an jeder anderen Kamera** (Migration
    `0029`), und sie wird auch dort gespeichert.

    **Der Anlass ist ein Loch, das niemand sah:** die Anlage kennt das Nachtfenster seit
    WP-151b, der Pi kennt es (`edge/camera-node/…/config.py`) — und der Einrichtungsweg
    fuellte es nirgends. Wer in der Oberflaeche eine Nachtruhe einstellte, bekam sie am Edge
    Node nicht: er nahm die ganze Nacht auf, mit Licht aus.

    Ende kleiner als Beginn heisst „ueber Mitternacht" — beide Seiten rechnen es so.
    """

    @model_validator(mode="after")
    def _nachtfenster_ist_vollstaendig(self) -> EdgeCameraIn:
        """**Eine halbe Nachtruhe wird hier abgewiesen, nicht ausgeliefert.**

        Die Edge-Runtime **startet nicht**, wenn `night_skip_enabled` ohne Grenzen kommt
        (`CaptureConfig.__post_init__`). Einen Block auszugeben, der den Dienst auf dem Pi
        toetet, ist schlechter als eine Fehlermeldung im Formular — und dieselbe Bedingung
        steht als Check-Constraint an der Tabelle (`camera_night_window_complete`), wo sie
        sonst als 500 auffiele.
        """
        if self.night_skip_enabled and (self.night_start is None or self.night_end is None):
            raise ValueError(
                "night_skip_enabled ist an, aber night_start/night_end fehlen — ein "
                "Nachtfenster ohne Grenzen unterdrueckt entweder nichts oder alles."
            )
        if (
            self.night_start is not None
            and self.night_end is not None
            and self.night_start == self.night_end
        ):
            raise ValueError("night_start und night_end sind gleich — das ist kein Fenster.")
        return self

    cloud_url: str | None = Field(default=None, max_length=200)
    """Die Adresse, unter der **der Pi** diese Anlage erreicht — nur für den YAML-Block.

    **Sie kommt vom Aufrufer, weil das Backend sie nicht kennt.** Es sieht seinen eigenen
    Containernamen und den Port dahinter, nicht den Namen, unter dem ein Gerät im Internet
    anklopft; dazwischen liegen Reverse Proxy und Zertifikat. Der Browser, der dieses
    Formular abschickt, ist gerade über genau diese Adresse hier — er weiss es also.

    Gespeichert wird sie nicht. Sie steht einmal im zurückgegebenen Text.
    """


class EdgeCameraOut(BaseModel):
    node_id: str
    camera_id: str
    grow_id: str | None

    token: str
    """Der Klartext — **einmal** (ADR-0008). Gespeichert ist ein Hash; wer ihn verliert,
    erzeugt ein neues und macht damit das alte ungültig."""

    config_yaml: str
    """Der fertige Ausschnitt für `/etc/motherplant-camera-edge/config.yaml`.

    **Die Feldnamen stehen damit an einer Stelle.** Sie in der Oberfläche
    zusammenzusetzen hiesse, das Schema der Edge-Konfiguration ein zweites Mal zu führen —
    und die zweite Fassung ist die, die beim nächsten Feld vergessen wird.
    """

    hinweis: str


class EdgeCameraStatus(BaseModel):
    """Eine eingerichtete Edge-Kamera und der Zustand ihres Node.

    `edge` ist das, was der Pi zuletzt über sich gemeldet hat (`Node.extra["edge"]`,
    WP-216) — frei geformt, weil eine neuere Runtime mehr melden darf, ohne dass die Cloud
    ein Feld nachziehen muss. Ist es `null`, hat noch nie ein Heartbeat stattgefunden, und
    das ist selbst die Auskunft: der Dienst läuft nicht oder kommt nicht durch.
    """

    camera_id: str
    camera_name: str
    node_id: str | None
    grow_id: str | None
    enabled: bool
    node_status: str | None
    last_seen_at: datetime | None
    edge: dict[str, Any] | None


@router.post(
    "",
    response_model=EdgeCameraOut,
    status_code=status.HTTP_201_CREATED,
    summary="Camera Edge Node einrichten (Node, Kamera, Token)",
)
async def setup_edge_camera(
    payload: EdgeCameraIn, request: Request, session: SessionDep
) -> EdgeCameraOut:
    """Legt Node und Kamera an, verbindet beide und erzeugt das Token.

    **Wiederholbar.** Wer das Formular ein zweites Mal mit denselben Werten abschickt,
    bekommt keinen zweiten Node und keine zweite Kamera — die vorhandenen werden
    aufgefrischt. Nur das Token ist die Ausnahme: es wird nur ersetzt, wenn ausdrücklich
    danach gefragt wird.

    **Die Rollenprüfung steht hier, nicht nur in der Middleware.** Dieser Endpunkt stellt
    ein Node-Token aus — dieselbe Erwägung wie bei `POST /nodes/{id}/token`: zwei
    Prüfungen an derselben Frage sind billiger als die Annahme, die andere greife.
    """
    require_admin(request, "einen Camera Edge Node einrichten")
    await require_grow_zone_node(session, grow_id=payload.grow_id, zone_id=payload.zone_id)

    node = await session.get(Node, payload.node_id)
    if node is not None and node.token_hash is not None and not payload.replace_token:
        # **Kein stilles Ersetzen.** Der Satz nennt die Folge, nicht nur den Zustand: wer
        # „schon vorhanden" liest, klickt weiter; wer liest, dass der laufende Pi verstummt,
        # überlegt.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Für den Node '{payload.node_id}' gibt es bereits ein Token. Ein neues macht "
            "das alte ungültig — ein Pi, der gerade läuft, bekommt danach 401 und hört auf "
            "zu senden. Wenn das gewollt ist: erneut mit 'Token ersetzen' abschicken.",
        )

    kamera = await session.get(Camera, payload.camera_id)
    if kamera is not None and kamera.node_id not in (None, payload.node_id):
        # Eine Kamera gehört genau einem Node. Sie umzuhängen ist etwas anderes als sie
        # einzurichten — und die Bilder, die schon da sind, hängen an ihr.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Die Kamera '{payload.camera_id}' ist bereits dem Node '{kamera.node_id}' "
            "zugeordnet. Eine andere Kennung wählen, oder die Kamera zuerst unter "
            "'Sensoren & Kameras' umhängen.",
        )

    if node is None:
        node = Node(id=payload.node_id, name=payload.node_name or payload.node_id)
        session.add(node)
    elif payload.node_name:
        node.name = payload.node_name
    # `kind` sagt, was für ein Gerät das ist, und WP-209 vergleicht es mit den Zielen im
    # Firmware-Katalog. `raspberrypi` trifft dort auf nichts — richtig so: für einen Pi
    # gibt es kein ESP32-Image, und die Oberfläche soll ihm keins anbieten.
    node.kind = EDGE_KIND

    if kamera is None:
        kamera = Camera(
            id=payload.camera_id,
            name=payload.camera_name or payload.camera_id,
            driver_type=EDGE_DRIVER,
            driver_config={},
        )
        session.add(kamera)
        # **Kein Zeitplan beim Einrichten.** Nur hier, bei der Neuanlage: der
        # Scheduler der Cloud kann eine entfernte Kamera ohnehin nicht auslösen
        # (`CameraPlugin.remote`, `media/scheduler.py`), aber `None` ist zugleich das
        # Zeichen fuer den Node, dass die Anlage (noch) keinen eigenen Takt vorgibt und
        # der oertliche YAML-Wert gilt (WP-547). **Nicht bei einem erneuten Aufruf
        # wiederholen** — dieser Endpunkt ist wiederholbar (Token rotieren, Namen
        # aendern), und ein zweiter Aufruf darf einen in der Oberflaeche inzwischen
        # gesetzten Takt nicht stillschweigend auf "oertlicher Wert gilt" zuruecksetzen.
        kamera.interval_minutes = None
        kamera.reference_hour = None
    elif payload.camera_name:
        kamera.name = payload.camera_name
    kamera.node_id = payload.node_id
    kamera.grow_id = payload.grow_id
    kamera.zone_id = payload.zone_id
    kamera.driver_type = EDGE_DRIVER
    kamera.enabled = True
    # Die Referenzstunde bleibt stehen: seit der Hub das Referenzbild einer entfernten
    # Kamera anfordert (`media/capture.request_reference`), ist sie eine gueltige Angabe.
    # **Die Nachtruhe dagegen gehoert an die Kamera** (WP-227). Sie ist kein Zeitplan,
    # sondern eine Eigenschaft dieser Aufnahmestelle — und sie steht damit dort, wo die
    # Oberflaeche sie fuer jede andere Kamera auch zeigt. Der YAML-Block unten liest sie
    # von hier: eine Quelle, zwei Leser.
    # **Die Frist der Anlage folgt dem Takt des Geraets** (WP-228). Sie hier zu berechnen
    # ist die einzige Stelle, an der beide Zahlen zusammen bekannt sind — der Node kennt
    # seinen Takt und meldet ihn nicht mit, und ein Vorgabewert aus der ESP32-Welt (60 s)
    # macht jeden Edge Node dauerhaft „offline".
    node.heartbeat_timeout_s = payload.heartbeat_interval_minutes * 60 * 2 + 60
    kamera.night_skip_enabled = payload.night_skip_enabled
    kamera.night_start = payload.night_start
    kamera.night_end = payload.night_end

    token = new_token()
    node.token_hash = hash_token(token)

    await session.commit()
    # Absichtlich ohne das Token im Log — auch nicht gekürzt (ADR-0008).
    log.info(
        "Camera Edge Node eingerichtet",
        extra={"node": payload.node_id, "kamera": payload.camera_id, "grow": payload.grow_id},
    )

    return EdgeCameraOut(
        node_id=payload.node_id,
        camera_id=payload.camera_id,
        grow_id=payload.grow_id,
        token=token,
        config_yaml=_config_yaml(payload),
        hinweis=(
            "Das Token steht nur hier. Es ist nicht gespeichert und nicht noch einmal "
            "abrufbar — jetzt kopieren."
            + (
                ""
                if payload.grow_id
                else " Die Kamera ist noch keinem Grow zugeordnet: der Pi sammelt seine "
                "Aufnahmen so lange und liefert sie nach, sobald die Zuordnung steht."
            )
        ),
    )


def _config_yaml(payload: EdgeCameraIn) -> str:
    """Der Ausschnitt, der auf dem Pi in die Konfiguration gehört.

    **Nur die vier Werte, die von dieser Anlage abhängen** — nicht die ganze Datei. Der
    Installer legt eine vollständige `config.yaml` mit Kommentaren an (§17); sie hier
    nachzubauen hiesse, jede Änderung an ihr an zwei Stellen zu pflegen, und die zweite
    wäre die, die veraltet. Was der Benutzer nicht selbst wissen kann, steht hier; alles
    Übrige steht schon auf dem Gerät.

    Der Token steht bewusst **nicht** in diesem Block: er gehört in seine eigene Datei mit
    `0600` (§24). Ein Geheimnis in einer Datei, die man beim Suchen eines Tippfehlers gern
    herumschickt, ist ein Geheimnis auf Zeit.
    """
    url = (payload.cloud_url or "").strip().rstrip("/") or "https://<Adresse dieser Anlage>"
    # **`capture:` gehoert dazu** (WP-227). Ohne diesen Abschnitt nimmt der Pi mit seiner
    # eigenen Vorgabe auf und kennt die Nachtruhe der Anlage nicht — er lief die ganze Nacht,
    # mit Licht aus. `HH:MM` und in Anfuehrungszeichen, weil YAML ein nacktes `22:00` als
    # Sexagesimalzahl lesen darf.
    nacht = ""
    if payload.night_skip_enabled and payload.night_start and payload.night_end:
        nacht = (
            "  night_skip_enabled: true\n"
            f'  night_start: "{payload.night_start.strftime("%H:%M")}"\n'
            f'  night_end: "{payload.night_end.strftime("%H:%M")}"\n'
        )
    return (
        "cloud:\n"
        f'  url: "{url}"\n'
        f'  node_id: "{payload.node_id}"\n'
        '  token_file: "/etc/motherplant-camera-edge/node-token"\n'
        "\n"
        "camera:\n"
        f'  id: "{payload.camera_id}"\n'
        '  driver: "v4l2"\n'
        "  # device_key: von `motherplant-camera-edge --cameras` ablesen\n"
        "\n"
        "capture:\n"
        f"  interval_minutes: {payload.interval_minutes}\n"
        f"{nacht}"
        "\n"
        # **Auch der Takt der Zustandsmeldung gehoert in den Block** (WP-228). Die Anlage
        # leitet ihre Frist daraus ab; steht auf dem Pi eine andere Zahl, ist der Node
        # entweder dauerhaft „offline" oder ein Ausfall faellt zu spaet auf.
        "heartbeat:\n"
        f"  interval_minutes: {payload.heartbeat_interval_minutes}\n"
    )


@router.get("", response_model=list[EdgeCameraStatus], summary="Eingerichtete Edge-Kameras")
async def list_edge_cameras(session: SessionDep) -> list[EdgeCameraStatus]:
    """Die Kameras, die von einem Edge Node beliefert werden.

    Eine eigene Liste, weil sie eine andere Frage beantwortet als `GET /cameras`: dort
    stehen alle Kameras der Anlage, hier die, für die jemand einen Pi aufgestellt hat —
    und nur bei diesen ist „seit drei Tagen kein Bild" eine Aussage über ein Gerät im Zelt
    statt über eine Einstellung im Rechenzentrum.
    """
    kameras = list(
        (await session.scalars(select(Camera).where(Camera.driver_type == EDGE_DRIVER))).all()
    )
    ausgabe: list[EdgeCameraStatus] = []
    for kamera in kameras:
        node = await session.get(Node, kamera.node_id) if kamera.node_id else None
        ausgabe.append(
            EdgeCameraStatus(
                camera_id=kamera.id,
                camera_name=kamera.name,
                node_id=kamera.node_id,
                grow_id=kamera.grow_id,
                enabled=kamera.enabled,
                node_status=node.status.value if node is not None else None,
                last_seen_at=node.last_seen_at if node is not None else None,
                # Was der Pi zuletzt über sich gemeldet hat (WP-216, Heartbeat). Fehlt der
                # Eintrag, hat noch nie einer stattgefunden — das ist selbst eine Auskunft.
                edge=(node.extra or {}).get("edge") if node is not None else None,
            )
        )
    return ausgabe
