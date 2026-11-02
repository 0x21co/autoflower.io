"""Upload, Fehlereinordnung und Zurueckweichen (CAMERA_EDGE_NODE.md §14, §21, §33).

**Die Einordnung der Antwort ist das Prueflingsstueck.** Ein Timeout und ein falscher
Token sehen aus der Ferne gleich aus und muessen entgegengesetzt behandelt werden — der
eine wartet, der andere muss sichtbar werden. Wer das verwechselt, hat entweder eine
Warteschlange, die stumm volllaeuft, oder eine, die Bilder wegwirft.

Der HTTP-Teil laeuft gegen einen echten `http.server` auf dem Rechner: ein
nachgebautes `urlopen` haette genau die Schicht ersetzt, um die es geht.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from motherplant_edge.spool import Eintrag
from motherplant_edge.uploader import (
    HEADER_NODE_ID,
    HEADER_NODE_TOKEN,
    Uploader,
    Verdikt,
    backoff,
)

JPEG = b"\xff\xd8\xff\xe0" + b"y" * 200 + b"\xff\xd9"


def eintrag() -> Eintrag:
    return Eintrag(
        capture_id="11111111-2222-3333-4444-555555555555",
        captured_at=datetime(2026, 9, 7, 14, 0, 3, tzinfo=UTC),
        width=3840,
        height=2160,
        size_bytes=len(JPEG),
        sha256="abc",
        camera_id="cam-canopy",
    )


# ── Ein Ingest, der mitschreibt ─────────────────────────────────────────────────


class _Ingest(BaseHTTPRequestHandler):
    status = 201
    empfangen: ClassVar[list[dict[str, object]]] = []

    def do_POST(self) -> None:
        laenge = int(self.headers.get("Content-Length", "0"))
        rumpf = self.rfile.read(laenge)
        type(self).empfangen.append(
            {
                "path": self.path,
                "content_type": self.headers.get("Content-Type", ""),
                "node_id": self.headers.get(HEADER_NODE_ID),
                "token": self.headers.get(HEADER_NODE_TOKEN),
                "body": rumpf,
            }
        )
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, *_: object) -> None:
        """Still: die Testausgabe soll die Zusicherungen zeigen, nicht Zugriffszeilen."""


@pytest.fixture
def ingest() -> Iterator[type[_Ingest]]:
    _Ingest.empfangen = []
    _Ingest.status = 201
    server = HTTPServer(("127.0.0.1", 0), _Ingest)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Ingest.port = server.server_port  # type: ignore[attr-defined]
    try:
        yield _Ingest
    finally:
        server.shutdown()
        server.server_close()


def uploader_fuer(port: int, **kwargs: object) -> Uploader:
    vorgaben: dict[str, object] = {
        "base_url": f"http://127.0.0.1:{port}",
        "node_id": "edge-growzelt-01",
        "token": "geheim",
        "allow_plaintext": True,
        "runtime_version": "0.1.0",
    }
    vorgaben.update(kwargs)
    return Uploader(**vorgaben)  # type: ignore[arg-type]


# ── Die Anfrage ─────────────────────────────────────────────────────────────────


def test_ein_bild_geht_als_multipart_an_den_ingest_pfad(ingest: type[_Ingest]) -> None:
    ergebnis = uploader_fuer(ingest.port).upload(eintrag(), JPEG)  # type: ignore[attr-defined]

    assert ergebnis.verdikt is Verdikt.ANGENOMMEN
    (anfrage,) = ingest.empfangen
    assert anfrage["path"] == "/api/v1/ingest/cameras/cam-canopy/images"
    assert "multipart/form-data" in str(anfrage["content_type"])
    assert JPEG in bytes(anfrage["body"])  # type: ignore[arg-type]


def test_die_node_header_gehen_mit(ingest: type[_Ingest]) -> None:
    """§15: dieselben Header wie fuer jeden anderen Node, keine eigene Pi-Anmeldung."""
    uploader_fuer(ingest.port).upload(eintrag(), JPEG)  # type: ignore[attr-defined]

    (anfrage,) = ingest.empfangen
    assert anfrage["node_id"] == "edge-growzelt-01"
    assert anfrage["token"] == "geheim"


def test_der_aufnahmezeitpunkt_geht_mit_und_wird_nicht_neu_erzeugt(
    ingest: type[_Ingest],
) -> None:
    """§13: `captured_at` ist der Zeitpunkt der Aufnahme, nicht des Uploads."""
    uploader_fuer(ingest.port).upload(eintrag(), JPEG)  # type: ignore[attr-defined]

    rumpf = bytes(ingest.empfangen[0]["body"]).decode(errors="replace")  # type: ignore[arg-type]
    assert "2026-09-07T14:00:03+00:00" in rumpf
    assert "11111111-2222-3333-4444-555555555555" in rumpf


def test_der_heartbeat_geht_als_json(ingest: type[_Ingest]) -> None:
    ergebnis = uploader_fuer(ingest.port).heartbeat({"queued_images": 3})  # type: ignore[attr-defined]

    assert ergebnis.ok
    (anfrage,) = ingest.empfangen
    assert anfrage["path"] == "/api/v1/ingest/nodes/edge-growzelt-01/heartbeat"
    assert json.loads(bytes(anfrage["body"]))["queued_images"] == 3  # type: ignore[arg-type]


# ── Nur HTTPS ───────────────────────────────────────────────────────────────────


def test_klartext_wird_ohne_ausdrueckliche_erlaubnis_abgelehnt() -> None:
    """§24: „nur HTTPS".

    Und die Ablehnung kommt beim Bauen, nicht beim ersten Upload: ein Token im Klartext
    durchs Netz ist kein Fehler, den man einer Vorgabe ueberlassen darf.
    """
    with pytest.raises(ValueError, match="HTTPS"):
        Uploader(base_url="http://cloud.example", node_id="n", token="t")


# ── Die Einordnung ──────────────────────────────────────────────────────────────


@pytest.mark.parametrize("status", [401, 403, 413, 422, 400, 404])
def test_endgueltige_antworten_werden_nicht_wiederholt(ingest: type[_Ingest], status: int) -> None:
    """§21: „Nicht erneut versuchen bei eindeutig permanenten Fehlern."

    Ein falscher Token wird nicht durch Warten richtig. Wiederholen wuerde den Fehler
    verstecken und die Warteschlange volllaufen lassen.
    """
    ingest.status = status
    ergebnis = uploader_fuer(ingest.port).upload(eintrag(), JPEG)  # type: ignore[attr-defined]

    assert ergebnis.verdikt is Verdikt.ENDGUELTIG
    assert ergebnis.status == status


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_voruebergehende_antworten_kommen_spaeter_dran(ingest: type[_Ingest], status: int) -> None:
    ingest.status = status
    ergebnis = uploader_fuer(ingest.port).upload(eintrag(), JPEG)  # type: ignore[attr-defined]

    assert ergebnis.verdikt is Verdikt.SPAETER


def test_ein_unbekannter_status_gilt_als_voruebergehend(ingest: type[_Ingest]) -> None:
    """**Im Zweifel warten.** Ein neuer Statuscode aus einem Reverse Proxy ist
    wahrscheinlicher als ein neuer Grund, endgueltig aufzugeben — und die Aufnahme
    wegzuwerfen waere unumkehrbar."""
    ingest.status = 418
    ergebnis = uploader_fuer(ingest.port).upload(eintrag(), JPEG)  # type: ignore[attr-defined]

    assert ergebnis.verdikt is Verdikt.SPAETER


def test_eine_tote_leitung_ist_voruebergehend() -> None:
    """Kein Server auf dem Port: „Connection refused" — genau der Fall aus §11."""
    ergebnis = uploader_fuer(1, base_url="http://127.0.0.1:9").upload(eintrag(), JPEG)

    assert ergebnis.verdikt is Verdikt.SPAETER
    assert ergebnis.status is None


def test_ein_unbekannter_name_ist_voruebergehend() -> None:
    """DNS-Fehler (§21). Ein Nameserver, der gerade nicht antwortet, darf keine Aufnahme
    kosten."""
    ergebnis = uploader_fuer(1, base_url="http://kein-solcher-name.invalid").upload(eintrag(), JPEG)

    assert ergebnis.verdikt is Verdikt.SPAETER


# ── Das Zurueckweichen ──────────────────────────────────────────────────────────


def test_der_abstand_verdoppelt_sich_bis_zur_obergrenze() -> None:
    """§21: 30 s, 60 s, 120 s, 240 s … hoechstens 30 min."""
    ohne_streuung = {"initial": 30.0, "maximum": 1800.0, "jitter": 0.0}

    assert backoff(1, **ohne_streuung) == 30
    assert backoff(2, **ohne_streuung) == 60
    assert backoff(3, **ohne_streuung) == 120
    assert backoff(4, **ohne_streuung) == 240


def test_der_abstand_bleibt_unter_der_obergrenze() -> None:
    """Auch nach einer Woche ohne Netz — und ohne dass `2**n` unterwegs entgleist."""
    for versuche in (10, 50, 5000):
        assert backoff(versuche, initial=30.0, maximum=1800.0, jitter=0.0) == 1800


def test_die_streuung_liegt_im_erwarteten_band() -> None:
    """**Der Zufall ist nicht Kosmetik** (§21): ohne ihn kommen nach einem Cloud-Ausfall
    alle Nodes exakt gleichzeitig wieder und legen sie im Moment der Erholung erneut um.
    """
    werte = [backoff(3, initial=30.0, maximum=1800.0, jitter=0.2) for _ in range(200)]

    assert all(96 <= wert <= 144 for wert in werte)  # 120 s ± 20 %
    assert len(set(werte)) > 100  # nicht alle gleich


def test_der_erste_fehlversuch_ergibt_den_anfangsabstand() -> None:
    assert backoff(1, initial=30.0, maximum=1800.0, jitter=0.0) == 30
    # Auch ein unsinniger Zaehler darf nicht in eine negative Wartezeit laufen.
    assert backoff(0, initial=30.0, maximum=1800.0, jitter=0.0) == 30
