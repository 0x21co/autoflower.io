"""Der Weckruf und die schnelle Live-Ansicht (WP-450, ADR-0034).

Gefahren wird gegen einen echten `http.server` — der Weckruf ist ein Thread mit einer
Netzanfrage, und genau das (Aufwecken, Aufgeben, Zeitzone) soll geprueft werden.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from motherplant_edge import capture
from motherplant_edge import config as konf
from motherplant_edge.main import Dienst
from motherplant_edge.uploader import Uploader
from motherplant_edge.weckruf import Weckruf


class _Anlage(BaseHTTPRequestHandler):
    antwort: ClassVar[tuple[int, dict[str, object]]] = (200, {"stream_requested_until": None})
    anfragen: ClassVar[list[str]] = []

    def do_GET(self) -> None:
        type(self).anfragen.append(self.path)
        status, koerper = type(self).antwort
        rumpf = json.dumps(koerper).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(rumpf)))
        self.end_headers()
        self.wfile.write(rumpf)

    def log_message(self, *_: object) -> None:
        """Still."""


@pytest.fixture
def anlage() -> Iterator[type[_Anlage]]:
    _Anlage.antwort = (200, {"stream_requested_until": None})
    _Anlage.anfragen = []
    server = HTTPServer(("127.0.0.1", 0), _Anlage)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Anlage.port = server.server_port  # type: ignore[attr-defined]
    try:
        yield _Anlage
    finally:
        server.shutdown()
        server.server_close()


def _weckruf(port: int) -> tuple[Weckruf, threading.Event]:
    ereignis = threading.Event()
    uploader = Uploader(
        base_url=f"http://127.0.0.1:{port}",
        node_id="edge-zelt",
        token="geheim",
        request_timeout_s=5.0,
        allow_plaintext=True,
    )
    return Weckruf(uploader, "cam-canopy", ereignis), ereignis


def test_a_new_request_wakes_the_main_loop(anlage: type[_Anlage]) -> None:
    bis = datetime.now(UTC) + timedelta(seconds=90)
    anlage.antwort = (200, {"stream_requested_until": bis.isoformat()})
    weckruf, ereignis = _weckruf(anlage.port)  # type: ignore[attr-defined]

    weckruf.starten()
    try:
        assert ereignis.wait(timeout=3.0), "der Weckruf hat die Hauptschleife nicht geweckt"
        assert weckruf.stream_requested_until == bis
    finally:
        weckruf.stoppen()


def test_the_known_value_is_sent_along_so_the_server_can_keep_waiting(
    anlage: type[_Anlage],
) -> None:
    bis = datetime.now(UTC) + timedelta(seconds=90)
    weckruf, _ = _weckruf(anlage.port)  # type: ignore[attr-defined]
    weckruf.bekannt_machen(bis)

    weckruf.starten()
    try:
        _warte(lambda: bool(anlage.anfragen))
    finally:
        weckruf.stoppen()

    assert "bekannt=" in anlage.anfragen[0]
    assert "stream-wait" in anlage.anfragen[0]


def test_an_unchanged_answer_does_not_wake_anybody(anlage: type[_Anlage]) -> None:
    weckruf, ereignis = _weckruf(anlage.port)  # type: ignore[attr-defined]

    weckruf.starten()
    try:
        _warte(lambda: len(anlage.anfragen) >= 2)
    finally:
        weckruf.stoppen()

    assert not ereignis.is_set()
    assert weckruf.stream_requested_until is None


def test_an_older_cloud_without_the_route_is_left_alone(
    anlage: type[_Anlage], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drei Mal 404 heisst „kennt den Weg nicht" — dann wird nicht weiter gefragt, der
    Konfigurationsabruf bleibt der Weg (ADR-0034, Rueckwaertsvertraeglichkeit)."""
    monkeypatch.setattr("motherplant_edge.weckruf.PAUSE_NACH_FEHLER_S", 0.05)
    anlage.antwort = (404, {"detail": "nicht gefunden"})
    weckruf, _ = _weckruf(anlage.port)  # type: ignore[attr-defined]

    weckruf.starten()
    try:
        _warte(lambda: len(anlage.anfragen) >= 3)
        time.sleep(0.3)
        anzahl = len(anlage.anfragen)
        time.sleep(0.3)
    finally:
        weckruf.stoppen()

    assert anzahl == 3
    assert len(anlage.anfragen) == 3, "nach dem Aufgeben wird nicht weiter gefragt"


def test_a_value_from_the_config_poll_is_taken_over_only_if_newer() -> None:
    weckruf, _ = _weckruf(1)
    spaet = datetime.now(UTC) + timedelta(seconds=90)
    frueh = spaet - timedelta(seconds=30)

    weckruf.bekannt_machen(spaet)
    weckruf.bekannt_machen(frueh)
    weckruf.bekannt_machen(None)

    assert weckruf.stream_requested_until == spaet


# ── Das Live-Bild ist klein und der Takt schnell ────────────────────────────────


def _dienst(tmp_path: Path, port: int, **live: object) -> Dienst:
    return Dienst(
        konf.from_mapping(
            {
                "cloud": {
                    "url": f"http://127.0.0.1:{port}",
                    "node_id": "edge-zelt",
                    "token": "geheim",
                    "allow_plaintext": True,
                },
                "camera": {
                    "id": "cam-canopy",
                    "driver": "simulation",
                    "width": 3840,
                    "height": 2160,
                },
                "spool": {
                    "path": str(tmp_path / "spool"),
                    "state_path": str(tmp_path / "state"),
                },
                "heartbeat": {"enabled": False},
                "live": live,
            }
        )
    )


def test_a_live_frame_is_taken_small_not_at_full_resolution(
    tmp_path: Path, anlage: type[_Anlage], monkeypatch: pytest.MonkeyPatch
) -> None:
    gesehen: list[konf.CameraConfig] = []
    echt = capture.aufnehmen

    def merken(config: konf.CameraConfig) -> object:
        gesehen.append(config)
        return echt(config)

    monkeypatch.setattr(capture, "aufnehmen", merken)
    d = _dienst(tmp_path, anlage.port)  # type: ignore[attr-defined]

    d._live_bild(datetime.now(UTC))

    assert (gesehen[0].width, gesehen[0].height, gesehen[0].warmup_frames) == (1280, 720, 3)


def test_the_loop_ticks_fast_only_while_someone_watches(
    tmp_path: Path, anlage: type[_Anlage]
) -> None:
    d = _dienst(tmp_path, anlage.port)  # type: ignore[attr-defined]
    jetzt = datetime.now(UTC)
    assert not d._live_gewuenscht(jetzt)

    d._weckruf.bekannt_machen(jetzt + timedelta(seconds=60))
    assert d._live_gewuenscht(jetzt)
    assert not d._live_gewuenscht(jetzt + timedelta(seconds=61))


def test_the_live_section_is_read_and_a_frantic_tick_is_refused() -> None:
    basis = {
        "cloud": {"url": "https://x.example", "node_id": "n", "token": "t"},
        "camera": {"id": "c", "driver": "simulation"},
    }
    gelesen = konf.from_mapping(
        {**basis, "live": {"width": 640, "height": 360, "tick_seconds": 0.5}}
    )
    assert (gelesen.live.width, gelesen.live.height, gelesen.live.tick_seconds) == (640, 360, 0.5)
    assert konf.from_mapping(basis).live == konf.LiveConfig()

    with pytest.raises(konf.ConfigError):
        konf.from_mapping({**basis, "live": {"tick_seconds": 0.01}})


def _warte(bedingung: object, sekunden: float = 3.0) -> None:
    ende = time.monotonic() + sekunden
    while time.monotonic() < ende:
        if callable(bedingung) and bedingung():
            return
        time.sleep(0.02)
    raise AssertionError("Bedingung nicht rechtzeitig erfuellt")
