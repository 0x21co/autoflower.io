"""Der gemeinsame V4L2-Kern fuer USB-/UVC-Kameras (CAMERA_EDGE_NODE.md §26).

**Eine Wahrheit fuer V4L2-Verhalten**, benutzt von zwei Laufzeiten:

    motherplant_camera
            |
            +--> drivers/camera_v4l2.py   (Backend-Kameraplugin am Local Hub)
            |
            +--> motherplant_edge          (Camera Edge Node auf dem Raspberry Pi)

Was hier steht, kennt weder das Backend noch die Edge-Runtime — es kennt nur `v4l2-ctl`
und `/sys/class/video4linux`. Deshalb hat das Paket keine Abhaengigkeiten.

| Modul | Inhalt |
|-------|--------|
| `discovery` | welche Kameras da sind, und die **stabile Kennung** statt `/dev/videoX` |
| `controls` | Bildeinstellungen lesen, benennen und in der richtigen Reihenfolge setzen |
| `v4l2` | die Aufnahme: Argumentzeile, Warmlauf, Pruefung auf ein gueltiges JPEG |
"""

from motherplant_camera.discovery import VideoNode, diagnose, ensure_node, nodes, resolve
from motherplant_camera.v4l2 import Aufnahme, V4L2Error, capture

__all__ = [
    "Aufnahme",
    "V4L2Error",
    "VideoNode",
    "capture",
    "diagnose",
    "ensure_node",
    "nodes",
    "resolve",
]

__version__ = "0.1.0"
