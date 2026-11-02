"""Konfiguration lesen und pruefen (CAMERA_EDGE_NODE.md §17, §33).

**Der Schwerpunkt liegt auf dem Ablehnen.** Was durchkommt, laeuft anschliessend Monate
unbeaufsichtigt; jede Angabe, die hier ungeprueft durchgeht, faellt spaeter als fehlendes
Bild auf und nicht als Fehler.
"""

from __future__ import annotations

from datetime import time
from pathlib import Path

import pytest

from motherplant_edge import config as konf


def schreiben(tmp_path: Path, text: str, *, token: str | None = "geheim") -> Path:
    ziel = tmp_path / "config.yaml"
    ziel.write_text(text)
    if token is not None:
        tokendatei = tmp_path / "node-token"
        tokendatei.write_text(token)
        tokendatei.chmod(0o600)
    return ziel


VOLLSTAENDIG = """\
cloud:
  url: "https://cloud.motherplant.io"
  node_id: "edge-growzelt-01"
  token_file: "node-token"

camera:
  id: "cam-canopy"
  device_key: "046d:085e:7AC013F9:0"
  width: 3840
  height: 2160
  warmup_frames: 15

capture:
  interval_minutes: 60

spool:
  path: "/tmp/spool"
  max_bytes: 5368709120
"""


def test_vollstaendige_konfiguration(tmp_path: Path) -> None:
    config = konf.load(schreiben(tmp_path, VOLLSTAENDIG))

    assert config.cloud.node_id == "edge-growzelt-01"
    assert config.cloud.token == "geheim"
    assert config.camera.device_key == "046d:085e:7AC013F9:0"
    assert config.camera.width == 3840
    assert config.capture.interval_minutes == 60
    assert config.spool.max_bytes == 5368709120


def test_die_url_wird_ohne_schraegstrich_am_ende_gefuehrt(tmp_path: Path) -> None:
    """Sonst entstehen beim Zusammensetzen doppelte Schraegstriche im Pfad."""
    config = konf.load(
        schreiben(tmp_path, VOLLSTAENDIG.replace("cloud.motherplant.io", "cloud.motherplant.io/"))
    )
    assert config.cloud.base == "https://cloud.motherplant.io"


# ── Der Token ───────────────────────────────────────────────────────────────────


def test_ein_lesbarer_token_wird_abgelehnt(tmp_path: Path) -> None:
    """§24 verlangt `0600`.

    **Abbruch und nicht Warnung**: ein Token, den die halbe Maschine lesen darf, ist kein
    Geheimnis mehr. Weiterzulaufen hiesse, den Zustand zu dulden.
    """
    ziel = schreiben(tmp_path, VOLLSTAENDIG)
    (tmp_path / "node-token").chmod(0o644)

    with pytest.raises(konf.ConfigError, match="0600"):
        konf.load(ziel)


def test_ein_leerer_token_wird_abgelehnt(tmp_path: Path) -> None:
    ziel = schreiben(tmp_path, VOLLSTAENDIG, token="")
    with pytest.raises(konf.ConfigError, match="leer"):
        konf.load(ziel)


def test_fehlende_tokendatei_nennt_den_pfad(tmp_path: Path) -> None:
    ziel = schreiben(tmp_path, VOLLSTAENDIG, token=None)
    with pytest.raises(konf.ConfigError, match="node-token"):
        konf.load(ziel)


def test_token_und_tokendatei_zusammen_sind_ein_fehler(tmp_path: Path) -> None:
    """Zwei Quellen fuer ein Geheimnis: eine davon ist die falsche, und welche, weiss
    niemand."""
    ziel = schreiben(
        tmp_path,
        VOLLSTAENDIG.replace(
            'token_file: "node-token"', 'token_file: "node-token"\n  token: "direkt"'
        ),
    )
    with pytest.raises(konf.ConfigError, match="nicht beides"):
        konf.load(ziel)


# ── Pflichtangaben ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("zeile", "meldung"),
    [
        ('url: "https://cloud.motherplant.io"', "cloud.url"),
        ('node_id: "edge-growzelt-01"', "cloud.node_id"),
        ('id: "cam-canopy"', "camera.id"),
    ],
)
def test_fehlende_pflichtangabe_nennt_ihren_namen(tmp_path: Path, zeile: str, meldung: str) -> None:
    ziel = schreiben(tmp_path, VOLLSTAENDIG.replace(zeile, ""))
    with pytest.raises(konf.ConfigError, match=meldung):
        konf.load(ziel)


def test_eine_kamera_ohne_kennung_und_ohne_pfad_ist_ein_fehler(tmp_path: Path) -> None:
    """§8: der Pfad allein reicht, die Kennung ist der empfohlene Weg — eines von beiden
    muss da sein."""
    ziel = schreiben(tmp_path, VOLLSTAENDIG.replace('device_key: "046d:085e:7AC013F9:0"', ""))
    with pytest.raises(konf.ConfigError, match="device_key"):
        konf.load(ziel)


def test_ein_fester_pfad_genuegt_als_ausweichweg(tmp_path: Path) -> None:
    ziel = schreiben(
        tmp_path,
        VOLLSTAENDIG.replace('device_key: "046d:085e:7AC013F9:0"', 'device: "/dev/video0"'),
    )
    assert konf.load(ziel).camera.device == "/dev/video0"


def test_die_simulation_braucht_keine_kamera(tmp_path: Path) -> None:
    """Spec §49: alles muss ohne Hardware lauffaehig sein."""
    ziel = schreiben(
        tmp_path,
        VOLLSTAENDIG.replace('device_key: "046d:085e:7AC013F9:0"', 'driver: "simulation"'),
    )
    config = konf.load(ziel)
    assert config.camera.simuliert


def test_ein_unbekannter_treiber_nennt_die_erlaubten(tmp_path: Path) -> None:
    ziel = schreiben(
        tmp_path,
        VOLLSTAENDIG.replace('id: "cam-canopy"', 'id: "cam-canopy"\n  driver: "webcam"'),
    )
    with pytest.raises(konf.ConfigError, match="simulation"):
        konf.load(ziel)


# ── Zahlen und Grenzen ──────────────────────────────────────────────────────────


def test_ein_intervall_von_null_wird_abgelehnt(tmp_path: Path) -> None:
    ziel = schreiben(tmp_path, VOLLSTAENDIG.replace("interval_minutes: 60", "interval_minutes: 0"))
    with pytest.raises(konf.ConfigError, match="interval_minutes"):
        konf.load(ziel)


def test_text_statt_zahl_nennt_das_feld(tmp_path: Path) -> None:
    ziel = schreiben(tmp_path, VOLLSTAENDIG.replace("width: 3840", 'width: "viel"'))
    with pytest.raises(konf.ConfigError, match="width"):
        konf.load(ziel)


def test_ein_rueckwaertiges_zurueckweichen_wird_abgelehnt(tmp_path: Path) -> None:
    """`retry_max` kleiner als `retry_initial` waere kein Zurueckweichen (§21)."""
    ziel = schreiben(
        tmp_path,
        VOLLSTAENDIG + "\nupload:\n  retry_initial_seconds: 600\n  retry_max_seconds: 30\n",
    )
    with pytest.raises(konf.ConfigError, match="retry_max_seconds"):
        konf.load(ziel)


# ── Nachtfenster ────────────────────────────────────────────────────────────────


def test_das_nachtfenster_wird_als_uhrzeit_gelesen(tmp_path: Path) -> None:
    ziel = schreiben(
        tmp_path,
        VOLLSTAENDIG.replace(
            "interval_minutes: 60",
            "interval_minutes: 60\n"
            "  night_skip_enabled: true\n"
            '  night_start: "22:00"\n'
            '  night_end: "06:00"',
        ),
    )
    config = konf.load(ziel)
    assert config.capture.night_start == time(22, 0)
    assert config.capture.night_end == time(6, 0)


def test_nachtruhe_ohne_grenzen_wird_abgelehnt(tmp_path: Path) -> None:
    """Ein Fenster ohne Grenzen unterdrueckt entweder nichts oder alles — beides
    ueberrascht."""
    ziel = schreiben(
        tmp_path,
        VOLLSTAENDIG.replace(
            "interval_minutes: 60", "interval_minutes: 60\n  night_skip_enabled: true"
        ),
    )
    with pytest.raises(konf.ConfigError, match="night_start"):
        konf.load(ziel)


# ── Steuerungen ─────────────────────────────────────────────────────────────────


def test_leere_steuerungen_bedeuten_nicht_null(tmp_path: Path) -> None:
    """Ein leerer Wert heisst „nicht setzen", nicht „auf 0 setzen" (§9.4).

    Andernfalls stellte eine Konfiguration, in der jemand eine Zeile freigelassen hat,
    die Belichtung auf 0 — und die Bilder waeren schwarz.
    """
    ziel = schreiben(
        tmp_path,
        VOLLSTAENDIG.replace(
            "warmup_frames: 15",
            "warmup_frames: 15\n  controls:\n"
            "    auto_exposure: 1\n"
            "    exposure_time_absolute:\n"
            "    gain: 0",
        ),
    )

    controls = konf.load(ziel).camera.controls
    assert controls == {"auto_exposure": 1, "gain": 0}


# ── Dateifehler ─────────────────────────────────────────────────────────────────


def test_eine_fehlende_datei_nennt_ihren_pfad(tmp_path: Path) -> None:
    with pytest.raises(konf.ConfigError, match="nicht lesbar"):
        konf.load(tmp_path / "gibt-es-nicht.yaml")


def test_kaputtes_yaml_wird_als_solches_gemeldet(tmp_path: Path) -> None:
    ziel = tmp_path / "config.yaml"
    ziel.write_text("cloud:\n  url: [unvollstaendig\n")
    with pytest.raises(konf.ConfigError, match="YAML"):
        konf.load(ziel)


def test_die_zeitgrenze_der_aufnahme_ist_konfigurierbar(tmp_path: Path) -> None:
    """Gefunden an echter Hardware: zwei 4K-Aufnahmen dicht hintereinander laufen in die
    10-s-Grenze des Backend-Treibers (`VIDIOC_REQBUFS: Device or resource busy`)."""
    assert konf.load(schreiben(tmp_path, VOLLSTAENDIG)).camera.timeout_seconds == 30.0

    ziel = schreiben(tmp_path, VOLLSTAENDIG.replace("warmup_frames: 15", "timeout_seconds: 45"))
    assert konf.load(ziel).camera.timeout_seconds == 45.0


# ── PTZ (WP-548) ─────────────────────────────────────────────────────────────────


def test_ptz_is_off_by_default(tmp_path: Path) -> None:
    config = konf.load(schreiben(tmp_path, VOLLSTAENDIG))
    assert config.ptz.enabled is False


def test_ptz_can_be_switched_on(tmp_path: Path) -> None:
    text = (
        VOLLSTAENDIG
        + 'remote_camera_id: "cam-tail-air"\nptz:\n  enabled: true\n  visca_host: "192.168.1.50"\n'
    )
    config = konf.load(schreiben(tmp_path, text))
    assert config.ptz.enabled is True
    assert config.ptz.visca_host == "192.168.1.50"
    assert config.ptz.visca_port == 52381
    assert config.remote_camera_id == "cam-tail-air"


def test_ptz_without_a_host_is_refused(tmp_path: Path) -> None:
    text = VOLLSTAENDIG + 'remote_camera_id: "cam-tail-air"\nptz:\n  enabled: true\n'
    with pytest.raises(konf.ConfigError, match="visca_host"):
        konf.load(schreiben(tmp_path, text))


def test_ptz_without_a_remote_camera_id_is_refused(tmp_path: Path) -> None:
    """WP-548: ohne `remote_camera_id` weiss der Node nicht, welche Kamera-Zeile in
    der Anlage das ist — derselbe Fehler, den die Verwechslung mit `camera.id` sonst
    still verursacht haette."""
    text = VOLLSTAENDIG + '\nptz:\n  enabled: true\n  visca_host: "192.168.1.50"\n'
    with pytest.raises(konf.ConfigError, match="remote_camera_id"):
        konf.load(schreiben(tmp_path, text))
