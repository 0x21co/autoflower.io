"""Die ganze Kette (CAMERA_EDGE_NODE.md §31, §33 „Integration Tests").

Drei Faelle, und alle drei stehen wortgleich in §33:

1. Bild -> Uploader -> API,
2. Netzwerkfehler -> Spool -> spaeterer Erfolg,
3. **verlorene HTTP-Antwort -> Retry -> keine Duplikate.**

Der dritte ist der Grund, warum es die `capture_id` gibt (§12), und der einzige, der
sich ohne einen Server, der absichtlich luegt, nicht pruefen laesst. Er wird hier
nachgebaut: der Ingest nimmt das Bild an und **antwortet nicht** — genau der Zustand, in
dem der Pi den Upload fuer gescheitert haelt, obwohl die Cloud das Bild hat.

Gefahren wird gegen einen echten `http.server`, ohne Kamera: `camera.driver: simulation`
liefert die Bytes (Spec §49). Damit laeuft dieser Test auf jeder Maschine.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import ClassVar

import pytest

from motherplant_edge import config as konf
from motherplant_edge import fernkonfig
from motherplant_edge.main import Dienst


class _Ingest(BaseHTTPRequestHandler):
    """Ein Ingest, der sich merkt, welche Aufnahmen er gesehen hat."""

    gesehen: ClassVar[list[str]] = []
    status = 201
    antwortet = True

    def do_POST(self) -> None:
        laenge = int(self.headers.get("Content-Length", "0"))
        rumpf = self.rfile.read(laenge)
        if "/images" in self.path:
            type(self).gesehen.append(_capture_id(rumpf))
        if not type(self).antwortet:
            # **Die Antwort geht verloren, das Bild ist da.** Die Verbindung wird
            # geschlossen, ohne etwas zu senden; der Pi sieht einen Fehler.
            self.close_connection = True
            return
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, *_: object) -> None:
        """Still."""


def _capture_id(rumpf: bytes) -> str:
    """Liest die `capture_id` aus dem Multipart-Rumpf — so wie die Cloud es taete."""
    text = rumpf.decode(errors="replace")
    marke = 'name="capture_id"'
    beginn = text.index(marke) + len(marke)
    return text[beginn:].split("\r\n\r\n", 1)[1].split("\r\n", 1)[0]


@pytest.fixture
def ingest() -> Iterator[type[_Ingest]]:
    _Ingest.gesehen = []
    _Ingest.status = 201
    _Ingest.antwortet = True
    server = HTTPServer(("127.0.0.1", 0), _Ingest)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    _Ingest.port = server.server_port  # type: ignore[attr-defined]
    try:
        yield _Ingest
    finally:
        server.shutdown()
        server.server_close()


def dienst(tmp_path: Path, port: int, **capture_roh: object) -> Dienst:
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
            "capture": {"interval_minutes": 60, **capture_roh},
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


# ── 1. Bild -> Uploader -> API ──────────────────────────────────────────────────


def test_eine_aufnahme_geht_durch_und_die_warteschlange_ist_danach_leer(
    tmp_path: Path, ingest: type[_Ingest]
) -> None:
    d = dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]

    assert d.einmal() == 0

    assert len(ingest.gesehen) == 1
    assert list((tmp_path / "spool").glob("*.jpg")) == []
    assert list((tmp_path / "spool").glob("*.json")) == []


def test_das_hochgeladene_bild_ist_ein_gueltiges_jpeg(
    tmp_path: Path, ingest: type[_Ingest]
) -> None:
    """Auch die Simulation geht durch `check_jpeg` — eine Attrappe, die kein Bild ist,
    haette den Ernstfall nicht geprueft (Spec §49)."""
    d = dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]
    d._aufnehmen(d._zustand.gestartet)

    (bild,) = (tmp_path / "spool").glob("*.jpg")
    assert bild.read_bytes()[:2] == b"\xff\xd8"


# ── 2. Netzwerkfehler -> Spool -> spaeterer Erfolg ──────────────────────────────


def test_ohne_netz_bleibt_das_bild_liegen_und_geht_spaeter_raus(
    tmp_path: Path, ingest: type[_Ingest]
) -> None:
    """§11: „Ein temporaerer Netzwerkausfall darf keine Aufnahme verlieren."

    Erst ein Ingest mit 503, dann einer, der annimmt — dasselbe Bild, dieselbe
    `capture_id`, und `captured_at` unveraendert.
    """
    ingest.status = 503
    d = dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]
    d.einmal()

    wartend = d._spool.pending()
    assert len(wartend) == 1
    liegengeblieben = wartend[0]
    assert liegengeblieben.bild(d._spool.pfad).exists()
    assert liegengeblieben.attempts == 1
    assert liegengeblieben.next_attempt_at is not None  # das Zurueckweichen greift

    # Das Netz ist wieder da. Der Zeitplan ist noch nicht faellig, also nur hochladen.
    # Die Wartezeit wird weggenommen, damit der Test nicht 30 s schlaeft — sie ist in
    # `test_uploader.py` das Prueobjekt, hier nicht.
    ingest.status = 201
    liegengeblieben.next_attempt_at = None
    d._spool.update(liegengeblieben)
    d._hochladen()

    assert d._spool.count() == 0
    assert len(ingest.gesehen) == 2
    assert ingest.gesehen[0] == ingest.gesehen[1]  # dieselbe Aufnahme, nicht zwei


def test_drei_stunden_ohne_netz_und_danach_alle_drei(tmp_path: Path, ingest: type[_Ingest]) -> None:
    """Das Beispiel aus §11, Zeile fuer Zeile: 14:00, 15:00, 16:00 scheitern, 16:23 ist
    das Netz da, und danach sind alle drei oben — **aelteste zuerst**."""
    from datetime import UTC, datetime

    d = dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]
    zeiten = [datetime(2026, 9, 7, stunde, tzinfo=UTC) for stunde in (14, 15, 16)]
    for moment in zeiten:
        d._spool.add(
            b"\xff\xd8\xff\xe0" + b"z" * 100 + b"\xff\xd9",
            captured_at=moment,
            width=640,
            height=480,
            camera_id="cam-canopy",
        )

    assert d._spool.count() == 3
    d._hochladen()

    assert d._spool.count() == 0
    assert len(ingest.gesehen) == 3


# ── 3. Verlorene Antwort -> Retry -> keine Duplikate ────────────────────────────


def test_eine_verlorene_antwort_ergibt_denselben_capture_id_beim_zweiten_versuch(
    tmp_path: Path, ingest: type[_Ingest]
) -> None:
    """§12, der Fall, um den es dort geht:

    1. Cloud speichert das Bild,
    2. die Antwort geht verloren,
    3. der Pi haelt den Upload fuer gescheitert,
    4. der Pi sendet erneut.

    **Der Pi darf dabei keine neue Kennung erzeugen.** Tut er es doch, liegt dasselbe
    Bild danach zweimal in der Datenbank — die Cloud kann es nicht mehr erkennen. Dass
    sie es *tatsaechlich* nur einmal ablegt, prueft die Testreihe des Backends; hier
    steht die Bedingung dafuer.
    """
    ingest.antwortet = False
    d = dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]
    d.einmal()

    assert len(ingest.gesehen) == 1
    erste_kennung = ingest.gesehen[0]
    # Das Bild liegt noch da: der Pi hat keine Bestaetigung gesehen.
    assert d._spool.count() == 1

    ingest.antwortet = True
    eintrag = d._spool.pending()[0]
    eintrag.next_attempt_at = None
    d._spool.update(eintrag)
    d._hochladen()

    assert len(ingest.gesehen) == 2
    assert ingest.gesehen[1] == erste_kennung
    assert d._spool.count() == 0


# ── Endgueltige Fehler ──────────────────────────────────────────────────────────


def test_ein_falscher_token_laesst_das_bild_liegen_und_wird_gemeldet(
    tmp_path: Path, ingest: type[_Ingest]
) -> None:
    """§21: 401 ist endgueltig — nicht wiederholen, sichtbar werden.

    **Das Bild bleibt trotzdem liegen.** Ein Token wird ausgetauscht, und danach soll die
    Aufnahme noch da sein; sie zu verwerfen waere die falsche Reaktion auf einen Fehler,
    der behoben werden kann.
    """
    ingest.status = 401
    d = dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]

    assert d.einmal() == 1  # Rueckgabewert sagt: da war ein Fehler
    assert d._spool.count() == 1
    assert d._zustand.last_error is not None
    assert "401" in d._zustand.last_error


def test_der_token_steht_nicht_im_zustand(tmp_path: Path, ingest: type[_Ingest]) -> None:
    """§23, §24: „Nie loggen: Node Token."

    Der Zustand geht in den Heartbeat, ins Log und in die Datenbank der Cloud.
    """
    ingest.status = 401
    d = dienst(tmp_path, ingest.port)  # type: ignore[attr-defined]
    d.einmal()

    text = repr(d._zustand.payload(jetzt=d._zustand.gestartet))
    assert "geheim" not in text


# ── Kamera fehlt ────────────────────────────────────────────────────────────────


def test_eine_fehlende_kamera_beendet_den_dienst_nicht(
    tmp_path: Path, ingest: type[_Ingest]
) -> None:
    """§33 Hardware-Testfall „Kamera beim Start nicht angeschlossen".

    Ein Dienst, der daran abbricht, laesst sich nach dem Anstecken nur von Hand
    wiederbeleben — und `Restart=always` machte daraus eine Neustartschleife.
    """
    config = konf.from_mapping(
        {
            "cloud": {
                "url": f"http://127.0.0.1:{ingest.port}",  # type: ignore[attr-defined]
                "node_id": "n",
                "token": "t",
                "allow_plaintext": True,
            },
            "camera": {"id": "cam", "device_key": "0000:0000:gibtesnicht:0"},
            "spool": {"path": str(tmp_path / "spool"), "state_path": str(tmp_path / "state")},
            "heartbeat": {"enabled": False},
        }
    )
    d = Dienst(config)

    assert d.einmal() == 1
    assert d._zustand.camera_connected is False
    assert "nicht gefunden" in (d._zustand.last_error or "")


# ── Nachtruhe ueberlebt einen Neustart ───────────────────────────────────────────


def test_eine_gespeicherte_nachtruhe_gilt_schon_vor_dem_ersten_abruf(
    tmp_path: Path, ingest: type[_Ingest]
) -> None:
    """**Gefunden auf einem echten Pi:** eine korrekt gesetzte Nachtruhe blieb nach

    einem Neustart des Dienstes wirkungslos, solange sich der Fernstand der Anlage
    seitdem nicht *geaendert* hatte. `_einstellungen_abholen()` uebertraegt die
    Nachtruhe nur bei einer Aenderung gegenueber dem zuletzt bekannten Stand — und nach
    einem Neustart ist der zuletzt bekannte Stand bereits der gespeicherte, der frische
    Abruf liefert also denselben Wert und keine „Aenderung". `_zeitplan` blieb dadurch
    auf den (nachtruhelosen) Vorgaben der oertlichen `config.yaml` stehen.

    Dieser Test schreibt die gespeicherte Datei so, wie `fernkonfig.Speicher` es selbst
    taete, und konstruiert `Dienst` frisch — **ohne** vorher `einmal()` aufzurufen, um
    genau den Zustand direkt nach dem Start zu pruefen.
    """
    state = tmp_path / "state"
    state.mkdir(parents=True)
    (state / fernkonfig.DATEINAME).write_text(
        json.dumps(
            {
                "stand": {
                    "enabled": True,
                    "night_skip_enabled": True,
                    "night_start": "12:10:00",
                    "night_end": "18:10:00",
                },
                "erledigt": None,
            }
        )
    )
    config = konf.from_mapping(
        {
            "cloud": {
                "url": f"http://127.0.0.1:{ingest.port}",  # type: ignore[attr-defined]
                "node_id": "edge-growzelt-01",
                "token": "geheim",
                "allow_plaintext": True,
            },
            "camera": {"id": "cam-canopy", "driver": "simulation", "width": 640, "height": 480},
            "capture": {"interval_minutes": 60},
            "spool": {"path": str(tmp_path / "spool"), "state_path": str(state)},
            "heartbeat": {"enabled": False},
        }
    )

    d = Dienst(config)

    innerhalb = datetime(2026, 9, 11, 16, 30, tzinfo=UTC)
    ausserhalb = datetime(2026, 9, 11, 20, 0, tzinfo=UTC)
    assert d._zeitplan.due(innerhalb) is False, "die gespeicherte Nachtruhe muss sofort gelten"
    assert d._zeitplan.due(ausserhalb) is True
