"""Live-Ansicht: ein Bild je Durchgang, solange die Anlage zusieht (WP-261, ADR-0030).

Geprueft wird die eine Entscheidung, die dieses Paket am Node trifft: **kein eigener
Takt.** `_durchgang()` schickt genau dann ein Live-Bild an `POST .../stream-frame`, wenn
`Fernstand.stream_requested_until` in der Zukunft liegt — sonst nicht, und ein
Fehlschlag darf die uebrige Schleife (Aufnahme, Upload, Heartbeat) nicht anhalten.

Gefahren wird gegen einen echten `http.server`, ohne Kamera — `camera.driver:
simulation` liefert die Bytes (Spec §49), wie in `test_integration.py`.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from motherplant_edge import config as konf
from motherplant_edge import fernkonfig
from motherplant_edge.main import Dienst


class _Ingest(BaseHTTPRequestHandler):
    """Merkt sich nur, welche Pfade angefragt wurden."""

    pfade: ClassVar[list[str]] = []

    def do_POST(self) -> None:
        laenge = int(self.headers.get("Content-Length", "0"))
        self.rfile.read(laenge)
        type(self).pfade.append(self.path)
        self.send_response(204)
        self.end_headers()

    def do_GET(self) -> None:
        # Kein `/config` in diesem Test — der Fernstand wird direkt gesetzt (s. u.), der
        # Abruf soll nur folgenlos scheitern, nicht den Test bedienen.
        self.send_response(404)
        self.end_headers()

    def log_message(self, *_: object) -> None:
        """Still."""


@pytest.fixture
def ingest() -> Iterator[type[_Ingest]]:
    _Ingest.pfade = []
    server = HTTPServer(("127.0.0.1", 0), _Ingest)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Ingest.port = server.server_port  # type: ignore[attr-defined]
    try:
        yield _Ingest
    finally:
        server.shutdown()
        server.server_close()


def _dienst(tmp_path: Path, port: int) -> Dienst:
    config = konf.from_mapping(
        {
            "cloud": {
                "url": f"http://127.0.0.1:{port}",
                "node_id": "edge-growzelt-01",
                "token": "geheim",
                "allow_plaintext": True,
            },
            "camera": {
                "id": "cam-canopy",
                "driver": "simulation",
                "width": 640,
                "height": 480,
            },
            "capture": {"interval_minutes": 60},
            "spool": {
                "path": str(tmp_path / "spool"),
                "state_path": str(tmp_path / "state"),
                "max_bytes": 50 * 1024 * 1024,
            },
            "upload": {"retry_initial_seconds": 1, "retry_max_seconds": 2},
            "heartbeat": {"enabled": False},
        }
    )
    return Dienst(config)


def _mit_fernstand(d: Dienst, *, stream_requested_until: datetime | None) -> None:
    """Setzt den Fernstand direkt, ohne einen echten `/config`-Abruf zu brauchen."""
    d._fern.uebernehmen(
        {
            "enabled": True,
            "interval_minutes": None,
            "night_skip_enabled": False,
            "night_start": None,
            "night_end": None,
            "controls": None,
            "controls_night": None,
            "capture_requested_at": None,
            "stream_requested_until": (
                stream_requested_until.isoformat() if stream_requested_until else None
            ),
        }
    )
    # Der naechste `_einstellungen_abholen()`-Aufruf in `_durchgang()` soll den gerade
    # gesetzten Stand nicht sofort durch die (hier nicht bediente) `/config`-Antwort
    # ueberschreiben — er scheitert folgenlos und behaelt den Stand von oben (§1).


def test_a_requested_stream_gets_a_frame_every_pass(tmp_path: Path, ingest: type[_Ingest]) -> None:
    d = _dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]
    _mit_fernstand(d, stream_requested_until=datetime.now(UTC) + timedelta(seconds=90))

    d._durchgang()

    treffer = [pfad for pfad in ingest.pfade if pfad.endswith("/stream-frame")]
    assert len(treffer) == 1, ingest.pfade


def test_without_a_request_no_frame_is_sent(tmp_path: Path, ingest: type[_Ingest]) -> None:
    d = _dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]
    _mit_fernstand(d, stream_requested_until=None)

    d._durchgang()

    assert not any(pfad.endswith("/stream-frame") for pfad in ingest.pfade)


def test_an_expired_window_stops_the_frames_again(tmp_path: Path, ingest: type[_Ingest]) -> None:
    """Kein zweiter Zustand, den der Node fuehren muesste — er vergleicht bei jedem
    Durchgang neu gegen seine Uhr (ADR-0030)."""
    d = _dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]
    _mit_fernstand(d, stream_requested_until=datetime.now(UTC) - timedelta(seconds=1))

    d._durchgang()

    assert not any(pfad.endswith("/stream-frame") for pfad in ingest.pfade)


def test_a_failed_frame_does_not_stop_the_rest_of_the_pass(tmp_path: Path) -> None:
    """Aufnahme und Upload laufen weiter, auch wenn kein Live-Bild ankommt."""
    d = _dienst(tmp_path, 1)  # niemand hoert an Port 1
    _mit_fernstand(d, stream_requested_until=datetime.now(UTC) + timedelta(seconds=90))

    # Wirft nicht, obwohl kein Live-Bild ankommt.
    d._durchgang()


def test_stream_requested_until_survives_a_restart(tmp_path: Path) -> None:
    """Derselbe Aufbau wie bei `capture_requested_at` (WP-233): additiv geparst, sonst
    unveraendert vom bestehenden Vertrag."""
    speicher = fernkonfig.Speicher(tmp_path / "fernkonfig.json")
    stand = speicher.uebernehmen(
        {
            "enabled": True,
            "stream_requested_until": "2026-09-10T20:00:00+00:00",
        }
    )
    assert stand.stream_requested_until == datetime(2026, 9, 10, 20, 0, tzinfo=UTC)

    neu_geladen = fernkonfig.Speicher(tmp_path / "fernkonfig.json")
    assert neu_geladen.stand.stream_requested_until == datetime(2026, 9, 10, 20, 0, tzinfo=UTC)
