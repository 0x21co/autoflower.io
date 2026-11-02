"""Die Konfiguration des Camera Edge Node (CAMERA_EDGE_NODE.md §17).

Eine YAML-Datei unter `/etc/motherplant-camera-edge/config.yaml`, und **das Geheimnis
steht nicht darin**: der Token liegt in einer eigenen Datei mit `0600` (§24). Eine
allgemein lesbare Konfigurationsdatei mit einem Token darin waere genau der Fehler, den
§17 ausdruecklich ausschliesst.

**Alles wird beim Start geprueft, nicht beim ersten Gebrauch.** Ein Dienst, der zwei
Stunden laeuft und dann an einer fehlenden Angabe scheitert, hat eine Aufnahme verloren
und meldet den Fehler zu einer Zeit, zu der niemand hinsieht. Was hier durchkommt, ist
vollstaendig.
"""

from __future__ import annotations

import stat
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG_PATH = Path("/etc/motherplant-camera-edge/config.yaml")

MIN_INTERVAL_MINUTES = 1
"""Kleiner als eine Minute ist keine Intervallaufnahme mehr, sondern ein Video (§9.2)."""


class ConfigError(Exception):
    """Die Konfiguration ist unbrauchbar — mit einem Satz, der sagt, welche Zeile."""


@dataclass(frozen=True, slots=True)
class CloudConfig:
    """Wohin geliefert wird, und als wer."""

    url: str
    node_id: str
    token: str
    allow_plaintext: bool = False
    """Erlaubt `http://` statt `https://`.

    **Nur fuer Tests gegen einen Ingest auf demselben Rechner.** §24 verlangt HTTPS, und
    ohne diesen Schalter wird `http://` abgelehnt statt stillschweigend akzeptiert — ein
    Token im Klartext durchs Netz ist kein Fehler, den man einer Vorgabe ueberlassen
    darf.
    """

    @property
    def base(self) -> str:
        return self.url.rstrip("/")


DRIVER_V4L2 = "v4l2"
DRIVER_SIMULATION = "simulation"
DRIVER_CHOICES = (DRIVER_V4L2, DRIVER_SIMULATION)


@dataclass(frozen=True, slots=True)
class CameraConfig:
    """Welche Kamera, mit welchen Einstellungen (§8, §9)."""

    id: str
    driver: str = DRIVER_V4L2
    device_key: str = ""
    device: str = ""
    width: int = 1920
    height: int = 1080
    warmup_frames: int = 15
    controls: dict[str, int] = field(default_factory=dict)
    timeout_seconds: float = 30.0
    """Zeitgrenze fuer einen `v4l2-ctl`-Aufruf.

    **Hoeher als die 10 s des Backend-Treibers, und das ist ein Messergebnis.** An einer
    Logitech BRIO am Raspberry Pi 4 dauert eine 4K-Aufnahme mit 15 Warmlaufbildern rund
    1,7 s — reichlich Luft. Folgen zwei Aufnahmen aber unmittelbar aufeinander, gibt das
    Geraet den Puffer nicht sofort frei, und der zweite Aufruf lief in die 10-s-Grenze
    (`VIDIOC_REQBUFS: Device or resource busy`, gemessen am 2026-09-07).

    Im Betrieb kommt das nicht vor — dort liegt eine Stunde zwischen zwei Aufnahmen. Es
    trifft `--once` in schneller Folge und einen Dienst, der nach einem Neustart sofort
    aufnimmt, waehrend noch ein alter Aufruf ausklingt. Eine hoehere Grenze kostet im
    Normalfall nichts: gewartet wird nur, wenn es tatsaechlich haengt.
    """

    coverage: float = 0.55
    """Bestandsdichte des Simulationsbildes (0..1). Ohne Wirkung am echten Geraet."""

    def __post_init__(self) -> None:
        if self.driver not in DRIVER_CHOICES:
            raise ConfigError(
                f"camera.driver '{self.driver}' ist unbekannt. Erlaubt: "
                f"{', '.join(DRIVER_CHOICES)}."
            )
        if self.driver == DRIVER_SIMULATION:
            # Die Simulation hat kein Geraet, das man suchen koennte — eine Kennung zu
            # verlangen waere hier eine Pflicht ohne Gegenstand (Spec §49).
            return
        if not self.device_key and not self.device:
            raise ConfigError(
                "camera: entweder 'device_key' (empfohlen) oder 'device' angeben. "
                "Die Kennung zeigt `motherplant-camera-edge --cameras`. "
                "Ohne Kamera am Rechner: camera.driver: simulation."
            )

    @property
    def simuliert(self) -> bool:
        return self.driver == DRIVER_SIMULATION


@dataclass(frozen=True, slots=True)
class CaptureConfig:
    """Wann aufgenommen wird (§10)."""

    interval_minutes: int = 60
    night_skip_enabled: bool = False
    night_start: time | None = None
    night_end: time | None = None

    def __post_init__(self) -> None:
        if self.interval_minutes < MIN_INTERVAL_MINUTES:
            raise ConfigError(
                f"capture.interval_minutes muss mindestens {MIN_INTERVAL_MINUTES} sein, "
                f"nicht {self.interval_minutes}."
            )
        if self.night_skip_enabled and (self.night_start is None or self.night_end is None):
            raise ConfigError(
                "capture.night_skip_enabled ist an, aber night_start/night_end fehlen — "
                "ein Nachtfenster ohne Grenzen unterdrueckt entweder nichts oder alles."
            )
        if (
            self.night_start is not None
            and self.night_end is not None
            and self.night_start == self.night_end
        ):
            raise ConfigError(
                "capture.night_start und night_end sind gleich — das ist kein Fenster."
            )


@dataclass(frozen=True, slots=True)
class SpoolConfig:
    """Die lokale Warteschlange und ihre Grenzen (§11)."""

    path: Path = Path("/var/lib/motherplant-camera-edge/spool")
    state_path: Path = Path("/var/lib/motherplant-camera-edge/state")
    max_bytes: int = 5 * 1024**3
    max_age_days: int = 0
    """`0` heisst: nicht nach Alter verwerfen. Aufnahmen sind Historie, kein Zwischenstand."""

    min_free_bytes: int = 512 * 1024**2
    """Untergrenze fuer freien Platz auf der Partition (§11.2).

    **Der Punkt, an dem der Dienst aufhoert zu schreiben, bevor das Wurzeldateisystem
    voll ist.** Ein vollgelaufenes `/` nimmt den ganzen Rechner mit, nicht nur diesen
    Dienst — dann ist auch kein `ssh` mehr da, mit dem man es aufraeumen koennte.
    """

    def __post_init__(self) -> None:
        if self.max_bytes <= 0:
            raise ConfigError("spool.max_bytes muss groesser als 0 sein.")
        if self.max_age_days < 0:
            raise ConfigError("spool.max_age_days darf nicht negativ sein.")


@dataclass(frozen=True, slots=True)
class UploadConfig:
    """Zeitgrenzen und Wiederholung (§21)."""

    connect_timeout_seconds: float = 10.0
    request_timeout_seconds: float = 60.0
    retry_initial_seconds: float = 30.0
    retry_max_seconds: float = 1800.0
    max_batch: int = 12
    """Wie viele Aufnahmen ein Durchlauf hoechstens nachholt.

    Nach einem langen Ausfall liegen viele Bilder bereit. Alle in einem Zug zu senden
    haette den Dienst fuer eine Stunde blockiert — und in dieser Stunde faellt die
    naechste Aufnahme aus. Der Rest kommt im naechsten Durchlauf.
    """

    def __post_init__(self) -> None:
        if self.retry_initial_seconds <= 0 or self.retry_max_seconds <= 0:
            raise ConfigError("upload.retry_*_seconds muessen groesser als 0 sein.")
        if self.retry_max_seconds < self.retry_initial_seconds:
            raise ConfigError(
                "upload.retry_max_seconds ist kleiner als retry_initial_seconds — "
                "damit gaebe es kein Zurueckweichen, sondern ein Vorwaerts."
            )
        if self.max_batch < 1:
            raise ConfigError("upload.max_batch muss mindestens 1 sein.")


@dataclass(frozen=True, slots=True)
class HeartbeatConfig:
    """Zustandsmeldung an die Cloud (§22)."""

    enabled: bool = True
    interval_minutes: int = 5

    def __post_init__(self) -> None:
        if self.enabled and self.interval_minutes < 1:
            raise ConfigError("heartbeat.interval_minutes muss mindestens 1 sein.")


@dataclass(frozen=True, slots=True)
class LiveConfig:
    """Wie die Live-Ansicht aufnimmt (WP-450, ADR-0034).

    **Eigene Werte, nicht die der Stundenaufnahme.** Die Stundenaufnahme will das beste
    Bild (4K, viele Warmlaufbilder); die Live-Ansicht will ein schnelles. Ein 4K-Bild
    mit 15 Warmlaufbildern braucht am Pi rund 2 s und ist ueber 1 MB gross — fuer ein
    Bild, das nur wenige Sekunden lang gezeigt wird.
    """

    width: int = 1280
    height: int = 720
    warmup_frames: int = 3
    tick_seconds: float = 1.0
    """Takt der Schleife, **solange jemand zusieht**. Sonst gilt `TICK_S` (5 s)."""


@dataclass(frozen=True, slots=True)
class PtzConfig:
    """Wohin ein PTZ-Befehl der Anlage weitergereicht wird (WP-548).

    **Aus, wenn nichts eingetragen ist.** Die meisten Edge-Kameras koennen nicht
    schwenken; ein Abschnitt mit leeren Werten waere eine Pflicht ohne Gegenstand.
    `visca_host` ist die Kamera **im LAN dieses Pi**, nicht die Cloud — der Node haelt
    die Verbindung zur Kamera, das Backend sieht sie nie (§20).
    """

    enabled: bool = False
    visca_host: str = ""
    visca_port: int = 52381

    def __post_init__(self) -> None:
        if self.enabled and not self.visca_host:
            raise ConfigError("ptz.enabled ist an, aber ptz.visca_host fehlt.")


@dataclass(frozen=True, slots=True)
class Config:
    cloud: CloudConfig
    camera: CameraConfig
    capture: CaptureConfig
    spool: SpoolConfig
    upload: UploadConfig
    heartbeat: HeartbeatConfig
    live: LiveConfig = field(default_factory=LiveConfig)
    ptz: PtzConfig = field(default_factory=PtzConfig)
    remote_camera_id: str = ""
    """Die Kamera-Zeile in der Anlage, fuer die `ptz` gilt — **nicht zwingend dieselbe
    wie `camera.id`** (WP-548).

    Haelt dieser Pi mehrere Kameras (je eine eigene Dienst-Instanz, siehe
    `docs/CAMERA_EDGE_NODE.md` §18a), faellt `remote_camera_id` meist mit `camera.id`
    dieser Instanz zusammen — PTZ betrifft dann dieselbe Kamera, die dieser Prozess
    auch aufnimmt. Der Vertrag bleibt trotzdem ein eigenes Feld, nicht `camera.id`
    selbst: ein reiner PTZ-Relais ohne eigene Aufnahme (die urspruengliche
    SRT-Variante, siehe ADR-0036) braucht genau diese Trennung.
    """

    def __post_init__(self) -> None:
        if self.ptz.enabled and not self.remote_camera_id:
            raise ConfigError(
                "ptz.enabled ist an, aber remote_camera_id fehlt — ohne sie weiss der "
                "Node nicht, welche Kamera-Zeile in der Anlage das ist."
            )


def load(path: Path | None = None) -> Config:
    """Liest die Konfiguration und den Token — oder wirft mit Begruendung."""
    ziel = path or DEFAULT_CONFIG_PATH
    try:
        roh = yaml.safe_load(ziel.read_text()) or {}
    except OSError as error:
        raise ConfigError(f"{ziel} nicht lesbar: {error}") from error
    except yaml.YAMLError as error:
        raise ConfigError(f"{ziel} ist kein gueltiges YAML: {error}") from error
    if not isinstance(roh, dict):
        raise ConfigError(f"{ziel} muss eine Zuordnung enthalten, nicht {type(roh).__name__}.")
    return from_mapping(roh, basis=ziel.parent)


def from_mapping(roh: dict[str, Any], *, basis: Path | None = None) -> Config:
    """Baut die Konfiguration aus einer schon gelesenen Zuordnung.

    Getrennt von `load`, damit die Testreihe die Pruefungen ohne Datei erreicht — und
    damit ein Aufrufer die Herkunft der Angaben selbst bestimmen kann.
    """
    cloud_roh = _abschnitt(roh, "cloud")
    camera_roh = _abschnitt(roh, "camera")

    return Config(
        cloud=CloudConfig(
            url=_pflicht(cloud_roh, "cloud.url"),
            node_id=_pflicht(cloud_roh, "cloud.node_id"),
            token=_token(cloud_roh, basis=basis),
            allow_plaintext=bool(cloud_roh.get("allow_plaintext", False)),
        ),
        camera=CameraConfig(
            id=_pflicht(camera_roh, "camera.id"),
            driver=str(camera_roh.get("driver") or DRIVER_V4L2).strip(),
            device_key=str(camera_roh.get("device_key") or "").strip(),
            device=str(camera_roh.get("device") or "").strip(),
            width=_zahl(camera_roh, "width", 1920),
            height=_zahl(camera_roh, "height", 1080),
            warmup_frames=_zahl(camera_roh, "warmup_frames", 15),
            controls=_controls(camera_roh.get("controls")),
            timeout_seconds=float(camera_roh.get("timeout_seconds", 30.0)),
            coverage=float(camera_roh.get("coverage", 0.55)),
        ),
        capture=CaptureConfig(
            interval_minutes=_zahl(
                _abschnitt(roh, "capture", pflicht=False), "interval_minutes", 60
            ),
            night_skip_enabled=bool(
                _abschnitt(roh, "capture", pflicht=False).get("night_skip_enabled", False)
            ),
            night_start=_uhrzeit(_abschnitt(roh, "capture", pflicht=False), "night_start"),
            night_end=_uhrzeit(_abschnitt(roh, "capture", pflicht=False), "night_end"),
        ),
        spool=_spool(_abschnitt(roh, "spool", pflicht=False)),
        upload=_upload(_abschnitt(roh, "upload", pflicht=False)),
        heartbeat=_heartbeat(_abschnitt(roh, "heartbeat", pflicht=False)),
        live=_live(_abschnitt(roh, "live", pflicht=False)),
        ptz=_ptz(_abschnitt(roh, "ptz", pflicht=False)),
        remote_camera_id=str(roh.get("remote_camera_id") or "").strip(),
    )


def _ptz(abschnitt: dict[str, Any]) -> PtzConfig:
    vorgabe = PtzConfig()
    return PtzConfig(
        enabled=bool(abschnitt.get("enabled", vorgabe.enabled)),
        visca_host=str(abschnitt.get("visca_host") or "").strip(),
        visca_port=_zahl(abschnitt, "visca_port", vorgabe.visca_port),
    )


def _live(abschnitt: dict[str, Any]) -> LiveConfig:
    vorgabe = LiveConfig()
    tick = float(abschnitt.get("tick_seconds", vorgabe.tick_seconds))
    if tick < 0.2:
        raise ConfigError(
            f"live.tick_seconds ist {tick} — mindestens 0.2, sonst laeuft der Pi heiss."
        )
    return LiveConfig(
        width=_zahl(abschnitt, "width", vorgabe.width),
        height=_zahl(abschnitt, "height", vorgabe.height),
        warmup_frames=_zahl(abschnitt, "warmup_frames", vorgabe.warmup_frames),
        tick_seconds=tick,
    )


def _abschnitt(roh: dict[str, Any], name: str, *, pflicht: bool = True) -> dict[str, Any]:
    wert = roh.get(name)
    if wert is None:
        if pflicht:
            raise ConfigError(f"Abschnitt '{name}:' fehlt.")
        return {}
    if not isinstance(wert, dict):
        raise ConfigError(f"Abschnitt '{name}:' muss eine Zuordnung sein.")
    return wert


def _pflicht(abschnitt: dict[str, Any], pfad: str) -> str:
    name = pfad.rsplit(".", 1)[-1]
    wert = abschnitt.get(name)
    if wert is None or str(wert).strip() == "":
        raise ConfigError(f"'{pfad}' fehlt.")
    return str(wert).strip()


def _zahl(abschnitt: dict[str, Any], name: str, vorgabe: int) -> int:
    wert = abschnitt.get(name, vorgabe)
    try:
        return int(wert)
    except (TypeError, ValueError) as error:
        raise ConfigError(f"'{name}' muss eine ganze Zahl sein, nicht '{wert}'.") from error


def _controls(roh: object) -> dict[str, int]:
    if roh is None:
        return {}
    if not isinstance(roh, dict):
        raise ConfigError("'camera.controls' muss eine Zuordnung von Name auf Zahl sein.")
    werte: dict[str, int] = {}
    for name, wert in roh.items():
        if wert is None or wert == "":
            continue
        try:
            werte[str(name)] = int(wert)
        except (TypeError, ValueError) as error:
            raise ConfigError(
                f"'camera.controls.{name}' muss eine ganze Zahl sein, nicht '{wert}'."
            ) from error
    return werte


def _uhrzeit(abschnitt: dict[str, Any], name: str) -> time | None:
    """Liest `"22:00"` — YAML kann daraus je nach Schreibweise auch schon ein `time` machen."""
    wert = abschnitt.get(name)
    if wert is None or wert == "":
        return None
    if isinstance(wert, time):
        return wert
    text = str(wert).strip()
    try:
        stunde, _, minute = text.partition(":")
        return time(int(stunde), int(minute or 0))
    except ValueError as error:
        raise ConfigError(
            f"'capture.{name}' muss eine Uhrzeit wie \"22:00\" sein, nicht '{wert}'."
        ) from error


def _spool(roh: dict[str, Any]) -> SpoolConfig:
    vorgabe = SpoolConfig()
    pfad = Path(str(roh.get("path", vorgabe.path)))
    return SpoolConfig(
        path=pfad,
        state_path=Path(str(roh.get("state_path", pfad.parent / "state"))),
        max_bytes=int(roh.get("max_bytes", vorgabe.max_bytes)),
        max_age_days=int(roh.get("max_age_days", vorgabe.max_age_days)),
        min_free_bytes=int(roh.get("min_free_bytes", vorgabe.min_free_bytes)),
    )


def _upload(roh: dict[str, Any]) -> UploadConfig:
    vorgabe = UploadConfig()
    return UploadConfig(
        connect_timeout_seconds=float(
            roh.get("connect_timeout_seconds", vorgabe.connect_timeout_seconds)
        ),
        request_timeout_seconds=float(
            roh.get("request_timeout_seconds", vorgabe.request_timeout_seconds)
        ),
        retry_initial_seconds=float(
            roh.get("retry_initial_seconds", vorgabe.retry_initial_seconds)
        ),
        retry_max_seconds=float(roh.get("retry_max_seconds", vorgabe.retry_max_seconds)),
        max_batch=int(roh.get("max_batch", vorgabe.max_batch)),
    )


def _heartbeat(roh: dict[str, Any]) -> HeartbeatConfig:
    vorgabe = HeartbeatConfig()
    return HeartbeatConfig(
        enabled=bool(roh.get("enabled", vorgabe.enabled)),
        interval_minutes=int(roh.get("interval_minutes", vorgabe.interval_minutes)),
    )


def _token(cloud_roh: dict[str, Any], *, basis: Path | None) -> str:
    """Holt den Token aus `token_file` — und prueft die Dateirechte (§24).

    `token` direkt in der YAML ist erlaubt, aber nicht empfohlen: dieselbe Datei traegt
    Pfade und Aufloesungen und wird darum gern herumgeschickt. Wer es doch tut, bekommt
    keine Warnung im Log — eine Warnung, die bei jedem Start erscheint, liest nach einer
    Woche niemand mehr; dass es nicht empfohlen ist, steht in der Beispielkonfiguration.
    """
    direkt = cloud_roh.get("token")
    datei = cloud_roh.get("token_file")
    if direkt and datei:
        raise ConfigError("cloud: entweder 'token' oder 'token_file', nicht beides.")
    if direkt:
        return str(direkt).strip()
    if not datei:
        raise ConfigError("cloud: 'token_file' fehlt (empfohlen) — oder 'token' setzen.")

    pfad = Path(str(datei))
    if not pfad.is_absolute() and basis is not None:
        pfad = basis / pfad
    try:
        rechte = pfad.stat().st_mode
    except OSError as error:
        raise ConfigError(f"cloud.token_file {pfad} nicht lesbar: {error}") from error

    if rechte & (stat.S_IRGRP | stat.S_IROTH | stat.S_IWGRP | stat.S_IWOTH):
        # **Abbruch, keine Warnung.** Ein Token, das die halbe Maschine lesen darf, ist
        # kein Geheimnis mehr; weiterzulaufen hiesse, den Zustand zu dulden, den §24
        # ausschliesst. Und der Fehler ist mit einem Befehl behoben.
        raise ConfigError(
            f"cloud.token_file {pfad} ist fuer Gruppe oder alle lesbar. §24 verlangt 0600:\n"
            f"  sudo chmod 0600 {pfad}"
        )

    token = pfad.read_text().strip()
    if not token:
        raise ConfigError(f"cloud.token_file {pfad} ist leer.")
    return token
