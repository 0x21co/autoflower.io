"""Der gemeinsame V4L2-Kern (CAMERA_EDGE_NODE.md §26).

**Diese Tests gehoeren zu `motherplant_camera`, nicht zum Edge Node** — sie stehen hier,
weil der Kern von hier aus installiert und benutzt wird und weil die Testreihe des
Backends (`backend/tests/test_camera_discovery.py`) dieselbe Logik von ihrer Seite prueft.
Was hier gruen ist, gilt fuer beide Abnehmer.

Ohne Hardware: die Kameraerkennung liest `/sys/class/video4linux`, und ein nachgebauter
Verzeichnisbaum genuegt. Dasselbe Verfahren wie im Backend.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from motherplant_camera import controls as ctrl
from motherplant_camera import discovery
from motherplant_camera import v4l2 as kern


def sysfs_bauen(
    tmp_path: Path,
    *,
    node: str = "video0",
    name: str = "Logitech BRIO",
    vendor: str = "046d",
    product: str = "085e",
    serial: str = "7AC013F9",
    index: str = "0",
    dev: str = "81:0",
) -> Path:
    """Ein Videoknoten, wie der Kernel ihn anlegt.

    `device` ist ein Symlink auf das USB-Interface; die Kennung steht ein Verzeichnis
    darueber, beim Geraet selbst — genau diese Verschachtelung ist der Teil, an dem eine
    Fehlannahme teuer waere.
    """
    wurzel = tmp_path / "sys"
    eintrag = wurzel / node
    eintrag.mkdir(parents=True)
    (eintrag / "dev").write_text(dev + "\n")
    (eintrag / "name").write_text(name + "\n")
    (eintrag / "index").write_text(index + "\n")

    geraet = tmp_path / "usb" / "1-1"
    schnittstelle = geraet / "1-1:1.0"
    schnittstelle.mkdir(parents=True)
    (geraet / "idVendor").write_text(vendor + "\n")
    (geraet / "idProduct").write_text(product + "\n")
    if serial:
        (geraet / "serial").write_text(serial + "\n")
    (eintrag / "device").symlink_to(schnittstelle)
    return wurzel


# ── Die Kennung ─────────────────────────────────────────────────────────────────


def test_die_kennung_besteht_aus_hersteller_modell_seriennummer_und_knoten(
    tmp_path: Path,
) -> None:
    """§8: `046d:085e:SERIAL:0`.

    **Das ist der Kern des Moduls.** Der Pfad `/dev/video0` ist keine Eigenschaft der
    Kamera, sondern eine Reihenfolge; die Seriennummer aendert sich beim Umstecken nicht.
    """
    (node,) = discovery.nodes(sysfs_bauen(tmp_path))

    assert node.key == "046d:085e:7AC013F9:0"
    assert node.name == "Logitech BRIO"
    assert node.path == "/dev/video0"
    assert node.index == 0


def test_ohne_seriennummer_tritt_die_knotennummer_ein(tmp_path: Path) -> None:
    """Billige Module haben oft keine Seriennummer.

    Dann ist die Kennung nicht mehr portfest — **und das ist ehrlicher als eine
    erfundene Eindeutigkeit**.
    """
    (node,) = discovery.nodes(sysfs_bauen(tmp_path, serial=""))

    assert node.key == "046d:085e:video0:0"


def test_ein_knoten_ohne_geraetenummer_wird_uebersprungen(tmp_path: Path) -> None:
    wurzel = sysfs_bauen(tmp_path)
    (wurzel / "video0" / "dev").write_text("kaputt\n")

    assert discovery.nodes(wurzel) == []


def test_ohne_sysfs_gibt_es_keine_kameras(tmp_path: Path) -> None:
    assert discovery.nodes(tmp_path / "gibt-es-nicht") == []


def test_die_kennung_findet_die_kamera_nach_einem_portwechsel(tmp_path: Path) -> None:
    """Der Fehler, aus dem dieses Modul entstand: umgesteckt, und `/dev/video0` heisst
    jetzt `/dev/video2`."""
    wurzel = sysfs_bauen(tmp_path, node="video2")

    assert discovery.resolve("046d:085e:7AC013F9:0", wurzel) == "/dev/video2"


def test_eine_unbekannte_kennung_ergibt_nichts(tmp_path: Path) -> None:
    assert discovery.resolve("0000:0000:weg:0", sysfs_bauen(tmp_path)) is None


def test_die_diagnose_schweigt_wenn_es_etwas_zu_finden_gab(tmp_path: Path) -> None:
    assert discovery.diagnose(sysfs_bauen(tmp_path)) is None


def test_die_diagnose_nennt_die_wahrscheinliche_ursache(tmp_path: Path) -> None:
    hinweis = discovery.diagnose(tmp_path / "leer")
    assert hinweis is not None
    assert "video" in hinweis.lower()


# ── Die Argumentzeile ───────────────────────────────────────────────────────────


def test_die_aufnahme_verlangt_mjpg_und_ein_einzelbild(tmp_path: Path) -> None:
    """Nur `MJPG`, und das ist Absicht (ADR-0009): eine Kamera, die es nicht kann,
    liefert Rohdaten — und die faengt `check_jpeg` ab, statt sie als Bild
    weiterzureichen."""
    args = kern.capture_arguments(
        "/dev/video0", width=3840, height=2160, warmup_frames=15, ziel=tmp_path / "f.jpg"
    )

    assert "--set-fmt-video=width=3840,height=2160,pixelformat=MJPG" in args
    assert "--stream-count=1" in args
    assert "--stream-skip=15" in args


def test_ein_negativer_warmlauf_wird_zu_null(tmp_path: Path) -> None:
    args = kern.capture_arguments(
        "/dev/video0", width=640, height=480, warmup_frames=-5, ziel=tmp_path / "f.jpg"
    )
    assert "--stream-skip=0" in args


# ── Die JPEG-Pruefung ───────────────────────────────────────────────────────────


def test_ein_jpeg_kommt_durch() -> None:
    kern.check_jpeg(b"\xff\xd8\xff\xe0rest", device="/dev/video0", width=640, height=480)


def test_rohdaten_werden_abgelehnt_und_nennen_den_ausweg() -> None:
    """Der Fall, den §9.3 verlangt zu pruefen: „Die tatsaechlich unterstuetzten Modi
    muessen durch V4L2 geprueft werden."

    Die Meldung nennt den Befehl, der die moeglichen Werte zeigt — ein „kein JPEG" ohne
    Ausweg laesst den Betreiber raten.
    """
    with pytest.raises(kern.V4L2Error, match="list-formats-ext"):
        kern.check_jpeg(b"YUYVYUYV", device="/dev/video0", width=3840, height=2160)


def test_keine_daten_ist_ein_eigener_fehler() -> None:
    with pytest.raises(kern.V4L2Error, match="keine Daten"):
        kern.check_jpeg(b"", device="/dev/video0", width=640, height=480)


# ── Die Reihenfolge der Steuerungen ─────────────────────────────────────────────


def test_die_automatik_wird_zuerst_gesetzt() -> None:
    """**Die eigentliche Regel** (§9.4): solange eine Automatik laeuft, ist ihr Wert
    gesperrt, und `v4l2-ctl` lehnt ihn **ohne Fehler** ab.

    Wer `exposure_time_absolute` vor `auto_exposure` setzt, speichert eine Einstellung,
    die nie ankommt, und sucht den Fehler danach im Bild.
    """
    gruppen = ctrl.in_reihenfolge(
        {
            "exposure_time_absolute": 60,
            "auto_exposure": 1,
            "focus_absolute": 40,
            "focus_automatic_continuous": 0,
        }
    )

    assert len(gruppen) == 2
    assert set(gruppen[0]) == {"auto_exposure", "focus_automatic_continuous"}
    assert set(gruppen[1]) == {"exposure_time_absolute", "focus_absolute"}


def test_die_aeltere_schreibweise_gilt_auch_als_automatik() -> None:
    """Dieselbe Funktion, anderer Name je nach Kernelversion. Ein Treiber, der nur die
    neue kennt, setzt auf aelteren Systemen die Automatik nie ab."""
    (gruppe,) = ctrl.in_reihenfolge({"exposure_auto": 1})
    assert gruppe == {"exposure_auto": 1}


def test_ohne_steuerungen_gibt_es_keine_gruppe() -> None:
    assert ctrl.in_reihenfolge({}) == []


def test_nur_werte_ergeben_eine_gruppe() -> None:
    (gruppe,) = ctrl.in_reihenfolge({"brightness": 128})
    assert gruppe == {"brightness": 128}


def test_das_argument_ist_stabil_sortiert() -> None:
    """Sonst unterscheiden sich Logzeilen und Testerwartungen ohne jeden Grund."""
    argument = ctrl.set_ctrl_argument({"gain": 0, "brightness": 128})
    assert argument == "--set-ctrl=brightness=128,gain=0"


def test_leere_werte_werden_nicht_gesetzt() -> None:
    """`None` heisst „nicht gesetzt", nicht „auf 0 setzen" — sonst waeren die Bilder
    schwarz."""
    assert ctrl.normalise({"auto_exposure": 1, "gain": None, "brightness": ""}) == {
        "auto_exposure": 1
    }


# ── Die Auswertung von --list-ctrls-menus ──────────────────────────────────────

BRIO_AUSGABE = """
User Controls

                     brightness 0x00980900 (int)    : min=0 max=255 step=1 default=128 value=166
                       contrast 0x00980901 (int)    : min=0 max=255 step=1 default=128 value=128
        white_balance_automatic 0x0098090c (bool)   : default=1 value=1
 white_balance_temperature 0x0098091a (int) : min=2000 max=7500 step=10 value=4960 flags=inactive

Camera Controls

                  auto_exposure 0x009a0901 (menu)   : min=0 max=3 default=3 value=3
				0: Auto Mode
				1: Manual Mode
				3: Aperture Priority Mode
 exposure_time_absolute 0x009a0902 (int) : min=3 max=2047 default=250 value=250 flags=inactive
"""


def test_die_steuerungen_werden_mit_bereichen_gelesen() -> None:
    """Die Bereiche unterscheiden sich zwischen Geraeten erheblich — die Belichtungszeit
    der BRIO geht von 3 bis 2047. Eine feste Liste im Code waere auf genau einer Kamera
    richtig."""
    nach_namen = {c["name"]: c for c in ctrl.parse_controls(BRIO_AUSGABE)}

    belichtung = nach_namen["exposure_time_absolute"]
    assert (belichtung["min"], belichtung["max"], belichtung["default"]) == (3, 2047, 250)
    assert belichtung["label"] == "Belichtungszeit"


def test_eine_gesperrte_steuerung_wird_als_solche_erkannt() -> None:
    """`flags=inactive` heisst: eine Automatik sperrt sie gerade. Die Oberflaeche zeigt
    sie trotzdem — sie zu verstecken hiesse, den Benutzer raten zu lassen, warum sein
    Regler nichts tut."""
    nach_namen = {c["name"]: c for c in ctrl.parse_controls(BRIO_AUSGABE)}

    assert nach_namen["exposure_time_absolute"]["inactive"] is True
    assert nach_namen["brightness"]["inactive"] is False


def test_ein_menue_bringt_seine_auswahl_mit() -> None:
    nach_namen = {c["name"]: c for c in ctrl.parse_controls(BRIO_AUSGABE)}
    auswahl = {o["value"]: o["label"] for o in nach_namen["auto_exposure"]["options"]}

    assert auswahl == {0: "Auto Mode", 1: "Manual Mode", 3: "Aperture Priority Mode"}


def test_ein_schalter_bekommt_seinen_bereich() -> None:
    nach_namen = {c["name"]: c for c in ctrl.parse_controls(BRIO_AUSGABE)}
    schalter = nach_namen["white_balance_automatic"]

    assert (schalter["min"], schalter["max"], schalter["step"]) == (0, 1, 1)
    assert schalter["automatic"] is True


def test_ueberschriften_und_unbekannte_zeilen_werden_uebersprungen() -> None:
    """Ein Parser, der an einer unbekannten Zeile scheitert, waere an einer Kamera mit
    einer Sonderfunktion nutzlos."""
    namen = {c["name"] for c in ctrl.parse_controls(BRIO_AUSGABE)}

    assert "User" not in namen
    assert "Camera" not in namen
    assert len(namen) == 6


def test_die_belichtung_steht_vor_dem_feinschliff() -> None:
    """Reihenfolge fuer die Oberflaeche: vom Wirksamsten zum Feinschliff, und der
    Automatikschalter direkt neben seinem Wert."""
    namen = [c["name"] for c in ctrl.parse_controls(BRIO_AUSGABE)]

    assert namen.index("auto_exposure") < namen.index("exposure_time_absolute")
    assert namen.index("exposure_time_absolute") < namen.index("brightness")
    assert namen.index("brightness") < namen.index("contrast")
