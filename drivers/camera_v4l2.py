"""USB-/UVC-Kamera ueber V4L2 (Spec §26).

**Das V4L2-Wissen steht seit WP-215 nicht mehr hier, sondern in `motherplant_camera`**
(CAMERA_EDGE_NODE.md §26). Der Grund ist ein zweiter Abnehmer: der Raspberry Pi Camera
Edge Node (`edge/camera-node/`) betreibt dieselben Kameras mit denselben Regeln, nur ohne
Backend. Zwei Fassungen davon waeren zwei Wahrheiten darueber, welche Kamera welche ist
und in welcher Reihenfolge Automatikschalter fallen muessen — und die falsche Antwort auf
die zweite Frage faellt nur am ausgebrannten Bild auf.

Geteilt wird das Wissen, **nicht das Starten von Prozessen**: dieses Modul bleibt
durchgehend asynchron (`asyncio.create_subprocess_exec`), der Edge Node nimmt
`subprocess.run`. Beide Seiten bauen ihre Argumentzeile mit
`motherplant_camera.v4l2.capture_arguments()` und ihre Steuerungsgruppen mit
`motherplant_camera.controls.in_reihenfolge()`. Die Begruendung dieser Schnittstelle steht
im Kopf von `motherplant_camera/v4l2.py`.

Was der Kern mitbringt und warum:

- die **stabile Kennung** `046d:085e:7AC013F9:0` statt `/dev/video0` — der Kernel vergibt
  die Nummer beim Anstecken, die Seriennummer aendert sich nicht,
- die **Reihenfolge der Steuerungen** — eine laufende Automatik sperrt ihren Wert, und
  `v4l2-ctl` lehnt ihn dann **ohne Fehler** ab,
- die Pruefung auf ein gueltiges JPEG, weshalb nur `MJPG` zur Wahl steht: eine Kamera,
  die das nicht kann, liefert Rohdaten, und die als Bild weiterzureichen ergaebe eine
  Datei, die ueberall spaeter auffaellt, nur nicht hier (ADR-0009: der Inhalt
  entscheidet, nicht eine Behauptung des Treibers).

Kein `opencv-python`: das waere ein zweistelliges MB an gebundener libv4l/FFmpeg fuer
eine Aufgabe, die ein einzelner, gut getesteter Aufruf erledigt — dieselbe Entscheidung
wie bei `gnupg` im Backend-Image (`docker/Dockerfile.backend`).

Getestet gegen eine echte Logitech BRIO an `/dev/video0`: `v4l2-ctl --list-formats-ext`
zeigt MJPG bis 4096x2160, direkt als gueltiges JPEG (SOI/EOI prueft `file(1)` bestaetigt).
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path
from typing import Any

from core.clock import Clock
from core.errors import ConfigurationError, DriverError
from core.logging import get_logger
from media.camera import BaseCamera, CameraPlugin, DiscoveredCamera, Frame
from motherplant_camera import controls as ctrl
from motherplant_camera import discovery
from motherplant_camera import v4l2 as kern
from motherplant_camera.discovery import VideoNode

DRIVER_TYPE = "v4l2"

log = get_logger(__name__)

AUTOMATIK = ctrl.AUTOMATIK
"""Steuerungen, die andere sperren, solange sie eingeschaltet sind.

Liegt in `motherplant_camera.controls`, weil der Edge Node dieselbe Liste braucht. Hier
nur weitergegeben, damit bestehende Aufrufer sie unter dem gewohnten Namen finden.
"""

KLARTEXT = ctrl.KLARTEXT
WICHTIG = ctrl.WICHTIG

_TIMEOUT_S = kern.TIMEOUT_S
_DISCOVER_TIMEOUT_S = kern.DISCOVER_TIMEOUT_S
"""Kuerzer als eine Aufnahme: die Erkennung laeuft, waehrend jemand eine Seite oeffnet."""

SYSFS = discovery.SYSFS
"""Wo der Kernel seine Videogeraete auflistet.

**Ohne jede Docker-Konfiguration lesbar** — `/sys` ist in jedem Container eingehaengt.
Damit weiss der Hub, welche Kameras am Rechner haengen, wie sie heissen und welche
Geraetenummer sie haben, bevor irgendjemand etwas eintraegt.

Bleibt eine Variable **dieses** Moduls, obwohl gelesen wird, was der Kern kann: die
Testreihe setzt sie auf ein Wegwerf-Verzeichnis (`tests/test_camera_discovery.py`) und
prueft damit die sysfs-Auswertung ohne angeschlossene Hardware.
"""

_Node = VideoNode
"""Alter Name des Knotens, fuer bestehende Aufrufer und die Testreihe."""


class V4L2Camera(BaseCamera):
    """USB-Webcam ueber Video4Linux2.

    Konfiguration (`driver_config`):

    | Feld | Bedeutung |
    |------|-----------|
    | `camera` | stabile Kennung, z. B. `046d:085e:7AC013F9:0` (Pflicht) |
    | `device` | Geraetedatei, z. B. `/dev/video0` — Ausweichweg fuer einen festen Pfad |
    | `width` / `height` | Aufloesung in Pixeln (Default 1920x1080) |
    | `warmup_frames` | Verworfene Bilder vor der Aufnahme (Default 15, siehe unten) |

    Jede Aufnahme startet `v4l2-ctl` neu, statt eine Verbindung offen zu halten: eine
    UVC-Kamera erlaubt ohnehin meist nur einen aktiven Nutzer gleichzeitig, und ein
    Intervall von Minuten (Spec §26) macht den Prozessstart (< 1s) nicht zum Engpass.

    **Genau daraus folgt `warmup_frames`.** Eine Webcam, die frisch geoeffnet wird, hat
    ihre automatische Belichtung noch nicht eingeregelt. Bei einer Intervallaufnahme
    waere jedes Bild das erste — und damit dunkel oder ausgebrannt.
    """

    def __init__(
        self, camera_id: str, config: dict[str, Any], clock: Clock, **extra: object
    ) -> None:
        super().__init__(camera_id, config, clock, **extra)
        self._key = str(config.get("camera") or "").strip()
        self._device = str(config.get("device") or "").strip()
        if not self._key and not self._device:
            raise ConfigurationError(
                f"Kamera '{camera_id}': keine Kamera ausgewaehlt", camera_id=camera_id
            )
        self._width = int(config.get("width", kern.DEFAULT_WIDTH))
        self._height = int(config.get("height", kern.DEFAULT_HEIGHT))
        self._warmup = max(0, int(config.get("warmup_frames", kern.DEFAULT_WARMUP_FRAMES)))
        # Bildeinstellungen (WP-115). Kommen vom Aufrufer, nicht aus `config_schema`:
        # welche es gibt, weiss nur die angeschlossene Kamera.
        self._controls: dict[str, int] = ctrl.normalise(dict(config.get("controls") or {}))
        self._resolved = ""

    async def connect(self) -> None:
        """Sucht die Kamera **jedes Mal neu** und legt ihren Geraeteknoten an.

        **Nicht einmal beim Einrichten und dann nie wieder.** `/dev/video0` ist keine
        Eigenschaft der Kamera, sondern eine Reihenfolge: der Kernel vergibt die Nummer
        beim Anstecken. Wer umsteckt oder neu startet, findet dieselbe Kamera unter einer
        anderen Nummer — und ein gespeicherter Pfad zeigt ab da auf nichts.

        Gespeichert wird darum die **Identitaet** (`046d:085e:7AC013F9:0` — Hersteller,
        Modell, Seriennummer, Knoten), und der Pfad wird bei jeder Verbindung frisch
        gesucht.
        """
        self._resolved = self._device or ""
        if self._key:
            gefunden = _resolve(self._key)
            if gefunden is None:
                raise DriverError(
                    f"Kamera '{self.camera_id}': nicht gefunden ({self._key}). "
                    "Steckt sie noch am Rechner?"
                )
            self._resolved = gefunden

        if not os.path.exists(self._resolved):
            raise DriverError(
                f"Kamera '{self.camera_id}': '{self._resolved}' existiert nicht — Kabel "
                "geloest, oder dem Hub fehlt der Zugriff auf Videogeraete (siehe "
                "`device_cgroup_rules` in docker-compose.yml)?"
            )
        if not os.access(self._resolved, os.R_OK | os.W_OK):
            raise DriverError(
                f"Kamera '{self.camera_id}': keine Rechte auf '{self._resolved}' — der "
                "Hub-Prozess braucht Lese-/Schreibzugriff (Gruppe 'video')."
            )
        await super().connect()

    async def capture(self) -> Frame:
        self._require_connected()
        await self._apply_controls()
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "frame.jpg"
            await self._run_v4l2_ctl(
                *kern.capture_arguments(
                    self._resolved,
                    width=self._width,
                    height=self._height,
                    warmup_frames=self._warmup,
                    ziel=target,
                )
            )
            try:
                data = target.read_bytes()
            except OSError as error:
                raise DriverError(
                    f"Kamera '{self.camera_id}': kein Bild von '{self._resolved}' erhalten"
                ) from error
        try:
            kern.check_jpeg(data, device=self._resolved, width=self._width, height=self._height)
        except kern.V4L2Error as error:
            raise DriverError(f"Kamera '{self.camera_id}': {error}") from error
        return Frame(data=data, width=self._width, height=self._height)

    async def _apply_controls(self) -> None:
        """Setzt die Bildeinstellungen — **vor jeder Aufnahme, nicht einmal beim
        Einrichten** (WP-115).

        UVC-Kameras vergessen ihre Einstellungen beim Aus- und Einstecken und beim
        Neustart des Rechners. Ein „einmal eingerichtet und gut" waere eine Einstellung,
        die nach dem naechsten Stromausfall still verschwindet — und niemand wuesste,
        warum die Bilder wieder ausbrennen. Da der Treiber `v4l2-ctl` ohnehin je Aufnahme
        neu startet, kostet das Setzen nichts Zusaetzliches.

        **Die Reihenfolge ist der Kern**, und sie steht in
        `motherplant_camera.controls.in_reihenfolge()` — mit der Begruendung, warum ein
        Wert vor seinem Automatikschalter still verlorengeht.
        """
        for gruppe in ctrl.in_reihenfolge(self._controls):
            argument = ctrl.set_ctrl_argument(gruppe)
            try:
                await self._run_v4l2_ctl("-d", self._resolved, argument)
            except DriverError as error:
                # **Eine abgelehnte Einstellung darf die Aufnahme nicht verhindern.** Ein
                # Bild mit falscher Belichtung ist immer noch ein Bild; keines zu haben,
                # weil die Kamera eine von zwoelf Angaben nicht kennt, waere schlechter.
                # Sichtbar wird es trotzdem: der Aufruf steht im Log.
                log.warning(
                    "Kameraeinstellungen abgelehnt",
                    extra={
                        "kamera": self.camera_id,
                        "werte": argument.removeprefix("--set-ctrl="),
                        "fehler": str(error),
                    },
                )

    async def _run_v4l2_ctl(self, *args: str) -> None:
        try:
            process = await asyncio.create_subprocess_exec(
                "v4l2-ctl",
                *args,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as error:
            raise DriverError(
                "'v4l2-ctl' ist nicht installiert (Paket 'v4l-utils' im Backend-Image)."
            ) from error
        try:
            _, stderr = await asyncio.wait_for(process.communicate(), timeout=_TIMEOUT_S)
        except TimeoutError as error:
            process.kill()
            await process.wait()
            raise DriverError(
                f"Kamera '{self.camera_id}': '{self._resolved}' antwortete nicht innerhalb "
                f"von {_TIMEOUT_S:.0f}s"
            ) from error
        if process.returncode != 0:
            detail = stderr.decode(errors="replace").strip() or f"Exit {process.returncode}"
            raise DriverError(
                f"Kamera '{self.camera_id}': v4l2-ctl scheiterte an '{self._resolved}' ({detail})"
            )


def _nodes() -> list[_Node]:
    """Alle Videoknoten aus sysfs — die Auswertung selbst steht im Kern.

    Bleibt eine Funktion **dieses** Moduls, damit `SYSFS` oben wirksam ist und die
    Testreihe sie ersetzen kann.
    """
    return discovery.nodes(SYSFS)


def _ensure_node(node: _Node) -> bool:
    """Legt die Geraetedatei an, falls sie im Container fehlt (Begruendung im Kern)."""
    return discovery.ensure_node(node)


def _resolve(key: str) -> str | None:
    """Der jetzige Geraetepfad zu einer gespeicherten Kennung — oder `None`.

    Wird bei **jeder** Verbindung aufgerufen, nicht einmal beim Einrichten: genau darin
    liegt der Unterschied zu einem gespeicherten Pfad.

    Die Schleife steht hier und nicht im Kern, obwohl der sie auch hat: sie muss durch
    `_nodes` und `_ensure_node` **dieses** Moduls gehen, sonst wirken `SYSFS` und die
    Ersetzungen der Testreihe nicht. Doppelt ist damit ein Stringvergleich, nicht das
    V4L2-Wissen — die Kennung, das sysfs-Format und `mknod` liegen einmal, im Kern.
    """
    for node in _nodes():
        if node.key == key:
            if not _ensure_node(node):
                raise DriverError(
                    "Kamera erkannt, aber dem Hub fehlt der Zugriff auf Videogeraete "
                    f"({node.path}). Geräteverzeichnis und Berechtigungen prüfen."
                )
            return node.path
    return None


_parse_controls = ctrl.parse_controls
_sortierschluessel = ctrl.sortierschluessel
"""Auswertung von `--list-ctrls-menus`, unveraendert aus dem Kern."""


async def controls(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Welche Bildeinstellungen diese Kamera kennt — **gefragt, nicht geraten**.

    Die Wertebereiche unterscheiden sich zwischen Geräten erheblich (die Belichtungszeit
    der BRIO geht von 3 bis 2047, andere bis 10000), und ob es einen Fokus gibt, weiss
    man erst am Gerät. Eine feste Liste im `config_schema` wäre auf genau einer Kamera
    richtig.
    """
    key = str(config.get("camera") or "").strip()
    device = str(config.get("device") or "").strip()
    pfad = _resolve(key) if key else device
    if not pfad:
        return []
    ausgabe = await _run(["v4l2-ctl", "--device", pfad, "--list-ctrls-menus"])
    return _parse_controls(ausgabe) if ausgabe else []


async def discover() -> list[DiscoveredCamera]:
    """Findet angeschlossene Kameras — **ohne dass jemand etwas einrichten muss**.

    Gelesen wird `/sys/class/video4linux`, und das ist in jedem Container sichtbar. Der
    Benutzer waehlt in der Oberflaeche „Logitech BRIO" aus einer Liste; welche
    Geraetedatei dahintersteht, muss er nie erfahren.

    **Eine Webcam belegt mehrere Knoten** — die Logitech BRIO vier, und nur einer liefert
    Bilder. Deshalb wird jeder geprueft: nur wer **MJPG** fuehrt, ist brauchbar. Der Rest
    wird genannt, nicht verschwiegen: „ist da, liefert aber kein Bild" ist eine Auskunft,
    „ist nicht da" waere eine falsche.
    """
    gefunden: list[DiscoveredCamera] = []
    for node in _nodes():
        if not _ensure_node(node):
            gefunden.append(
                DiscoveredCamera(
                    driver_type=DRIVER_TYPE,
                    name=node.name,
                    config={"camera": node.key},
                    usable=False,
                    note="dem Hub fehlt der Zugriff auf Videogeraete",
                )
            )
            continue

        formate = await _formats(node.path)
        brauchbar = formate is not None and "MJPG" in formate
        gefunden.append(
            DiscoveredCamera(
                driver_type=DRIVER_TYPE,
                name=node.name if node.index == 0 else f"{node.name} (Knoten {node.index})",
                config={"camera": node.key},
                usable=brauchbar,
                note=None
                if brauchbar
                else "liefert kein Bild — meist ein Metadaten-Knoten derselben Kamera",
            )
        )
    return gefunden


def diagnose() -> str | None:
    """Warum wohl nichts gefunden wurde — oder `None`, wenn es etwas zu finden gab."""
    if _nodes():
        return None
    return (
        "Der Hub sieht kein Videogeraet. Haengt die Kamera am Rechner, und laeuft der "
        "Hub mit der Zugriffsregel fuer Videogeraete (`device_cgroup_rules` in "
        "docker/docker-compose.yml)?"
    )


async def _formats(device: str) -> str | None:
    """Die Formatliste eines Geraets, oder `None`, wenn es sich nicht befragen laesst."""
    return await _run(["v4l2-ctl", "--device", device, "--list-formats"])


async def _run(command: list[str]) -> str | None:
    """Ruft `v4l2-ctl` auf und gibt die Ausgabe zurueck — oder `None` bei jedem Fehler.

    **Bewusst ohne Ausnahme:** die Erkennung laeuft, waehrend jemand eine Seite oeffnet.
    Ein belegtes Geraet darf dabei keinen Fehler ergeben, sondern eine Kamera weniger.
    """
    try:
        process = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=_DISCOVER_TIMEOUT_S)
    except (OSError, TimeoutError):
        return None
    if process.returncode != 0:
        return None
    return stdout.decode(errors="replace")


CAMERA = CameraPlugin(
    driver_type=DRIVER_TYPE,
    factory=V4L2Camera,
    version="0.1.0",
    description="USB-/UVC-Webcam ueber Video4Linux2 (v4l2-ctl, Paket v4l-utils)",
    config_schema={
        # **Keine Geraetedatei mehr.** Die Oberflaeche zeigt eine Auswahlliste der
        # gefundenen Kameras; gespeichert wird ihre Kennung, und der Pfad wird bei jeder
        # Verbindung neu gesucht. `device` geht weiterhin, fuer den Fall, dass jemand
        # einen festen Pfad erzwingen will.
        "camera": {"type": "string", "required": True, "example": "046d:085e:7AC013F9:0"},
        "device": {"type": "string", "required": False, "example": "/dev/video0"},
        "width": {"type": "number", "default": kern.DEFAULT_WIDTH, "unit": "pixel"},
        "height": {"type": "number", "default": kern.DEFAULT_HEIGHT, "unit": "pixel"},
        "warmup_frames": {
            "type": "number",
            "default": kern.DEFAULT_WARMUP_FRAMES,
            "unit": "frames",
        },
    },
    discover=discover,
    controls=controls,
)
