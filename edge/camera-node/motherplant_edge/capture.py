"""Die Aufnahme auf dem Edge Node (CAMERA_EDGE_NODE.md §8, §9).

Eine duenne Schicht ueber `motherplant_camera` — **hier steht kein V4L2-Wissen** (§26).
Was hier steht, ist der Umgang mit einer Kamera, die nicht da ist: der Dienst laeuft
weiter und meldet es, statt zu enden.

Das ist einer der Hardware-Testfaelle aus §33: „Kamera beim Start nicht angeschlossen"
und „Kamera spaeter anschliessen". Ein Dienst, der beim Start ohne Kamera abbricht,
laesst sich nach dem Anstecken nur von Hand wiederbeleben — und `Restart=always` machte
daraus eine Neustartschleife im Journal.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from motherplant_camera import discovery
from motherplant_camera import v4l2 as kern

from motherplant_edge import simulation
from motherplant_edge.config import CameraConfig


class CameraMissingError(Exception):
    """Die konfigurierte Kamera ist gerade nicht angeschlossen."""


@dataclass(frozen=True, slots=True)
class Bild:
    """Ein aufgenommenes Bild mit dem Pfad, unter dem es gefunden wurde."""

    data: bytes
    width: int
    height: int
    device: str


def geraet(config: CameraConfig) -> str:
    """Der jetzige Geraetepfad — **bei jeder Aufnahme neu gesucht** (§8).

    Ein fest gespeicherter `/dev/videoX` ist nach einem Neustart oder einem Wechsel des
    USB-Ports die falsche Kamera oder keine. Gesucht wird darum nach der Kennung; ein
    ausdruecklich konfigurierter Pfad bleibt als Ausweichweg erlaubt (§8: „darf optional
    als Debug-/Fallback-Option erhalten bleiben").
    """
    if config.simuliert:
        return "simulation"
    if config.device_key:
        gefunden = discovery.resolve(config.device_key)
        if gefunden is None:
            hinweis = discovery.diagnose() or (
                f"Kein Videogeraet mit der Kennung {config.device_key}. "
                "Angeschlossene Kameras zeigt `motherplant-camera-edge --kameras`."
            )
            raise CameraMissingError(hinweis)
        return gefunden
    return config.device


def aufnehmen(config: CameraConfig) -> Bild:
    """Nimmt ein Bild auf, oder wirft `CameraMissingError` / `V4L2Error`.

    Die Bildeinstellungen gehen bei **jeder** Aufnahme mit (§9.4): UVC-Kameras vergessen
    sie beim Aus- und Einstecken und beim Neustart. Fuer Vergleichsaufnahmen und
    AI-Auswertung ist genau das der Punkt — zwei Bilder verschiedener Tage sind nur
    vergleichbar, wenn Belichtung, Fokus und Weissabgleich gleich waren.
    """
    if config.simuliert:
        return _simuliert(config)

    pfad = geraet(config)
    aufnahme = kern.capture(
        pfad,
        width=config.width,
        height=config.height,
        warmup_frames=config.warmup_frames,
        controls=config.controls,
        timeout_s=config.timeout_seconds,
    )
    return Bild(
        data=aufnahme.data,
        width=aufnahme.width,
        height=aufnahme.height,
        device=pfad,
    )


def verfuegbare_kameras() -> list[dict[str, object]]:
    """Was angeschlossen ist, mit Kennung und Brauchbarkeit — fuer die Einrichtung (§18).

    Phase 1 der Inbetriebnahme verlangt, dass jemand `device_key` in die Konfiguration
    schreibt. Diese Liste ist die Antwort auf „und woher nehme ich den?".

    **Eine Webcam belegt mehrere Knoten** — die Logitech BRIO vier, und nur einer liefert
    Bilder. Brauchbar ist, wer MJPG fuehrt; der Rest wird genannt und nicht verschwiegen.
    """
    gefunden: list[dict[str, object]] = []
    for node in discovery.nodes():
        formate = kern.formats(node.path) if discovery.ensure_node(node) else None
        gefunden.append(
            {
                "device_key": node.key,
                "name": node.name,
                "device": node.path,
                "usable": formate is not None and "MJPG" in formate,
            }
        )
    return gefunden


def _simuliert(config: CameraConfig) -> Bild:
    """Ein Bild ohne Kamera (Spec §49, CLAUDE.md §3a).

    Geht durch **denselben** Spool und **denselben** Upload wie eine echte Aufnahme. Nur
    die Herkunft der Bytes ist anders — alles danach ist der Ernstfall, und genau darum
    ist die Simulation eine Pruefung und keine Attrappe.
    """
    data = simulation.render(
        config.width,
        config.height,
        coverage=config.coverage,
        brightness=simulation.helligkeit_um(datetime.now().astimezone()),
    )
    return Bild(data=data, width=config.width, height=config.height, device="simulation")
