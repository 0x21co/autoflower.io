"""Die Kamera, die es nicht gibt (CLAUDE.md §3a, Spec §49).

**Der Simulation Driver ist Pflicht** — ohne ihn gilt ein Hardware-Feature in diesem
Repository als nicht fertig. Geprueft wird deshalb nicht nur, dass Bytes herauskommen,
sondern dass es **echte JPEGs** sind: eine Attrappe, die kein Bild ist, wuerde
`motherplant_camera.v4l2.check_jpeg` und die Formaterkennung der Cloud (ADR-0009)
umgehen — und damit genau die Schichten, die die Simulation pruefen soll.
"""

from __future__ import annotations

import struct
from datetime import UTC, datetime

import pytest
from motherplant_camera import v4l2 as kern

from motherplant_edge import simulation


def sof_groesse(data: bytes) -> tuple[int, int]:
    """Liest Breite und Hoehe aus dem SOF-Segment.

    Dieselbe Auswertung wie `backend/media/storage.py:_jpeg_size` — wenn sie hier
    stimmt, liest die Cloud die Abmessungen ebenso.
    """
    index = 2
    while index + 9 < len(data):
        if data[index] != 0xFF:
            index += 1
            continue
        marker = data[index + 1]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            hoehe, breite = struct.unpack(">HH", data[index + 5 : index + 9])
            return int(breite), int(hoehe)
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        laenge = struct.unpack(">H", data[index + 2 : index + 4])[0]
        index += 2 + laenge
    raise AssertionError("kein SOF-Segment gefunden")


@pytest.mark.parametrize(("breite", "hoehe"), [(640, 480), (1920, 1080), (3840, 2160)])
def test_das_bild_ist_ein_jpeg_in_der_verlangten_groesse(breite: int, hoehe: int) -> None:
    data = simulation.render(breite, hoehe)

    assert data[:2] == b"\xff\xd8"  # SOI
    assert data[-2:] == b"\xff\xd9"  # EOI
    assert sof_groesse(data) == (breite, hoehe)


def test_das_bild_besteht_die_pruefung_des_kerns() -> None:
    """Dieselbe Pruefung, die eine echte Aufnahme durchlaeuft."""
    kern.check_jpeg(simulation.render(640, 480), device="simulation", width=640, height=480)


def test_eine_groesse_die_nicht_durch_acht_teilbar_ist_geht_auch() -> None:
    """JPEG rechnet in 8x8-Bloecken; die Kopfangabe bleibt trotzdem die verlangte
    Groesse. Ein Geraet mit 1366x768 ist keine Seltenheit."""
    data = simulation.render(1366, 768)
    assert sof_groesse(data) == (1366, 768)


def test_kein_ff_ohne_stopfbyte_in_den_entropiedaten() -> None:
    """Ein `0xFF` in den Entropiedaten muss ein `0x00` hinter sich haben.

    Sonst liest ein Dekodierer es als Marker und bricht mitten im Bild ab — der Fehler
    faellt erst auf, wenn die Cloud das Bild anzeigt.
    """
    data = simulation.render(320, 240)
    # Nach dem SOS-Segment beginnen die Entropiedaten; das Bildende ist der letzte Marker.
    sos = data.index(b"\xff\xda")
    laenge = struct.unpack(">H", data[sos + 2 : sos + 4])[0]
    entropie = data[sos + 2 + laenge : -2]

    for stelle, byte in enumerate(entropie[:-1]):
        if byte == 0xFF:
            assert entropie[stelle + 1] == 0x00, f"ungestopftes 0xFF an Stelle {stelle}"


def test_die_bestandsdichte_veraendert_das_bild() -> None:
    """Sonst waere der Parameter Zierde, und ein Timelapse aus der Simulation zeigte
    dreissig Tage lang dasselbe Bild."""
    schmal = simulation.render(320, 240, coverage=0.1)
    breit = simulation.render(320, 240, coverage=0.9)

    assert schmal != breit


def test_nachts_ist_es_dunkler_als_mittags() -> None:
    """Damit `night_skip` (§10) pruefbar ist: eine Nachtaufnahme muss auch nachts
    aussehen."""
    mittag = simulation.helligkeit_um(datetime(2026, 9, 7, 12, tzinfo=UTC))
    nacht = simulation.helligkeit_um(datetime(2026, 9, 7, 0, tzinfo=UTC))

    assert mittag == pytest.approx(1.0)
    assert nacht < mittag
    assert nacht == pytest.approx(0.35)


def test_die_helligkeit_veraendert_das_bild() -> None:
    hell = simulation.render(320, 240, brightness=1.0)
    dunkel = simulation.render(320, 240, brightness=0.35)

    assert hell != dunkel
