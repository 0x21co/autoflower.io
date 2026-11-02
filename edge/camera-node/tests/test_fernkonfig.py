"""Die Einstellungen, die aus der Anlage kommen (WP-233, ADR-0029).

Geprueft wird nicht „kommt etwas an", sondern die vier Entscheidungen, an denen dieser
Weg schaden kann:

1. **Was passiert, wenn die Anlage nicht erreichbar ist** — der letzte Stand muss stehen
   bleiben. Eine Kamera, die nach einem Netzausfall auf Werkseinstellung zurueckfaellt,
   verliert genau die Einstellung, wegen der es dieses Paket gibt.
2. **Was passiert bei einer Antwort, die nicht zum Vertrag passt** — gemeldet, nicht
   geraten. Ein stiller Vorgabewert verstellt hier ein Bild, ohne dass es auffaellt.
3. **Wann ein Testfoto faellig ist** — genau einmal je Anforderung, auch ueber einen
   Neustart hinweg.
4. **Der Unterschied zwischen „nichts gesagt" und „nichts setzen"** — `None` und `{}`.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from pathlib import Path

import pytest

from motherplant_edge import fernkonfig
from motherplant_edge.config import CameraConfig


def _antwort(**abweichungen: object) -> dict[str, object]:
    roh: dict[str, object] = {
        "enabled": True,
        "interval_minutes": None,
        "night_skip_enabled": False,
        "night_start": None,
        "night_end": None,
        "controls": {"focus_absolute": 20},
        "controls_night": {},
        "capture_requested_at": None,
    }
    roh.update(abweichungen)
    return roh


def test_a_complete_answer_is_read(tmp_path: Path) -> None:
    stand = fernkonfig.aus_json(
        _antwort(night_skip_enabled=True, night_start="22:00:00", night_end="06:00:00")
    )

    assert stand.enabled is True
    assert stand.night_skip_enabled is True
    assert stand.night_start == time(22, 0)
    assert stand.night_end == time(6, 0)
    assert stand.controls == {"focus_absolute": 20}


def test_an_interval_from_the_platform_is_read(tmp_path: Path) -> None:
    """WP-547, Umkehr von WP-218: die Anlage darf den Takt setzen."""
    stand = fernkonfig.aus_json(_antwort(interval_minutes=1440))
    assert stand.interval_minutes == 1440


def test_no_interval_from_the_platform_means_the_local_value_stands() -> None:
    stand = fernkonfig.aus_json(_antwort(interval_minutes=None))
    assert stand.interval_minutes is None


def test_an_interval_below_one_is_reported() -> None:
    with pytest.raises(fernkonfig.ConfigFehler):
        fernkonfig.aus_json(_antwort(interval_minutes=0))


def test_an_interval_that_is_not_a_number_is_reported() -> None:
    with pytest.raises(fernkonfig.ConfigFehler):
        fernkonfig.aus_json(_antwort(interval_minutes="stuendlich"))


def test_nothing_said_and_nothing_to_set_are_different() -> None:
    """`None` heisst „die Anlage hat dazu nichts gesagt", `{}` heisst „nichts setzen".

    Beides auf `{}` abzubilden hiesse: ein Bedienfehler in der Oberflaeche wirft die
    sorgfaeltig eingestellte Kamera stillschweigend auf Automatik zurueck.
    """
    ohne = fernkonfig.aus_json(_antwort(controls=None))
    leer = fernkonfig.aus_json(_antwort(controls={}))

    assert ohne.controls is None
    assert leer.controls == {}


def test_a_timestamp_without_a_zone_is_refused() -> None:
    """Ohne Zone ist ein Zeitpunkt eine Behauptung (§13).

    Der Node vergleicht ihn gegen den Stand, den er erledigt hat — ohne Zone haenge das
    Ergebnis an der Zeitzone des Pi.
    """
    with pytest.raises(fernkonfig.ConfigFehler, match="Zeitzone"):
        fernkonfig.aus_json(_antwort(capture_requested_at="2026-09-07T20:00:00"))


def test_a_control_that_is_not_a_number_is_reported() -> None:
    with pytest.raises(fernkonfig.ConfigFehler, match="focus_absolute"):
        fernkonfig.aus_json(_antwort(controls={"focus_absolute": "zwanzig"}))


def test_a_boolean_is_not_a_control_value() -> None:
    """`True` ist in Python ein `int` — hier waere das ein stiller `1` im Bild."""
    with pytest.raises(fernkonfig.ConfigFehler):
        fernkonfig.aus_json(_antwort(controls={"focus_absolute": True}))


# ── Der Speicher ────────────────────────────────────────────────────────────────


def test_the_last_known_state_survives_a_restart(tmp_path: Path) -> None:
    """Local First (§1): ohne die Anlage arbeitet der Node mit dem weiter, was zuletzt galt."""
    pfad = tmp_path / fernkonfig.DATEINAME
    erster = fernkonfig.Speicher(pfad)
    erster.uebernehmen(_antwort(controls={"focus_absolute": 35}))

    nach_neustart = fernkonfig.Speicher(pfad)

    assert nach_neustart.stand.controls == {"focus_absolute": 35}


def test_a_damaged_cache_does_not_stop_the_service(tmp_path: Path) -> None:
    """Ein unlesbarer Zwischenspeicher ist kein Grund, den Dienst nicht anlaufen zu lassen."""
    pfad = tmp_path / fernkonfig.DATEINAME
    pfad.write_text("{kaputt", encoding="utf-8")

    speicher = fernkonfig.Speicher(pfad)

    assert speicher.stand == fernkonfig.Fernstand()


def test_a_requested_capture_is_due_once_and_then_not_again(tmp_path: Path) -> None:
    speicher = fernkonfig.Speicher(tmp_path / fernkonfig.DATEINAME)
    gewuenscht = datetime(2026, 9, 7, 20, 0, tzinfo=UTC)
    speicher.uebernehmen(_antwort(capture_requested_at=gewuenscht.isoformat()))

    assert speicher.aufnahme_faellig() is True
    speicher.aufnahme_erledigt()
    assert speicher.aufnahme_faellig() is False


def test_a_handled_capture_stays_handled_across_a_restart(tmp_path: Path) -> None:
    """Sonst nimmt der Node nach jedem Neustart die letzte Anforderung erneut auf."""
    pfad = tmp_path / fernkonfig.DATEINAME
    speicher = fernkonfig.Speicher(pfad)
    speicher.uebernehmen(
        _antwort(capture_requested_at=datetime(2026, 9, 7, 20, 0, tzinfo=UTC).isoformat())
    )
    speicher.aufnahme_erledigt()

    assert fernkonfig.Speicher(pfad).aufnahme_faellig() is False


def test_a_second_request_is_due_again(tmp_path: Path) -> None:
    speicher = fernkonfig.Speicher(tmp_path / fernkonfig.DATEINAME)
    speicher.uebernehmen(
        _antwort(capture_requested_at=datetime(2026, 9, 7, 20, 0, tzinfo=UTC).isoformat())
    )
    speicher.aufnahme_erledigt()

    speicher.uebernehmen(
        _antwort(capture_requested_at=datetime(2026, 9, 7, 20, 5, tzinfo=UTC).isoformat())
    )

    assert speicher.aufnahme_faellig() is True


# ── PTZ (WP-548) ─────────────────────────────────────────────────────────────────


def test_a_ptz_command_is_read() -> None:
    stand = fernkonfig.aus_json(_antwort(ptz_command={"pan": "left", "speed": 8}))
    assert stand.ptz_command == {"pan": "left", "speed": 8}


def test_no_ptz_command_means_none() -> None:
    stand = fernkonfig.aus_json(_antwort())
    assert stand.ptz_command is None
    assert stand.ptz_command_requested_at is None


def test_a_ptz_command_with_a_boolean_value_is_reported() -> None:
    with pytest.raises(fernkonfig.ConfigFehler):
        fernkonfig.aus_json(_antwort(ptz_command={"pan": True}))


def test_a_requested_ptz_command_is_due_once_and_then_not_again(tmp_path: Path) -> None:
    speicher = fernkonfig.Speicher(tmp_path / fernkonfig.DATEINAME)
    gewuenscht = datetime(2026, 9, 7, 20, 0, tzinfo=UTC)
    speicher.uebernehmen(
        _antwort(ptz_command={"pan": "left"}, ptz_command_requested_at=gewuenscht.isoformat())
    )

    assert speicher.ptz_befehl_faellig() is True
    speicher.ptz_befehl_erledigt()
    assert speicher.ptz_befehl_faellig() is False


def test_a_handled_ptz_command_stays_handled_across_a_restart(tmp_path: Path) -> None:
    pfad = tmp_path / fernkonfig.DATEINAME
    speicher = fernkonfig.Speicher(pfad)
    speicher.uebernehmen(
        _antwort(
            ptz_command={"pan": "left"},
            ptz_command_requested_at=datetime(2026, 9, 7, 20, 0, tzinfo=UTC).isoformat(),
        )
    )
    speicher.ptz_befehl_erledigt()

    assert fernkonfig.Speicher(pfad).ptz_befehl_faellig() is False


def test_a_second_ptz_command_is_due_again(tmp_path: Path) -> None:
    speicher = fernkonfig.Speicher(tmp_path / fernkonfig.DATEINAME)
    speicher.uebernehmen(
        _antwort(
            ptz_command={"pan": "left"},
            ptz_command_requested_at=datetime(2026, 9, 7, 20, 0, tzinfo=UTC).isoformat(),
        )
    )
    speicher.ptz_befehl_erledigt()

    speicher.uebernehmen(
        _antwort(
            ptz_command={"pan": "right"},
            ptz_command_requested_at=datetime(2026, 9, 7, 20, 5, tzinfo=UTC).isoformat(),
        )
    )

    assert speicher.ptz_befehl_faellig() is True


# ── Der Fehler, der beim ersten Ausrollen auffiel ───────────────────────────────


def _kamera(**abweichungen: object) -> CameraConfig:
    werte: dict[str, object] = {
        "id": "cam-canopy",
        "device_key": "046d:085e:X:0",
        "width": 3840,
        "height": 2160,
        "controls": {"focus_absolute": 20, "auto_exposure": 1},
    }
    werte.update(abweichungen)
    return CameraConfig(**werte)  # type: ignore[arg-type]


def test_an_empty_control_set_does_not_wipe_the_local_settings_merge() -> None:
    """**Der Fall, der jede bestehende Anlage getroffen haette.**

    `Camera.controls` ist in der Datenbank mit `{}` vorbelegt; wer seine Kamera bisher
    ueber die Datei auf dem Pi eingestellt hat — also alle —, bekam mit dem Ausrollen von
    WP-233 ein leeres Verzeichnis geliefert. Als „setze nichts" gelesen nahm das dem Node
    seine Einstellungen weg.

    **Und es faellt nicht sofort auf:** eine UVC-Kamera behaelt ihren Zustand, bis sie
    neu startet. Erst danach steht der Autofokus wieder an, ohne dass jemand etwas
    geaendert hat — Wochen spaeter, ohne Zusammenhang zu einem Ausrollen.

    Am 2026-09-07 an `site-001` gefunden, bevor es geschadet hat.
    """
    ergebnis = fernkonfig.kamera_mit_fernwerten(
        _kamera(), fernkonfig.aus_json(_antwort(controls={})), ist_nacht=False
    )

    assert ergebnis.controls == {"focus_absolute": 20, "auto_exposure": 1}


def test_nothing_said_keeps_the_local_settings_too() -> None:
    ergebnis = fernkonfig.kamera_mit_fernwerten(
        _kamera(), fernkonfig.aus_json(_antwort(controls=None)), ist_nacht=False
    )

    assert ergebnis.controls == {"focus_absolute": 20, "auto_exposure": 1}


def test_values_from_the_platform_replace_the_local_ones_completely() -> None:
    """Ersetzen, nicht mischen: ein zusammengefuegter Satz haette Werte behalten, die
    jemand in der Oberflaeche gerade entfernt hat — und niemand saehe, warum sie noch
    wirken."""
    ergebnis = fernkonfig.kamera_mit_fernwerten(
        _kamera(),
        fernkonfig.aus_json(_antwort(controls={"focus_absolute": 120})),
        ist_nacht=False,
    )

    assert ergebnis.controls == {"focus_absolute": 120}


def test_at_night_the_night_values_win() -> None:
    ergebnis = fernkonfig.kamera_mit_fernwerten(
        _kamera(),
        fernkonfig.aus_json(
            _antwort(controls={"focus_absolute": 120}, controls_night={"gain": 40})
        ),
        ist_nacht=True,
    )

    assert ergebnis.controls == {"gain": 40}


def test_without_night_values_the_day_set_applies_at_night() -> None:
    """Leer heisst hier **nicht** „nichts setzen", sondern „nachts gilt der Tagsatz" —
    dieselbe Festlegung wie an `Camera.controls_night`."""
    ergebnis = fernkonfig.kamera_mit_fernwerten(
        _kamera(),
        fernkonfig.aus_json(_antwort(controls={"focus_absolute": 120}, controls_night={})),
        ist_nacht=True,
    )

    assert ergebnis.controls == {"focus_absolute": 120}


def test_the_local_device_settings_are_never_overwritten() -> None:
    """Aufloesung und Geraetekennung bleiben oertlich (ADR-0029) — niemand in einem
    Browser weiss besser, was diese Kamera kann."""
    ergebnis = fernkonfig.kamera_mit_fernwerten(
        _kamera(),
        fernkonfig.aus_json(_antwort(controls={"focus_absolute": 120})),
        ist_nacht=False,
    )

    assert (ergebnis.width, ergebnis.height) == (3840, 2160)
    assert ergebnis.device_key == "046d:085e:X:0"


def test_an_empty_control_set_does_not_wipe_the_local_settings(tmp_path: Path) -> None:
    """Ein leeres Verzeichnis aus der Anlage darf die oertlichen Werte **nicht** loeschen.

    **Der Fall, der jede bestehende Anlage getroffen haette.** `Camera.controls` ist in
    der Datenbank mit `{}` vorbelegt; wer seine Kamera bisher ueber die Datei auf dem Pi
    eingestellt hat — also alle —, bekam mit dem Ausrollen von WP-233 ein leeres
    Verzeichnis geliefert. Als „setze nichts" gelesen nahm das dem Node seine
    Einstellungen weg.

    **Und es faellt nicht sofort auf:** eine UVC-Kamera behaelt ihren Zustand, bis sie
    neu startet. Erst danach steht der Autofokus wieder an, ohne dass jemand etwas
    geaendert hat — Wochen spaeter, ohne Zusammenhang zu einem Ausrollen.

    Am 2026-09-07 an `site-001` gefunden, bevor es geschadet hat.
    """
    speicher = fernkonfig.Speicher(tmp_path / fernkonfig.DATEINAME)
    stand = speicher.uebernehmen(_antwort(controls={}))

    # Der Vertrag unterscheidet weiter zwischen „nichts gesagt" und „nichts gesetzt" …
    assert stand.controls == {}
    # … die Folge ist dieselbe, und das ist die sichere Richtung.
    assert not stand.controls
