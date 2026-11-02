"""PTZ-Relais: VISCA-over-IP zur Kamera im LAN dieses Pi (WP-548).

**Noch nicht an echter Hardware gegengeprueft.** Die Bytefolgen hier folgen dem
verbreiteten Sony-VISCA-Befehlssatz und einer gaengigen UDP-Kapselung (2 Byte Typ,
2 Byte Laenge, 4 Byte Sequenznummer, dann die rohen VISCA-Bytes) — Recherche zur Tail
Air fand zwei kursierende Kapselungsvarianten und
keine verbindliche Spezifikation. **Vor dem ersten Einsatz an der echten Kamera
gegenpruefen**, am besten mit einem Paketmitschnitt der OBSBOT-App.

**Warum trotzdem schon Code und keine Lücke:** Spec §49 verlangt, dass jedes
Hardware-Feature ohne das Geraet entwickel- und testbar bleibt. Die Übersetzung
„PTZ-Wunsch der Anlage -> VISCA-Bytes" ist eine reine Funktion und unabhaengig vom
Transport pruefbar; der Transport selbst (`Sender`) ist austauschbar, damit ein Test
kein Netz braucht.

**Kein Aktor, keine Safety Policy** (Entscheidung WP-548): eine
PTZ-Bewegung wirkt auf die Kamera, nicht auf Klima oder Pflanze.
"""

from __future__ import annotations

import logging
import socket
from collections.abc import Mapping
from typing import Protocol

log = logging.getLogger("motherplant-camera-edge")

_HEADER_TYP_BEFEHL = b"\x01\x00"
"""Kapselungstyp "Command" der gaengigen VISCA-over-IP-Variante — unbestaetigt fuer die
Tail Air, siehe Modulkopf."""

_PAN_SPEED_MIN, _PAN_SPEED_MAX = 0x01, 0x18
_ZOOM_SPEED_MAX = 7

_PAN_RICHTUNG = {"left": 0x01, "right": 0x02, "stop": 0x03}
_TILT_RICHTUNG = {"up": 0x01, "down": 0x02, "stop": 0x03}


class UnbekannterBefehlError(ValueError):
    """Ein Feld im PTZ-Wunsch der Anlage ist nicht gueltig."""


class Sender(Protocol):
    """Wohin die fertigen Bytes gehen. Austauschbar fuer Tests (Spec §49)."""

    def send(self, payload: bytes) -> None: ...


class UdpSender:
    """Echtes UDP an die Kamera im LAN. Kein Rueckkanal, kein `connect()` — VISCA-Antworten
    (ACK/Completion) werden hier bewusst nicht ausgewertet: ein Wunsch, der nicht ankam,
    faellt beim naechsten Tastendruck auf, nicht durch eine Fehlermeldung mitten in der
    Anlage, die ohnehin niemand abfaengt."""

    def __init__(self, host: str, port: int) -> None:
        self._ziel = (host, port)
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def send(self, payload: bytes) -> None:
        self._socket.sendto(payload, self._ziel)

    def close(self) -> None:
        self._socket.close()


def visca_telegramme(befehl: Mapping[str, object]) -> list[bytes]:
    """Baut die VISCA-Telegramme fuer einen PTZ-Wunsch der Anlage.

    **Mehrere Telegramme moeglich:** VISCA kennt Schwenken/Neigen und Zoomen als
    getrennte Befehle. Ein Preset schliesst beides aus — derselbe Vertrag wie
    `PtzIn` im Backend (`api/v1/cameras.py`): genau eines von pan/tilt/zoom oder preset.
    """
    preset = befehl.get("preset")
    if preset is not None:
        return [_preset_abrufen(preset)]

    pan = befehl.get("pan")
    tilt = befehl.get("tilt")
    zoom = befehl.get("zoom")
    geschwindigkeit = _geschwindigkeit(befehl.get("speed", 5))

    telegramme: list[bytes] = []
    if pan is not None or tilt is not None:
        telegramme.append(
            _schwenken_neigen(str(pan or "stop"), str(tilt or "stop"), geschwindigkeit)
        )
    if zoom is not None:
        telegramme.append(_zoomen(str(zoom), geschwindigkeit))
    if not telegramme:
        raise UnbekannterBefehlError("Der Befehl enthaelt weder pan/tilt/zoom noch preset.")
    return telegramme


def _geschwindigkeit(wert: object) -> int:
    if isinstance(wert, bool) or not isinstance(wert, int):
        raise UnbekannterBefehlError(f"'speed' muss eine ganze Zahl sein, nicht '{wert!r}'.")
    return wert


def _schwenken_neigen(pan: str, tilt: str, speed: int) -> bytes:
    if pan not in _PAN_RICHTUNG:
        raise UnbekannterBefehlError(f"'pan' ist unbekannt: '{pan}'.")
    if tilt not in _TILT_RICHTUNG:
        raise UnbekannterBefehlError(f"'tilt' ist unbekannt: '{tilt}'.")
    pan_speed = tilt_speed = max(_PAN_SPEED_MIN, min(_PAN_SPEED_MAX, speed))
    return bytes(
        [
            0x81,
            0x01,
            0x06,
            0x01,
            pan_speed,
            tilt_speed,
            _PAN_RICHTUNG[pan],
            _TILT_RICHTUNG[tilt],
            0xFF,
        ]
    )


def _zoomen(zoom: str, speed: int) -> bytes:
    if zoom == "stop":
        return bytes([0x81, 0x01, 0x04, 0x07, 0x00, 0xFF])
    # VISCA-Zoomgeschwindigkeit ist 0..7, die Anlage schickt dieselbe Skala wie beim
    # Schwenken (1..24) -- linear auf den kleineren Bereich abgebildet.
    zoom_speed = max(0, min(_ZOOM_SPEED_MAX, round(speed * _ZOOM_SPEED_MAX / 24)))
    if zoom == "in":
        return bytes([0x81, 0x01, 0x04, 0x07, 0x20 | zoom_speed, 0xFF])
    if zoom == "out":
        return bytes([0x81, 0x01, 0x04, 0x07, 0x30 | zoom_speed, 0xFF])
    raise UnbekannterBefehlError(f"'zoom' ist unbekannt: '{zoom}'.")


def _preset_abrufen(preset: object) -> bytes:
    if isinstance(preset, bool) or not isinstance(preset, int):
        raise UnbekannterBefehlError(f"'preset' muss eine ganze Zahl sein, nicht '{preset!r}'.")
    if not 0 <= preset <= 254:
        raise UnbekannterBefehlError(f"'preset' muss zwischen 0 und 254 liegen, nicht {preset}.")
    return bytes([0x81, 0x01, 0x04, 0x3F, 0x02, preset, 0xFF])


def _kapseln(visca: bytes, sequenznummer: int) -> bytes:
    kopf = _HEADER_TYP_BEFEHL + len(visca).to_bytes(2, "big") + sequenznummer.to_bytes(4, "big")
    return kopf + visca


class Relais:
    """Schickt einen PTZ-Wunsch der Anlage als VISCA-over-IP an die Kamera.

    **Keine Warteschlange, kein erneuter Versuch.** Wie beim Testfoto (ADR-0029): ein
    Befehl, der nicht ankommt, wird beim naechsten Tastendruck durch einen neuen
    ersetzt, nicht nachgeholt — ein nachgeholter Schwenk Minuten spaeter waere falscher
    als gar keiner.
    """

    def __init__(self, sender: Sender) -> None:
        self._sender = sender
        self._sequenznummer = 0

    def schicken(self, befehl: Mapping[str, object]) -> None:
        for visca in visca_telegramme(befehl):
            self._sequenznummer += 1
            self._sender.send(_kapseln(visca, self._sequenznummer))
