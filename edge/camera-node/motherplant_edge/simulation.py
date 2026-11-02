"""Eine Kamera, die es nicht gibt (CLAUDE.md §3a, Spec §49).

**Jedes Hardware-Feature braucht einen Simulation Driver** — ohne ihn ist es nach den
Regeln dieses Repositories nicht fertig. Fuer den Camera Edge Node heisst das: die ganze
Kette (Aufnahme, Spool, Upload, Wiederholung, Heartbeat) muss ohne angeschlossene Kamera
laufen und automatisch pruefbar sein. Eingeschaltet wird sie mit

    camera:
      driver: simulation

**Warum ein eigener JPEG-Erzeuger und nicht `drivers/camera_simulation.py`?** Der
Backend-Simulator liefert PNG. Fuer den Edge-Pfad ist JPEG festgelegt (§9.2), und eine
Simulation, die ein anderes Format nimmt als der Ernstfall, prueft den Ernstfall nicht:
`motherplant_camera.v4l2.check_jpeg` und die Formaterkennung der Cloud (ADR-0009: der
Inhalt entscheidet) waeren beide umgangen. Das Bandmotiv ist dasselbe wie dort — ein
gruenes Band, dessen Hoehe der Bestandsdichte folgt — damit die Bilder wiedererkennbar
bleiben.

Der Erzeuger schreibt ein **Baseline-JPEG mit reinen DC-Bloecken**: jeder 8x8-Block hat
eine Farbe. Das genuegt fuer ein Bild aus waagerechten Baendern und kostet keine
Bibliothek — ein vollstaendiger DCT-Kodierer waere fuer ein Testmuster viel Code mit
eigenen Fehlern. Das Ergebnis ist ein gewoehnliches JPEG: `file(1)` erkennt es, und
`backend/media/storage.py:_jpeg_size` liest seine Abmessungen.
"""

from __future__ import annotations

import struct
from datetime import datetime

# ── Huffman-Tabellen ────────────────────────────────────────────────────────────
#
# **Eigene Tabellen, nicht die aus Annex K.** Gebraucht werden genau zwoelf
# DC-Kategorien und ein einziges AC-Symbol (das Blockende); die Standardtabellen
# brauechten dafuer 162 AC-Eintraege je Komponente, von denen keiner vorkommt. DHT
# erlaubt beliebige Tabellen, und kurze sind hier auch die lesbaren.

_DC_BITS = (0, 0, 0, 8, 4, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
_DC_VALS = tuple(range(12))
"""Zwoelf DC-Kategorien: acht mit vier Bit, vier mit fuenf.

Der aus lauter Einsen bestehende Code der groessten Laenge ist nach der Norm reserviert;
diese Aufteilung erzeugt ihn nicht.
"""

_AC_BITS = (1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
_AC_VALS = (0x00,)
"""Ein AC-Symbol mit einem Bit: das Blockende. Mehr kommt bei reinen DC-Bloecken nicht vor."""

_QUANT = 16
"""Ein flacher Quantisierungswert fuer alle Koeffizienten.

Flach, weil nur der DC-Koeffizient benutzt wird — eine Tabelle mit Verlauf waere eine
Behauptung ueber Frequenzen, die in diesem Bild nicht vorkommen.
"""


def _huffman(bits: tuple[int, ...], vals: tuple[int, ...]) -> dict[int, tuple[int, int]]:
    """Kanonische Codes zu einer BITS/HUFFVAL-Tabelle: Symbol -> (Code, Laenge)."""
    codes: dict[int, tuple[int, int]] = {}
    code = 0
    index = 0
    for laenge in range(1, 17):
        for _ in range(bits[laenge - 1]):
            codes[vals[index]] = (code, laenge)
            code += 1
            index += 1
        code <<= 1
    return codes


_DC_CODES = _huffman(_DC_BITS, _DC_VALS)
_AC_CODES = _huffman(_AC_BITS, _AC_VALS)


class _Bits:
    """Sammelt Bits und setzt die Byte-Stopfregel um.

    Ein `0xFF` in den Entropiedaten muss ein `0x00` hinter sich haben, sonst liest ein
    Dekodierer es als Marker und bricht mitten im Bild ab.
    """

    def __init__(self) -> None:
        self._out = bytearray()
        self._akku = 0
        self._anzahl = 0

    def write(self, code: int, laenge: int) -> None:
        for verschiebung in range(laenge - 1, -1, -1):
            self._akku = (self._akku << 1) | ((code >> verschiebung) & 1)
            self._anzahl += 1
            if self._anzahl == 8:
                self._out.append(self._akku)
                if self._akku == 0xFF:
                    self._out.append(0x00)
                self._akku = 0
                self._anzahl = 0

    def flush(self) -> bytes:
        while self._anzahl:
            self.write(1, 1)  # mit Einsen auffuellen, so will es die Norm
        return bytes(self._out)


def _kategorie(wert: int) -> int:
    return wert.bit_length()


def _dc(bits: _Bits, diff: int, tabelle: dict[int, tuple[int, int]]) -> None:
    """Schreibt eine DC-Differenz: Kategorie als Huffman-Code, dann die Rohbits."""
    kategorie = _kategorie(abs(diff))
    code, laenge = tabelle[kategorie]
    bits.write(code, laenge)
    if kategorie:
        roh = diff if diff > 0 else diff + (1 << kategorie) - 1
        bits.write(roh, kategorie)


def _segment(marker: int, inhalt: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(inhalt) + 2) + inhalt


def _quant_segmente() -> bytes:
    tabelle = bytes([_QUANT] * 64)
    return _segment(0xDB, b"\x00" + tabelle) + _segment(0xDB, b"\x01" + tabelle)


def _huffman_segmente() -> bytes:
    teile = b""
    for klasse, kennung, bits, vals in (
        (0, 0, _DC_BITS, _DC_VALS),
        (0, 1, _DC_BITS, _DC_VALS),
        (1, 0, _AC_BITS, _AC_VALS),
        (1, 1, _AC_BITS, _AC_VALS),
    ):
        kopf = bytes(((klasse << 4) | kennung,)) + bytes(bits) + bytes(vals)
        teile += _segment(0xC4, kopf)
    return teile


def _sof(width: int, height: int) -> bytes:
    # Alle drei Komponenten 1x1: keine Unterabtastung, damit ein MCU genau ein
    # 8x8-Block je Komponente ist. Das macht die Schleife unten zu drei Zeilen.
    inhalt = struct.pack(">BHHB", 8, height, width, 3)
    for kennung, quant in ((1, 0), (2, 1), (3, 1)):
        inhalt += bytes((kennung, 0x11, quant))
    return _segment(0xC0, inhalt)


def _sos() -> bytes:
    inhalt = bytes((3,))
    for kennung, tabellen in ((1, 0x00), (2, 0x11), (3, 0x11)):
        inhalt += bytes((kennung, tabellen))
    inhalt += bytes((0, 63, 0))
    return _segment(0xDA, inhalt)


def _ycbcr(r: int, g: int, b: int) -> tuple[int, int, int]:
    y = int(0.299 * r + 0.587 * g + 0.114 * b)
    cb = int(128 - 0.168736 * r - 0.331264 * g + 0.5 * b)
    cr = int(128 + 0.5 * r - 0.418688 * g - 0.081312 * b)
    return y, cb, cr


def _dc_wert(pegel: int) -> int:
    """Der quantisierte DC-Koeffizient fuer einen Block dieser Helligkeit.

    Ein gleichmaessiger Block hat den DCT-Gleichanteil `(pegel - 128) * 8`; geteilt durch
    den flachen Quantisierungswert bleibt `(pegel - 128) / 2`.
    """
    return round((max(0, min(255, pegel)) - 128) * 8 / _QUANT)


def render(
    width: int,
    height: int,
    *,
    coverage: float = 0.55,
    brightness: float = 1.0,
) -> bytes:
    """Ein JPEG mit einem gruenen Band, dessen Hoehe `coverage` (0..1) folgt.

    Dasselbe Motiv wie `drivers/camera_simulation.py:render`, damit ein Simulationsbild
    aus dem Backend und eines vom Edge Node erkennbar dieselbe Anlage zeigen.
    """
    blocks_x = (width + 7) // 8
    blocks_y = (height + 7) // 8

    def schatten(wert: int) -> int:
        return max(0, min(255, int(wert * brightness)))

    canopy = _ycbcr(schatten(60), schatten(140), schatten(60))
    floor = _ycbcr(schatten(40), schatten(40), schatten(46))

    mitte = blocks_y / 2
    halb = max(1.0, coverage * blocks_y / 2)

    bits = _Bits()
    vorher = [0, 0, 0]
    for zeile in range(blocks_y):
        farbe = canopy if abs(zeile - mitte) <= halb else floor
        for _ in range(blocks_x):
            for index, pegel in enumerate(farbe):
                dc = _dc_wert(pegel)
                tabelle = _DC_CODES
                _dc(bits, dc - vorher[index], tabelle)
                vorher[index] = dc
                bits.write(*_AC_CODES[0x00])  # Blockende

    return (
        b"\xff\xd8"
        + _quant_segmente()
        + _sof(width, height)
        + _huffman_segmente()
        + _sos()
        + bits.flush()
        + b"\xff\xd9"
    )


def helligkeit_um(moment: datetime) -> float:
    """Helligkeit von 0.35 (Nacht) bis 1.0 (Mittag), dreieckig ueber den Tag.

    Uebernommen aus `drivers/camera_simulation.py`: kein Sinus, weil eine Lampe angeht
    und ausgeht und eine Rampe (Spec §12) linear ist. Damit sieht eine Nachtaufnahme
    aus der Simulation auch nachts aus — sonst waere `night_skip` (§10) nicht pruefbar.
    """
    stunden = moment.hour + moment.minute / 60.0
    return 0.35 + 0.65 * (1.0 - abs(stunden - 12.0) / 12.0)
