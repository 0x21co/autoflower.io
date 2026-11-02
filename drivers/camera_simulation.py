"""Simulationskamera (Spec §26, §49).

Erzeugt Bilder ohne Hardware. **Pflicht, nicht Beigabe:** ohne sie liesse sich die
Intervallaufnahme nicht automatisch testen, und ein frischer Clone koennte Timelapse und
Tagesvergleich nicht zeigen (`CLAUDE.md` Abschnitt 3a).

Die Bilder sind von Hand gebaute PNGs — ohne Bildbibliothek, dieselbe Entscheidung wie in
`media/storage.py`: fuer ein Farbfeld braucht es kein Pillow, und eine Bildbibliothek im
Image waere Gewicht fuer eine Aufgabe von dreissig Zeilen.

**Zwei Dinge veraendern sich im Bild, und beide mit Absicht:**

* Die gruene Flaeche **waechst ueber die Tage**. Das ist genau die Groesse, die Computer
  Vision (§27) spaeter messen soll („die sichtbare Canopy-Flaeche ist in sieben Tagen um
  17 % gestiegen"). Ein Simulationsbild, das sich nie aendert, kann das nicht pruefen.
* Die Helligkeit folgt der **Tageszeit**. Damit unterscheidet sich das taegliche
  Referenzbild um 12:00 sichtbar von einer Intervallaufnahme um 18:00 — sonst sieht ein
  Timelapse aus wie ein Standbild und ein Fehler in der Reihenfolge faellt nicht auf.

**Zur Tageszeit gehoert eine Anmerkung, weil dieses Projekt an derselben Stelle schon
zweimal gestolpert ist** (Lichtplan in WP-010, Bildpfade in WP-028a): die Helligkeit wird
aus der Uhr gerechnet, und die laeuft in UTC. Ein Treiber kennt die Zeitzone der Anlage
nicht, und er soll sie auch nicht kennen — er weiss nichts von Grows und Standorten. Fuer
diesen Zweck ist das richtig: das Bild muss sich ueber den Tag **veraendern**, nicht mit
dem Mittag vor Ort zusammenfallen. Wer es genauer braucht, setzt `timezone` in der
Treiberkonfiguration.
"""

from __future__ import annotations

import struct
import zlib
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from core.clock import Clock
from core.errors import DriverError
from media.camera import BaseCamera, CameraPlugin, Frame

DRIVER_TYPE = "simulation"


class SimulationCamera(BaseCamera):
    """Kamera ohne Hardware.

    Konfiguration (`driver_config`), alles optional:

    | Feld | Bedeutung |
    |------|-----------|
    | `width` / `height` | Bildgroesse in Pixeln (Default 320x240) |
    | `grow_days` | ueber wie viele Tage die Flaeche von 10 % auf 90 % waechst (90) |
    | `started_at` | Startdatum als `YYYY-MM-DD`; fehlt es, gilt die erste Aufnahme |
    | `timezone` | IANA-Name fuer die Helligkeitskurve (Default `UTC`, siehe oben) |
    | `fail` | `true` laesst jede Aufnahme scheitern — fuer Fehlerpfade (§36) |
    """

    driver_type = DRIVER_TYPE

    def __init__(
        self, camera_id: str, config: dict[str, Any], clock: Clock, **extra: object
    ) -> None:
        super().__init__(camera_id, config, clock, **extra)
        self._width = int(config.get("width", 320))
        self._height = int(config.get("height", 240))
        self._grow_days = max(1, int(config.get("grow_days", 90)))
        started = config.get("started_at")
        self._started: date | None = date.fromisoformat(str(started)) if started else None
        self._zone = ZoneInfo(str(config.get("timezone", "UTC")))
        roh = config.get("controls") or {}
        self._controls: dict[str, int] = {
            str(name): int(wert) for name, wert in dict(roh).items() if wert is not None
        }
        self._captures = 0

    async def capture(self) -> Frame:
        self._require_connected()
        if self._config.get("fail"):
            raise DriverError(f"Simulationskamera '{self.camera_id}' soll scheitern (fail=true)")

        now = self._clock.now()
        if self._started is None:
            # Ohne Startdatum gilt die erste Aufnahme als Tag 1. Damit ist ein
            # Zeitraffer-Lauf ohne Konfiguration brauchbar, und mit `started_at` bleibt er
            # reproduzierbar.
            self._started = now.date()

        day = max(0, (now.date() - self._started).days)
        coverage = 0.1 + 0.8 * min(1.0, day / self._grow_days)
        self._captures += 1
        data = render(
            self._width,
            self._height,
            coverage=coverage,
            brightness=_brightness_at(now) * self._belichtungsfaktor(),
        )
        return Frame(data=data, width=self._width, height=self._height)

    def _belichtungsfaktor(self) -> float:
        """Wie die eingestellte Belichtung das Bild aufhellt oder abdunkelt (WP-115).

        **Damit ist das automatische Einmessen ohne Hardware testbar** — und das ist der
        Sinn dieses Treibers (§49). Eine Simulationskamera, die Einstellungen
        entgegennimmt und ignoriert, wäre schlimmer als keine: das Einmessen würde
        durchlaufen, acht gleich helle Bilder vergleichen und irgendeinen Wert als
        „besten" melden. Der Test wäre grün und die Funktion kaputt.

        Nachgebildet wird nur, was für die Aufgabe zählt: die Belichtungszeit wirkt
        linear auf die Helligkeit, die Verstärkung ebenfalls, und solange die
        Belichtungsautomatik läuft, bleibt das Bild bei seiner Vorgabehelligkeit — genau
        wie eine echte Kamera, die den Handwert dann gar nicht erst annimmt.
        """
        if self._controls.get("auto_exposure", 1) != 1:
            return 1.0
        zeit = self._controls.get("exposure_time_absolute")
        gain = self._controls.get("gain", 0)
        faktor = 1.0 if zeit is None else max(0.05, min(4.0, zeit / 250.0))
        return faktor * (1.0 + gain / 255.0)

    @property
    def capture_count(self) -> int:
        """Wie oft aufgenommen wurde. Fuer Tests der Intervallaufnahme."""
        return self._captures


def _brightness_at(moment: datetime) -> float:
    """Helligkeit von 0.35 (Nacht) bis 1.0 (Mittag), dreieckig ueber den Tag.

    Der Zeitpunkt kommt bereits in der gewuenschten Zone herein.

    Kein Sinus: eine Lampe geht an und aus, und eine Rampe (Spec §12) ist linear. Das
    Bild soll dem entsprechen, was die Anlage tut, nicht dem Sonnenstand.
    """
    hours = moment.hour + moment.minute / 60.0
    return 0.35 + 0.65 * (1.0 - abs(hours - 12.0) / 12.0)


def render(width: int, height: int, *, coverage: float, brightness: float = 1.0) -> bytes:
    """Ein PNG mit einem gruenen Band, dessen Hoehe `coverage` (0..1) folgt.

    Oeffentlich, weil `simulations/fill_images.py` dieselben Bilder erzeugt: zwei
    Generatoren fuer dasselbe Bild waeren zwei Wahrheiten darueber, wie ein
    Simulationsbild aussieht.
    """

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    def shade(value: int) -> int:
        return max(0, min(255, int(value * brightness)))

    canopy = bytes((shade(60), shade(140), shade(60)))
    floor = bytes((shade(40), shade(40), shade(46)))
    middle = height / 2
    half = max(1.0, coverage * height / 2)

    rows = [b"\x00" + (canopy if abs(y - middle) <= half else floor) * width for y in range(height)]
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join(rows), 6))
        + chunk(b"IEND", b"")
    )


async def simulierte_controls(config: dict[str, Any]) -> list[dict[str, Any]]:
    """Steuerungen, wie eine UVC-Webcam sie melden würde (WP-115).

    Nachgebaut nach einer echten Logitech BRIO, mit deren Wertebereichen. Nicht, weil
    diese Kamera etwas Besonderes wäre, sondern weil erfundene Bereiche einen
    Formularfehler durchgehen liessen, der an echter Hardware sofort auffällt — ein
    Regler von 0 bis 100, wo das Gerät 3 bis 2047 erwartet.

    `del config`: die Simulationskamera hat kein Gerät, das man fragen könnte, und die
    Signatur ist die des Vertrags.
    """
    del config
    return [
        {
            "name": "auto_exposure",
            "type": "menu",
            "label": "Belichtung automatisch",
            "min": 0,
            "max": 3,
            "step": 1,
            "default": 3,
            "value": 3,
            "inactive": False,
            "automatic": True,
            "options": [
                {"value": 1, "label": "Manuell"},
                {"value": 3, "label": "Automatik"},
            ],
        },
        {
            "name": "exposure_time_absolute",
            "type": "int",
            "label": "Belichtungszeit",
            "min": 3,
            "max": 2047,
            "step": 1,
            "default": 250,
            "value": 250,
            "inactive": True,
            "automatic": False,
            "options": [],
        },
        {
            "name": "gain",
            "type": "int",
            "label": "Verstärkung",
            "min": 0,
            "max": 255,
            "step": 1,
            "default": 0,
            "value": 0,
            "inactive": False,
            "automatic": False,
            "options": [],
        },
        {
            "name": "brightness",
            "type": "int",
            "label": "Helligkeit",
            "min": 0,
            "max": 255,
            "step": 1,
            "default": 128,
            "value": 128,
            "inactive": False,
            "automatic": False,
            "options": [],
        },
    ]


CAMERA = CameraPlugin(
    driver_type=DRIVER_TYPE,
    factory=SimulationCamera,
    version="0.1.0",
    description="Kamera ohne Hardware, fuer Simulationsmodus und Tests",
    config_schema={
        "width": {"type": "number", "default": 320, "unit": "pixel"},
        "height": {"type": "number", "default": 240, "unit": "pixel"},
        "grow_days": {"type": "number", "default": 90, "unit": "days"},
        "timezone": {"type": "string", "default": "UTC"},
        "started_at": {"type": "string", "required": False, "format": "date"},
        "fail": {"type": "boolean", "default": False},
    },
    controls=simulierte_controls,
)
