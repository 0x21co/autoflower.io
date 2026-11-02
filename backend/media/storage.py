"""Die Bildablage im Dateisystem (ADR-0009).

**Diese Datei ist der einzige Ort im Projekt, der einen Pfad kennt.** Kein Endpunkt, kein
Modell und keine Automation bildet Pfade selbst — sonst gäbe es zwei Wahrheiten darüber,
wo ein Bild liegt, und ein Wechsel der Ablage (etwa auf einen Objektspeicher für einen
späteren Cloud-Tarif, F-005) wäre eine Suche durch das ganze Projekt.

**Die Reihenfolge ist die eigentliche Arbeit.** ADR-0009 kauft mit dieser Ablage einen
echten Preis ein: Datenbank und Volume können auseinanderlaufen. Er wird hier bezahlt.

- **Schreiben: erst die Datei, dann die Zeile.** Scheitert die Zeile, wird die Datei
  wieder entfernt (`discard`). Bleibt sie doch liegen, ist sie Müll und wird als Waise
  gefunden — es gibt nie eine Zeile, die ein Bild verspricht, das nicht da ist.
- **Löschen: erst die Zeile, dann die Datei.** Scheitert die Datei, wird das geloggt.
  Ein liegengebliebenes Bild ist harmlos, eine fehlende Zeile wäre Verlust.

Die umgekehrte Reihenfolge wäre in beiden Fällen die bequemere und in beiden die
falsche.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core import usb_storage
from core.config import Settings
from core.logging import get_logger
from media.models import ImageFormat

log = get_logger(__name__)


def resolve_root(settings: Settings, now: datetime) -> tuple[Path | None, str]:
    """Wohin Kamerabilder **gerade** gehören — intern oder der geteilte USB-Stick (WP-515).

    Dieselbe Haltung wie beim Backup-Ziel (`usb_storage.target_directory`): ist USB
    gewählt und der Stick nicht bereit, wird **nicht** stillschweigend intern abgelegt.
    `(None, Grund)` dann, sonst `(Pfad, "")`.
    """
    if settings.media_target == "internal":
        return settings.media_root, ""
    return usb_storage.media_directory(settings.usb_agent_dir, settings.backup_usb_dir, now)


def build_store(settings: Settings, now: datetime) -> tuple[ImageStore | None, str]:
    """Baut die Bildablage mit dem gerade gültigen Wurzelverzeichnis, oder nennt den Grund,
    warum keine da ist (WP-515: Ziel ist USB, aber der Stick fehlt)."""
    root, problem = resolve_root(settings, now)
    if root is None:
        return None, problem
    return ImageStore(settings, root=root), ""


class ImageRejectedError(Exception):
    """Das Bild wird nicht angenommen — mit einem Grund, der dem Absender hilft.

    Eigene Ausnahme und kein `HTTPException`: die Ablage weiss nichts von HTTP. Der
    Endpunkt übersetzt.
    """


class ImageTooLargeError(ImageRejectedError):
    """Das Bild ist zu gross — abgegrenzt von „kein erkennbares Bild" (WP-216).

    Beides ist eine Ablehnung, aber die Antwort ist eine andere: „zu gross" ist 413 und
    trifft eine Grenze, die in der Konfiguration steht; „unbekanntes Format" ist 422 und
    trifft den Inhalt. Der Unterschied ist eine eigene Klasse und **kein Vergleich des
    Fehlertextes** — ein umformulierter Satz darf keinen Statuscode umschalten.
    """


@dataclass(frozen=True)
class Probe:
    """Was sich aus den ersten Bytes einer Datei sicher sagen lässt."""

    image_format: ImageFormat
    width: int | None
    height: int | None


def probe_format(data: bytes) -> Probe:
    """Erkennt Format und Größe **am Inhalt**.

    Eine Dateiendung ist eine Behauptung des Absenders, und ein `Content-Type` ebenso.
    Beides ist frei wählbar; die ersten Bytes einer Datei sind es nicht.

    Die Abmessungen sind ein Nebenprodukt und **dürfen fehlen**: sie werden für die
    Anzeige gebraucht, nicht für die Richtigkeit. Ein exotisches, aber gültiges JPEG,
    dessen Größe hier nicht gefunden wird, ist ein Bild ohne Abmessungen — kein
    abgelehntes Bild. Ein Parser, der an einer Nebeninformation scheitert und deswegen
    die Aufnahme verwirft, wäre die falsche Strenge.

    Bewusst ohne Pillow: die Formaterkennung braucht keine Bibliothek, und eine
    Bildbibliothek an einem öffentlichen Endpunkt ist eine grosse Angriffsfläche für
    eine kleine Aufgabe. Wenn Computer Vision (§27) kommt, bringt sie ihre eigene mit —
    dann für Bilder, die diese Prüfung schon bestanden haben.
    """
    if data[:3] == b"\xff\xd8\xff":
        return Probe(ImageFormat.JPEG, *_jpeg_size(data))
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return Probe(ImageFormat.PNG, *_png_size(data))
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return Probe(ImageFormat.WEBP, *_webp_size(data))

    raise ImageRejectedError(
        "Unbekanntes Format. Erlaubt sind JPEG, PNG und WebP — geprüft am Inhalt der "
        "Datei, nicht an ihrem Namen."
    )


def _png_size(data: bytes) -> tuple[int | None, int | None]:
    """PNG trägt die Größe im IHDR-Chunk, immer an derselben Stelle."""
    if len(data) < 24:
        return None, None
    width, height = struct.unpack(">II", data[16:24])
    return int(width), int(height)


def _jpeg_size(data: bytes) -> tuple[int | None, int | None]:
    """JPEG ist eine Folge von Segmenten; die Größe steht im SOF-Segment.

    Nicht jedes JPEG lässt sich so lesen — dann bleibt die Größe offen, siehe `probe`.
    """
    index = 2
    while index + 9 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        # SOF0..SOF15, ausser den vier, die keine Rahmenkopfe sind (DHT, JPG, DAC, RST).
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[index + 5 : index + 9])
            return int(width), int(height)
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        length = struct.unpack(">H", data[index + 2 : index + 4])[0]
        index += 2 + length
    return None, None


def _webp_size(data: bytes) -> tuple[int | None, int | None]:
    """WebP hat drei Varianten (VP8, VP8L, VP8X) mit je eigener Kodierung der Größe."""
    chunk = data[12:16]
    if chunk == b"VP8 " and len(data) >= 30:
        width, height = struct.unpack("<HH", data[26:30])
        return int(width & 0x3FFF), int(height & 0x3FFF)
    if chunk == b"VP8L" and len(data) >= 25:
        bits = int.from_bytes(data[21:25], "little")
        return int((bits & 0x3FFF) + 1), int(((bits >> 14) & 0x3FFF) + 1)
    if chunk == b"VP8X" and len(data) >= 30:
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return width, height
    return None, None


class ImageStore:
    """Die Ablage, gebunden an eine Konfiguration.

    Eine Klasse und kein Modul mit `get_settings()`: die Ablage muss in Tests auf ein
    Wegwerf-Verzeichnis zeigen. Ein Modul, das sich seine Konfiguration selbst holt,
    hätte in der Testreihe ins echte `/data/media` geschrieben — und niemand hätte es
    gemerkt, weil der Test trotzdem grün ist. Dieselbe Falle hat in diesem Projekt schon
    zweimal zugeschlagen (Zeitzone, Node-Token), beide Male über Werte, die aus der
    Umgebung kamen.

    Die Endpunkte bauen den Store aus `context.settings`, nicht aus dem Modulzustand.

    **`root` ist ein optionaler Überschreiber** (WP-515): ohne ihn gilt `settings.media_root`
    wie bisher. Wer das aktuell gültige Ziel braucht (intern oder der geteilte USB-Stick,
    `settings.media_target`), benutzt `build_store()` statt den Konstruktor direkt — der
    kennt auch den Fall, dass das Ziel gerade nicht erreichbar ist.
    """

    def __init__(self, settings: Settings, *, root: Path | None = None) -> None:
        self._root = root if root is not None else settings.media_root
        self._max_bytes = int(settings.max_image_mb * 1024 * 1024)
        self._max_mb = settings.max_image_mb
        self._zone = settings.zone

    @property
    def root(self) -> Path:
        return self._root

    def check_size(self, data: bytes) -> None:
        """Prüft die Größenbegrenzung und nennt beide Zahlen.

        „Zu gross" ohne Zahlen lässt den Absender raten. Und der Wert steht in der
        Konfiguration, nicht im Code — Grenzen werden in diesem Projekt nie hartcodiert.
        """
        if not data:
            raise ImageRejectedError("Leere Datei.")
        if len(data) > self._max_bytes:
            raise ImageTooLargeError(
                f"Bild ist {len(data) / 1024 / 1024:.1f} MB gross, erlaubt sind "
                f"{self._max_mb:.0f} MB (MOTHERPLANT_MAX_IMAGE_MB)."
            )

    def relative_path(self, image_id: str, captured_at: datetime, image_format: ImageFormat) -> str:
        """Bildet den relativen Pfad — **aus ID und Datum, nie aus einer Eingabe**.

        Nach Datum gegliedert, weil ein Timelapse und eine Aufbewahrungsregel beide nach
        Tagen arbeiten und ein Verzeichnis mit 100.000 Dateien niemand mehr ansieht.

        Der Tag ist **Ortszeit**: „die Bilder von gestern" meint den Kalendertag der
        Anlage, nicht den in UTC. In Mitteleuropa liegt sonst jede Aufnahme zwischen
        22:00 und 24:00 im Verzeichnis des Folgetags.
        """
        day = captured_at.astimezone(self._zone)
        return f"{day:%Y/%m/%d}/{image_id}.{image_format.value}"

    def write(self, relative: str, data: bytes) -> Path:
        """Legt die Datei ab. Wird **vor** der Datenbankzeile gerufen."""
        target = self._root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return target

    def discard(self, relative: str) -> None:
        """Nimmt eine Datei zurück, deren Zeile nicht zustande kam.

        Schlägt auch das fehl, bleibt eine Waise liegen — der harmlose Ausgang, und
        `GET /images/orphans` findet sie.
        """
        self._unlink(relative, "Verwaiste Bilddatei konnte nicht entfernt werden")

    def remove(self, relative: str) -> None:
        """Löscht die Datei. Wird **nach** dem Löschen der Zeile gerufen."""
        self._unlink(relative, "Bilddatei konnte nicht geloescht werden")

    def _unlink(self, relative: str, message: str) -> None:
        try:
            (self._root / relative).unlink(missing_ok=True)
        except OSError as error:
            # Nicht weiterwerfen: die Zeile ist weg, das Bild gilt als gelöscht. Ein
            # Fehler hier ist ein liegengebliebenes Byte-Häufchen, kein Datenverlust.
            log.warning(message, extra={"pfad": relative, "fehler": str(error)})

    def read(self, relative: str) -> bytes | None:
        """Liest eine Datei. `None`, wenn sie fehlt — der Endpunkt macht daraus 410."""
        try:
            return (self._root / relative).read_bytes()
        except OSError:
            return None

    def stored_files(self) -> set[str]:
        """Alle Dateien im Volume, als relative Pfade.

        Nur für die Waisensuche. **Kein Endpunkt listet Bilder hierüber** — die Wahrheit
        darüber, welche Bilder es gibt, steht in der Datenbank (ADR-0009).
        """
        if not self._root.exists():
            return set()
        return {
            str(path.relative_to(self._root))
            for path in self._root.rglob("*")
            if path.is_file() and ".grow-deletions" not in path.relative_to(self._root).parts
        }

    def used_bytes(self) -> int:
        """Wie viel Platz die Bildablage belegt.

        Gerechnet über die Dateien und nicht über `size_bytes` in der Datenbank: gefragt ist,
        was auf der Platte liegt, und dazu gehören auch Waisen (ADR-0009). Eine Warnung, die
        Dateien übersieht, die niemand mehr kennt, warnt zu spät.
        """
        if not self._root.exists():
            return 0
        return sum(path.stat().st_size for path in self._root.rglob("*") if path.is_file())
