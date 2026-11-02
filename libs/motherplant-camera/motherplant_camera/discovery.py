"""Welche Kameras am Rechner haengen, und unter welchem Pfad sie gerade zu finden sind.

Herausgeloest aus `drivers/camera_v4l2.py` (CAMERA_EDGE_NODE.md §26): dieselbe
Kameraerkennung laeuft im Backend am Local Hub **und** auf dem Raspberry Pi Camera Edge
Node. Zwei Fassungen davon waeren zwei Wahrheiten darueber, welche Kamera welche ist —
und die Kennung ist genau der Teil, der stimmen muss, wenn nach einem Neustart wieder
dieselbe Kamera gemeint sein soll.

Gelesen wird `/sys/class/video4linux`. Das braucht keine Rechte am Geraet selbst und ist
auch in einem Container sichtbar.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

SYSFS = Path("/sys/class/video4linux")
"""Wo der Kernel seine Videogeraete auflistet.

**Ohne jede Docker-Konfiguration lesbar** — `/sys` ist in jedem Container eingehaengt.
Damit weiss der Hub, welche Kameras am Rechner haengen, wie sie heissen und welche
Geraetenummer sie haben, bevor irgendjemand etwas eintraegt.
"""


@dataclass(frozen=True, slots=True)
class VideoNode:
    """Ein Videoknoten, so wie der Kernel ihn beschreibt."""

    node: str
    name: str
    major: int
    minor: int
    key: str
    index: int

    @property
    def path(self) -> str:
        return str(Path(os.environ.get("MOTHERPLANT_CAMERA_DEVICE_ROOT", "/dev")) / self.node)


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


def nodes(sysfs: Path | None = None) -> list[VideoNode]:
    """Alle Videoknoten aus sysfs, mit Namen und stabiler Kennung.

    **Die Kennung ist der Kern dieses Moduls.** Sie lautet
    `046d:085e:7AC013F9:0` — Hersteller, Modell, Seriennummer, Knotennummer. Sie steht
    in der Konfiguration einer Kamera, und der Geraetepfad wird bei jeder Verbindung
    daraus neu gesucht.

    Der Grund ist der Fehler, aus dem dieses Paket entstand: `/dev/video0` ist keine
    Eigenschaft der Kamera, sondern eine Reihenfolge. Wer die Kamera in einen anderen
    USB-Port steckt, findet sie als `/dev/video2` wieder — die Seriennummer aendert sich
    nicht.

    Hat ein Geraet keine Seriennummer (billige Module haben oft keine), tritt die
    Knotennummer an ihre Stelle. Dann ist die Kennung nicht mehr portfest, und das ist
    ehrlicher als eine erfundene Eindeutigkeit.

    `sysfs` ist nur fuer Tests da: ein nachgebauter Verzeichnisbaum laesst die Erkennung
    ohne angeschlossene Hardware pruefen. Im Betrieb bleibt es bei `/sys`.
    """
    wurzel = sysfs if sysfs is not None else SYSFS
    if not wurzel.is_dir():
        return []

    gefunden: list[VideoNode] = []
    for eintrag in sorted(wurzel.iterdir(), key=lambda item: item.name):
        dev = _read(eintrag / "dev")
        if ":" not in dev:
            continue
        major, _, minor = dev.partition(":")

        usb = (eintrag / "device").resolve().parent
        vendor = _read(usb / "idVendor")
        product = _read(usb / "idProduct")
        serial = _read(usb / "serial")
        index = _read(eintrag / "index") or "0"

        kennung = ":".join(
            teil for teil in (vendor, product, serial or eintrag.name, index) if teil
        )
        gefunden.append(
            VideoNode(
                node=eintrag.name,
                name=_read(eintrag / "name") or eintrag.name,
                major=int(major),
                minor=int(minor),
                key=kennung,
                index=int(index) if index.isdigit() else 0,
            )
        )
    return gefunden


def ensure_node(node: VideoNode) -> bool:
    """Legt die Geraetedatei an, falls sie im Container fehlt.

    **Das ist der Schritt, der die Handarbeit ersetzt.** Docker reicht Geraete sonst nur
    ueber eine `devices:`-Zeile durch — mit festem Pfad, festgelegt vor dem Start, also
    genau das, was bei einer wechselnden Nummer nicht funktioniert. Mit der
    Zugriffsregel `c 81:* rmw` (siehe `docker-compose.yml`) darf der Hub jedes
    Videogeraet oeffnen; die Datei dazu legt er sich selbst an.

    Auf dem Camera Edge Node laeuft der Dienst nicht im Container, und dort ist die Datei
    immer schon da — der Zweig kostet nichts und die Alternative waere ein zweiter
    Codepfad je Laufzeit.

    `False`, wenn das nicht geht — dann fehlt die Berechtigung, und der Aufrufer sagt
    das, statt es zu verschweigen.
    """
    ziel = Path(node.path)
    if ziel.exists():
        return True
    try:
        os.mknod(ziel, 0o600 | stat.S_IFCHR, os.makedev(node.major, node.minor))
    except OSError:
        return False
    return True


def resolve(key: str, sysfs: Path | None = None) -> str | None:
    """Der jetzige Geraetepfad zu einer gespeicherten Kennung — oder `None`.

    Wird bei **jeder** Verbindung aufgerufen, nicht einmal beim Einrichten: genau darin
    liegt der Unterschied zu einem gespeicherten Pfad.
    """
    for node in nodes(sysfs):
        if node.key == key:
            return node.path if ensure_node(node) else None
    return None


def diagnose(sysfs: Path | None = None) -> str | None:
    """Warum wohl nichts gefunden wurde — oder `None`, wenn es etwas zu finden gab."""
    if nodes(sysfs):
        return None
    return (
        "Kein Videogeraet sichtbar. Haengt die Kamera am Rechner, und darf der Prozess "
        "auf Videogeraete zugreifen (Gruppe 'video', im Container "
        "`device_cgroup_rules`)?"
    )
