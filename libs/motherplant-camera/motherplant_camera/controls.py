"""Bildeinstellungen einer UVC-Kamera: auslesen, benennen, in der richtigen Reihenfolge
setzen.

Herausgeloest aus `drivers/camera_v4l2.py` (CAMERA_EDGE_NODE.md §26). Fuer den Camera
Edge Node ist das der Teil, an dem §9.4 haengt — „fuer AI-/Vergleichsaufnahmen sind
konstante Kameraeinstellungen besonders wichtig". Eine zweite Fassung dieser Logik waere
eine zweite Antwort auf die Frage, in welcher Reihenfolge Automatikschalter fallen
muessen, und die falsche Antwort faellt erst am ausgebrannten Bild auf.
"""

from __future__ import annotations

import re
from typing import Any

AUTOMATIK = frozenset(
    {
        "auto_exposure",
        "focus_automatic_continuous",
        "white_balance_automatic",
        "exposure_auto",
        "focus_auto",
        "white_balance_temperature_auto",
    }
)
"""Steuerungen, die andere sperren, solange sie eingeschaltet sind.

Sie werden **zuerst** gesetzt, in einem eigenen Aufruf. Die zweite Haelfte der Namen ist
die aeltere Schreibweise des UVC-Treibers: dieselbe Funktion, anderer Name je nach
Kernelversion. Ein Treiber, der nur die neue kennt, setzt auf aelteren Systemen die
Automatik nie ab — und dort faellt es wieder nur am ausgebrannten Bild auf.
"""

# `brightness 0x00980900 (int)    : min=0 max=255 step=1 default=128 value=128 flags=inactive`
_CTRL_ZEILE = re.compile(r"^\s*(?P<name>\w+)\s+0x[0-9a-f]+\s+\((?P<typ>\w+)\)\s*:\s*(?P<rest>.*)$")
_MENUE_ZEILE = re.compile(r"^\s+(?P<wert>\d+):\s*(?P<label>.+)$")

KLARTEXT: dict[str, str] = {
    "brightness": "Helligkeit",
    "contrast": "Kontrast",
    "saturation": "Farbstärke",
    "sharpness": "Schärfe",
    "gain": "Verstärkung",
    "gamma": "Gamma",
    "backlight_compensation": "Gegenlichtausgleich",
    "power_line_frequency": "Netzfrequenz",
    "white_balance_automatic": "Weissabgleich automatisch",
    "white_balance_temperature": "Farbtemperatur",
    "auto_exposure": "Belichtung automatisch",
    "exposure_time_absolute": "Belichtungszeit",
    "exposure_dynamic_framerate": "Bildrate darf schwanken",
    "focus_automatic_continuous": "Autofokus",
    "focus_absolute": "Schärfeebene",
    "zoom_absolute": "Zoom",
    "pan_absolute": "Schwenken",
    "tilt_absolute": "Neigen",
}
"""Deutsche Beschriftungen für die verbreiteten UVC-Steuerungen.

Nur eine Übersetzungstabelle, **keine Auswahl**: was eine Kamera nicht meldet, kommt
nicht vor, und was sie meldet und hier fehlt, erscheint unter seinem technischen Namen.
Eine feste Liste erlaubter Steuerungen wäre der Rückfall in „Hardware in der Logik
verdrahtet" — welche es gibt, weiss nur das angeschlossene Gerät.
"""

WICHTIG: tuple[str, ...] = (
    "auto_exposure",
    "exposure_time_absolute",
    "gain",
    "brightness",
    "focus_automatic_continuous",
    "focus_absolute",
    "white_balance_automatic",
    "white_balance_temperature",
    "contrast",
    "saturation",
    "sharpness",
)
"""Reihenfolge für die Oberfläche — vom Wirksamsten zum Feinschliff.

Belichtung zuerst, weil dort das Problem sitzt; direkt daneben ihr Automatikschalter,
damit die Abhängigkeit sichtbar ist und nicht zwei Bildschirmseiten auseinanderliegt.
Was hier nicht steht, kommt danach in der Reihenfolge der Kamera.
"""


def sortierschluessel(name: str) -> tuple[int, str]:
    return (WICHTIG.index(name), "") if name in WICHTIG else (len(WICHTIG), name)


def parse_controls(ausgabe: str) -> list[dict[str, Any]]:
    """Liest die Ausgabe von `v4l2-ctl --list-ctrls-menus`.

    Roher Text statt einer Bibliothek, aus demselben Grund wie beim Rest des Treibers.
    Das Format ist seit Jahren stabil, und die Zeilen, die nicht passen (Überschriften
    wie „User Controls"), werden schlicht übersprungen — ein Parser, der an einer
    unbekannten Zeile scheitert, wäre an einer Kamera mit einer Sonderfunktion nutzlos.
    """
    steuerungen: list[dict[str, Any]] = []
    for zeile in ausgabe.splitlines():
        menue = _MENUE_ZEILE.match(zeile)
        if menue and steuerungen and steuerungen[-1]["type"] == "menu":
            steuerungen[-1]["options"].append(
                {"value": int(menue.group("wert")), "label": menue.group("label").strip()}
            )
            continue

        treffer = _CTRL_ZEILE.match(zeile)
        if treffer is None:
            continue

        felder: dict[str, str] = {}
        for stueck in treffer.group("rest").split():
            if "=" in stueck:
                schluessel, _, wert = stueck.partition("=")
                felder[schluessel] = wert

        name = treffer.group("name")
        typ = treffer.group("typ")
        eintrag: dict[str, Any] = {
            "name": name,
            "type": typ,
            "label": KLARTEXT.get(name, name),
            "min": _zahl(felder.get("min")),
            "max": _zahl(felder.get("max")),
            "step": _zahl(felder.get("step")),
            "default": _zahl(felder.get("default")),
            "value": _zahl(felder.get("value")),
            # `flags=inactive` heisst: eine Automatik sperrt diese Steuerung gerade. Die
            # Oberflaeche zeigt sie trotzdem — ausgegraut mit dem Hinweis, welcher
            # Schalter sie freigibt. Sie zu verstecken hiesse, den Benutzer raten zu
            # lassen, warum sein Regler nichts tut.
            "inactive": "inactive" in felder.get("flags", ""),
            "automatic": name in AUTOMATIK,
            "options": [],
        }
        if typ == "bool":
            eintrag["min"], eintrag["max"], eintrag["step"] = 0, 1, 1
        steuerungen.append(eintrag)

    steuerungen.sort(key=lambda eintrag: sortierschluessel(str(eintrag["name"])))
    return steuerungen


def _zahl(text: str | None) -> int | None:
    try:
        return int(text) if text is not None else None
    except ValueError:
        return None


def normalise(roh: dict[str, object]) -> dict[str, int]:
    """Bildeinstellungen aus einer Konfiguration in ganze Zahlen — Leeres fliegt raus.

    `None` heisst „nicht gesetzt" und nicht „auf 0 setzen": eine Konfigurationsdatei, in
    der ein Wert leer bleibt, soll die Kamera in Ruhe lassen. Ein Wert, der keine Zahl
    ist, wird ebenso uebergangen — der Aufrufer hat seine Konfiguration schon geprueft
    (`motherplant_edge.config`, `config_schema` im Backend), und eine zweite Ausnahme an
    dieser Stelle wuerde eine Aufnahme wegen einer Beschriftung verhindern.
    """
    werte: dict[str, int] = {}
    for name, wert in roh.items():
        if isinstance(wert, bool):
            # `True` waere sonst 1 — richtig geraten, aber geraten. In YAML ist `yes`
            # ein Wahrheitswert, und ein Schalter wie `white_balance_automatic: yes`
            # ist genau so gemeint.
            werte[str(name)] = int(wert)
        elif isinstance(wert, int):
            werte[str(name)] = wert
        elif isinstance(wert, str) and wert.strip():
            try:
                werte[str(name)] = int(wert)
            except ValueError:
                continue
    return werte


def in_reihenfolge(controls: dict[str, int]) -> list[dict[str, int]]:
    """Zerlegt die Einstellungen in die Gruppen, die **getrennt** gesetzt werden muessen.

    **Das ist die eigentliche Regel dieses Moduls.** Solange eine Automatik laeuft, ist
    der zugehoerige Wert gesperrt: `v4l2-ctl` meldet ihn als `flags=inactive` und nimmt
    keinen neuen an — **ohne Fehler**. Wer `exposure_time_absolute` setzt, bevor
    `auto_exposure` auf Handbetrieb steht, speichert eine Einstellung, die nie ankommt,
    und sucht den Fehler danach im Bild. Dieselbe Falle gilt fuer Fokus und
    Weissabgleich. Die Automatikschalter gehen darum zuerst raus, in einem eigenen
    Aufruf.

    Gemessen an einer Logitech BRIO: `auto_exposure=3` (Aperture Priority) und
    `focus_automatic_continuous=1` sind ab Werk an. Zusammen erklaeren sie beide
    Beschwerden, mit denen dieses Paket anfing — ueberbelichtet, weil die Automatik ueber
    die dunkle Zeltfolie mittelt und die Blaetter ausbrennt; unscharf, weil der Autofokus
    auf gleichfoermigem, im Luftzug bewegtem Blattwerk keinen Anker findet.

    Leere Gruppen kommen nicht vor: der Aufrufer soll nicht auf `if gruppe` pruefen
    muessen.
    """
    automatik = {name: wert for name, wert in controls.items() if name in AUTOMATIK}
    rest = {name: wert for name, wert in controls.items() if name not in AUTOMATIK}
    return [gruppe for gruppe in (automatik, rest) if gruppe]


def set_ctrl_argument(gruppe: dict[str, int]) -> str:
    """Das `--set-ctrl=`-Argument fuer eine Gruppe, mit stabiler Reihenfolge.

    Sortiert, damit derselbe Satz Einstellungen immer denselben Aufruf ergibt — sonst
    unterscheiden sich Logzeilen und Testerwartungen ohne jeden Grund.
    """
    paare = ",".join(f"{name}={wert}" for name, wert in sorted(gruppe.items()))
    return f"--set-ctrl={paare}"
