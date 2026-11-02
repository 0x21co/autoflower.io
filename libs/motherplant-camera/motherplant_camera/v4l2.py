"""Die Aufnahme selbst: welche Argumente `v4l2-ctl` bekommt, und was ein Ergebnis
gueltig macht.

Herausgeloest aus `drivers/camera_v4l2.py` (CAMERA_EDGE_NODE.md §26).

**Was hier geteilt wird, ist das Wissen ueber V4L2 — nicht das Starten von Prozessen.**
Die Argumentzeile, die Reihenfolge der Steuerungen (`controls.in_reihenfolge`), die
Warmlaufphase und die Pruefung, ob wirklich ein JPEG herauskam: das ist der Teil, der auf
beiden Seiten gleich sein muss, und der Teil, an dem Fehler teuer sind.

Das Starten des Prozesses bleibt jeder Laufzeit selbst ueberlassen. Das Backend ist
durchgehend asynchron und behaelt seinen `asyncio`-Aufruf; der Camera Edge Node ist eine
Schleife mit einer Aufnahme pro Stunde und nimmt `subprocess.run`. Beide gehen durch
`capture_arguments()`, und damit ist die eine Wahrheit dort, wo sie hingehoert. Der
Versuch, auch noch den Prozessstart zu vereinheitlichen, haette dem Backend eine
Aufnahme im Thread aufgezwungen, um dem Edge Node eine `asyncio`-Schleife zu ersparen,
die er nicht braucht.
"""

from __future__ import annotations

import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from motherplant_camera import controls as ctrl

TIMEOUT_S = 10.0
"""Zeitgrenze fuer einen `v4l2-ctl`-Aufruf."""

DISCOVER_TIMEOUT_S = 4.0
"""Kuerzer als eine Aufnahme: die Erkennung laeuft, waehrend jemand eine Seite oeffnet."""

DEFAULT_WIDTH = 1920
DEFAULT_HEIGHT = 1080
DEFAULT_WARMUP_FRAMES = 15
"""Verworfene Bilder vor der Aufnahme.

Eine Webcam, die frisch geoeffnet wird, hat ihre automatische Belichtung noch nicht
eingeregelt — das erste Bild ist dunkel oder ausgebrannt. Bei einem Intervall von Minuten
kostet das Verwerfen einiger Bilder nichts und ist der Unterschied zwischen brauchbaren
und unbrauchbaren Aufnahmen.
"""


class V4L2Error(Exception):
    """Die Aufnahme kam nicht zustande.

    Eigene Ausnahme und nicht die `DriverError` des Backends: der Kern kennt das Backend
    nicht. Der Treiber uebersetzt sie an seiner Grenze, der Edge Node behandelt sie
    selbst.
    """


@dataclass(frozen=True, slots=True)
class Aufnahme:
    """Ein Bild, wie es vom Geraet kam — **nicht neu kodiert**."""

    data: bytes
    width: int
    height: int


def capture_arguments(
    device: str, *, width: int, height: int, warmup_frames: int, ziel: Path
) -> list[str]:
    """Die Argumentzeile fuer eine einzelne Aufnahme.

    `MJPG` ist die einzige Wahl, und das ist Absicht (ADR-0009: der Inhalt entscheidet,
    nicht eine Behauptung des Treibers). Jede UVC-Webcam, die das nicht unterstuetzt,
    liefert stattdessen ein Rohformat (YUYV o.ae.), dessen Bytes kein gueltiges JPEG
    waeren — das faengt `check_jpeg()` ab, statt ein kaputtes Bild weiterzureichen.

    Das Ergebnis wird **nicht neu kodiert oder umbenannt**: es geht so weiter, wie es vom
    Geraet kommt.
    """
    return [
        "-d",
        device,
        f"--set-fmt-video=width={width},height={height},pixelformat=MJPG",
        "--stream-mmap=3",
        f"--stream-skip={max(0, warmup_frames)}",
        "--stream-count=1",
        f"--stream-to={ziel}",
    ]


def check_jpeg(data: bytes, *, device: str, width: int, height: int) -> None:
    """Wirft, wenn das nicht die ersten Bytes eines JPEG sind.

    Die Pruefung ist der Grund, warum oben nur `MJPG` zur Wahl steht: eine Kamera, die
    das Format in dieser Aufloesung nicht kann, liefert Rohdaten — und die als Bild
    weiterzureichen ergaebe eine Datei, die ueberall spaeter auffaellt, nur nicht hier.
    """
    if not data:
        raise V4L2Error(f"'{device}' lieferte keine Daten")
    if not data.startswith(b"\xff\xd8"):
        raise V4L2Error(
            f"'{device}' lieferte kein JPEG bei {width}x{height} — unterstuetzt das "
            f"Geraet MJPG in dieser Aufloesung? `v4l2-ctl --list-formats-ext -d "
            f"{device}` zeigt die moeglichen Werte."
        )


def capture(
    device: str,
    *,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    warmup_frames: int = DEFAULT_WARMUP_FRAMES,
    controls: dict[str, int] | None = None,
    timeout_s: float = TIMEOUT_S,
) -> Aufnahme:
    """Nimmt ein Bild auf — synchron, fuer den Camera Edge Node.

    Die Bildeinstellungen werden **vor jeder Aufnahme** gesetzt, nicht einmal beim
    Einrichten: UVC-Kameras vergessen sie beim Aus- und Einstecken und beim Neustart des
    Rechners. Da `v4l2-ctl` ohnehin je Aufnahme neu startet, kostet das nichts.
    """
    if controls:
        _apply_controls(device, controls, timeout_s=timeout_s)

    with tempfile.TemporaryDirectory() as tmpdir:
        ziel = Path(tmpdir) / "frame.jpg"
        _run(
            capture_arguments(
                device, width=width, height=height, warmup_frames=warmup_frames, ziel=ziel
            ),
            timeout_s=timeout_s,
            device=device,
        )
        try:
            data = ziel.read_bytes()
        except OSError as error:
            raise V4L2Error(f"kein Bild von '{device}' erhalten") from error

    check_jpeg(data, device=device, width=width, height=height)
    return Aufnahme(data=data, width=width, height=height)


def _apply_controls(device: str, controls: dict[str, int], *, timeout_s: float) -> None:
    """Setzt die Einstellungen in Gruppen — Automatik zuerst (siehe `controls`-Modul).

    **Eine abgelehnte Einstellung darf die Aufnahme nicht verhindern.** Ein Bild mit
    falscher Belichtung ist immer noch ein Bild; keines zu haben, weil die Kamera eine von
    zwoelf Angaben nicht kennt, waere schlechter. Der Aufrufer erfaehrt es ueber die
    zurueckgegebene Liste und schreibt es ins Log.
    """
    for gruppe in ctrl.in_reihenfolge(controls):
        try:
            _run(
                ["-d", device, ctrl.set_ctrl_argument(gruppe)],
                timeout_s=timeout_s,
                device=device,
            )
        except V4L2Error as error:
            raise AbgelehnteEinstellungError(str(error), gruppe=gruppe) from error


class AbgelehnteEinstellungError(V4L2Error):
    """Die Kamera hat eine Gruppe Einstellungen nicht angenommen.

    Eigene Klasse, damit der Aufrufer sie von „keine Aufnahme moeglich" unterscheiden und
    fortfahren kann.
    """

    def __init__(self, message: str, *, gruppe: dict[str, int]) -> None:
        super().__init__(message)
        self.gruppe = gruppe


def _run(args: list[str], *, timeout_s: float, device: str) -> str:
    try:
        # Feste Argumentliste ohne Shell: der Geraetepfad kommt aus `discovery`, nie
        # aus einer Eingabe.
        process = subprocess.run(
            ["v4l2-ctl", *args],
            capture_output=True,
            timeout=timeout_s,
            check=False,
        )
    except FileNotFoundError as error:
        raise V4L2Error("'v4l2-ctl' ist nicht installiert (Paket 'v4l-utils').") from error
    except subprocess.TimeoutExpired as error:
        raise V4L2Error(f"'{device}' antwortete nicht innerhalb von {timeout_s:.0f}s") from error
    if process.returncode != 0:
        detail = process.stderr.decode(errors="replace").strip() or f"Exit {process.returncode}"
        raise V4L2Error(f"v4l2-ctl scheiterte an '{device}' ({detail})")
    return process.stdout.decode(errors="replace")


def read_controls(device: str, *, timeout_s: float = DISCOVER_TIMEOUT_S) -> list[dict[str, object]]:
    """Welche Bildeinstellungen dieses Geraet kennt — gefragt, nicht geraten."""
    try:
        ausgabe = _run(
            ["--device", device, "--list-ctrls-menus"], timeout_s=timeout_s, device=device
        )
    except V4L2Error:
        return []
    return ctrl.parse_controls(ausgabe)


def formats(device: str, *, timeout_s: float = DISCOVER_TIMEOUT_S) -> str | None:
    """Die Formatliste eines Geraets, oder `None`, wenn es sich nicht befragen laesst."""
    try:
        return _run(["--device", device, "--list-formats"], timeout_s=timeout_s, device=device)
    except V4L2Error:
        return None
