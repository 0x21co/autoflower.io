"""Bildeinstellungen der Kamera (WP-115, Spec §26).

Der Anlass: die Bilder aus dem Zelt waren überbelichtet und unscharf, und die
Bildauswertung sagte genau das. Beides hat eine Ursache, und es sind zwei Automatiken —
die Belichtungsautomatik mittelt über viel dunkle Zeltfolie und brennt die wenigen hell
angestrahlten Blätter aus, der Autofokus findet auf gleichförmigem, im Luftzug bewegtem
Blattwerk keinen Anker.
"""

from __future__ import annotations

import io
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from PIL import Image as PILImage

from core.clock import FrozenClock
from media.capture import driver_config_for
from media.models import Camera
from media.quality import bewerten, messen

UTC = ZoneInfo("UTC")


def _jpeg(farbe: int, groesse: tuple[int, int] = (320, 240)) -> bytes:
    puffer = io.BytesIO()
    PILImage.new("L", groesse, farbe).save(puffer, format="JPEG", quality=95)
    return puffer.getvalue()


# ── Bildgüte messen ─────────────────────────────────────────────────────────────


def test_a_white_image_is_reported_as_burnt_out() -> None:
    """**Ausgebrannt heisst nicht „hell", sondern „weg".** Alles über der Sättigung wird
    auf denselben Wert abgebildet, und keine Nachbearbeitung holt es zurück."""
    guete = messen(_jpeg(255))
    assert guete.ausgebrannt > 0.9
    assert not guete.brauchbar
    assert "zu hell" in guete.beschreiben().lower()


def test_a_black_image_is_reported_as_crushed() -> None:
    """Das Gegenstück — wer die Überbelichtung zu beherzt wegregelt, verliert die
    Blätter im Schwarz statt im Weiss."""
    guete = messen(_jpeg(0))
    assert guete.abgesoffen > 0.9
    assert not guete.brauchbar
    assert "zu dunkel" in guete.beschreiben().lower()


def test_a_mid_grey_image_is_usable() -> None:
    guete = messen(_jpeg(110))
    assert guete.brauchbar
    assert 0.3 < guete.helligkeit < 0.6


def test_almost_white_still_counts_as_burnt_out() -> None:
    """**Nicht erst bei 255 zählen.** Die JPEG-Kompression verschiebt Werte um ein paar
    Stufen, und ein Pixel bei 252 ist genauso verloren wie eines bei 255. Wer nur 255
    zählt, unterschätzt den Schaden systematisch."""
    assert messen(_jpeg(252)).ausgebrannt > 0.9


def test_the_score_prefers_a_usable_image_over_a_burnt_one() -> None:
    """Die Punktzahl ist kein Schönheitsurteil, sondern die Rangfolge, aus der das
    automatische Einmessen seinen Gewinner nimmt."""
    assert bewerten(messen(_jpeg(110))) > bewerten(messen(_jpeg(255)))
    assert bewerten(messen(_jpeg(110))) > bewerten(messen(_jpeg(0)))


# ── Steuerungen aus der Kamera lesen ────────────────────────────────────────────

BRIO = """User Controls

  brightness 0x00980900 (int)    : min=0 max=255 step=1 default=128 value=128
  white_balance_automatic 0x0098090c (bool)   : default=1 value=1
  white_balance_temperature 0x0098091a (int) : min=2000 max=7500 default=4000 flags=inactive

Camera Controls

  auto_exposure 0x009a0901 (menu)   : min=0 max=3 default=3 value=3 (Aperture Priority Mode)
\t\t\t\t1: Manual Mode
\t\t\t\t3: Aperture Priority Mode
  exposure_time_absolute 0x009a0902 (int) : min=3 max=2047 step=1 default=250 flags=inactive
"""


def test_the_controls_are_read_from_the_camera_not_guessed() -> None:
    """Ausgabe einer Logitech BRIO, nur in der Einrückung gekürzt — die ist dem Parser
    gleichgültig, und dass sie es ist, prüft dieser Test gleich mit.

    **Die Wertebereiche stehen bewusst so drin, wie das Gerät sie meldet.** Erfundene
    Bereiche liessen einen Formularfehler durchgehen, der an echter Hardware sofort
    auffällt — ein Regler von 0 bis 100, wo die Kamera 3 bis 2047 erwartet.
    """
    from drivers.camera_v4l2 import _parse_controls

    steuerungen = {eintrag["name"]: eintrag for eintrag in _parse_controls(BRIO)}

    assert steuerungen["exposure_time_absolute"]["min"] == 3
    assert steuerungen["exposure_time_absolute"]["max"] == 2047
    assert steuerungen["brightness"]["label"] == "Helligkeit"
    # `bool` bekommt einen Bereich, damit die Oberflaeche nicht raten muss.
    assert steuerungen["white_balance_automatic"]["max"] == 1


def test_a_control_locked_by_an_automatic_is_marked_not_hidden() -> None:
    """`flags=inactive` heisst: eine Automatik sperrt diese Steuerung gerade.

    Sie zu verstecken hiesse, den Benutzer raten zu lassen, warum sein Regler fehlt —
    die Oberfläche zeigt sie ausgegraut mit dem Hinweis, welcher Schalter sie freigibt.
    """
    from drivers.camera_v4l2 import _parse_controls

    steuerungen = {eintrag["name"]: eintrag for eintrag in _parse_controls(BRIO)}
    assert steuerungen["exposure_time_absolute"]["inactive"] is True
    assert steuerungen["auto_exposure"]["automatic"] is True
    assert steuerungen["brightness"]["inactive"] is False


def test_menu_entries_become_options() -> None:
    from drivers.camera_v4l2 import _parse_controls

    auto = next(e for e in _parse_controls(BRIO) if e["name"] == "auto_exposure")
    assert {option["value"] for option in auto["options"]} == {1, 3}
    assert any("Manual" in option["label"] for option in auto["options"])


def test_the_exposure_comes_before_the_fine_tuning() -> None:
    """Reihenfolge für die Oberfläche: Belichtung zuerst, weil dort das Problem sitzt,
    und ihr Automatikschalter direkt daneben statt zwei Bildschirmseiten entfernt."""
    from drivers.camera_v4l2 import _parse_controls

    namen = [eintrag["name"] for eintrag in _parse_controls(BRIO)]
    assert namen.index("auto_exposure") < namen.index("exposure_time_absolute")
    assert namen.index("exposure_time_absolute") < namen.index("brightness")


def test_unknown_lines_are_skipped_instead_of_breaking_the_parser() -> None:
    """Ein Parser, der an einer unbekannten Zeile scheitert, wäre an einer Kamera mit
    einer Sonderfunktion nutzlos."""
    from drivers.camera_v4l2 import _parse_controls

    assert _parse_controls("völliger Unsinn\n\n???\n") == []


# ── Tag und Nacht ───────────────────────────────────────────────────────────────


def _kamera(**felder: Any) -> Camera:
    grund = {
        "id": "cam-test",
        "name": "Test",
        "driver_type": "simulation",
        "driver_config": {"width": 64, "height": 48},
        "controls": {},
        "controls_night": {},
        "night_skip_enabled": False,
        "night_start": None,
        "night_end": None,
    }
    return Camera(**{**grund, **felder})


def test_by_day_the_day_settings_apply() -> None:
    kamera = _kamera(
        controls={"exposure_time_absolute": 200},
        controls_night={"exposure_time_absolute": 900},
        night_skip_enabled=True,
        night_start=time(22, 0),
        night_end=time(6, 0),
    )
    config = driver_config_for(kamera, datetime(2026, 9, 2, 12, 0, tzinfo=UTC), UTC)
    assert config["controls"] == {"exposure_time_absolute": 200}


def test_at_night_the_night_settings_apply() -> None:
    kamera = _kamera(
        controls={"exposure_time_absolute": 200},
        controls_night={"exposure_time_absolute": 900},
        night_skip_enabled=True,
        night_start=time(22, 0),
        night_end=time(6, 0),
    )
    config = driver_config_for(kamera, datetime(2026, 9, 2, 23, 30, tzinfo=UTC), UTC)
    assert config["controls"] == {"exposure_time_absolute": 900}


def test_without_night_settings_the_day_settings_keep_applying() -> None:
    """**Leer heisst „auch nachts der Tagsatz", nicht „nachts nichts".**

    Wer keine Nachtwerte pflegt, hat keine zweite Einstellung gewollt. Die Kamera nachts
    auf Automatik zurückfallen zu lassen wäre genau der überbelichtete Zustand, gegen
    den dieses Paket gebaut ist.
    """
    kamera = _kamera(
        controls={"exposure_time_absolute": 200},
        controls_night={},
        night_skip_enabled=True,
        night_start=time(22, 0),
        night_end=time(6, 0),
    )
    config = driver_config_for(kamera, datetime(2026, 9, 2, 23, 30, tzinfo=UTC), UTC)
    assert config["controls"] == {"exposure_time_absolute": 200}


def test_a_camera_without_settings_is_left_alone() -> None:
    """Ohne Einträge verhält sich die Kamera wie vor diesem Paket."""
    config = driver_config_for(_kamera(), datetime(2026, 9, 2, 12, 0, tzinfo=UTC), UTC)
    assert "controls" not in config


# ── Der Simulationstreiber muss die Einstellungen wirken lassen ─────────────────


async def test_the_simulated_camera_actually_reacts_to_the_exposure() -> None:
    """**Sonst wäre das automatische Einmessen nicht ohne Hardware testbar** — und das
    ist der Sinn dieses Treibers (§49).

    Eine Simulationskamera, die Einstellungen entgegennimmt und ignoriert, wäre
    schlimmer als keine: das Einmessen würde durchlaufen, acht gleich helle Bilder
    vergleichen und irgendeinen Wert als „besten" melden. Der Test wäre grün und die
    Funktion kaputt.
    """
    from drivers.camera_simulation import SimulationCamera

    clock = FrozenClock(datetime(2026, 9, 2, 12, 0, tzinfo=UTC))
    helligkeiten = []
    for zeit in (30, 250, 900):
        kamera = SimulationCamera(
            "sim",
            {
                "width": 160,
                "height": 120,
                "controls": {"auto_exposure": 1, "exposure_time_absolute": zeit},
            },
            clock,
        )
        await kamera.connect()
        helligkeiten.append(messen((await kamera.capture()).data).helligkeit)

    assert helligkeiten[0] < helligkeiten[1] < helligkeiten[2], helligkeiten


async def test_while_the_automatic_runs_the_manual_value_is_ignored() -> None:
    """Wie eine echte Kamera: solange `auto_exposure` nicht auf Handbetrieb steht, nimmt
    sie den Wert gar nicht erst an (`flags=inactive`)."""
    from drivers.camera_simulation import SimulationCamera

    clock = FrozenClock(datetime(2026, 9, 2, 12, 0, tzinfo=UTC))
    werte = []
    for zeit in (30, 900):
        kamera = SimulationCamera(
            "sim",
            {
                "width": 160,
                "height": 120,
                "controls": {"auto_exposure": 3, "exposure_time_absolute": zeit},
            },
            clock,
        )
        await kamera.connect()
        werte.append(messen((await kamera.capture()).data).helligkeit)

    assert werte[0] == pytest.approx(werte[1])
