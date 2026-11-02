"""Der Upload und seine Wiederholung (CAMERA_EDGE_NODE.md §14, §21).

**Die eigentliche Entscheidung dieses Moduls ist nicht das Senden, sondern die
Einordnung der Antwort.** Ein Timeout und ein falscher Token sehen aus der Ferne gleich
aus — beides „hat nicht funktioniert" — und muessen entgegengesetzt behandelt werden:

- **spaeter nochmal** (§21): Timeout, DNS, Verbindung abgelehnt, 429, 502, 503, 504. Die
  Aufnahme bleibt in der Warteschlange, der Abstand waechst.
- **sichtbarer Fehlerzustand** (§21): 401 falscher Token, 403 fremde Kamera, 413 Bild zu
  gross. Ein Wiederholen aendert daran nichts; es wuerde nur den Fehler verstecken und
  die Warteschlange volllaufen lassen.

Ohne `requests` oder `httpx`, mit `http.client`/`urllib.parse` aus der
Standardbibliothek. §24 verlangt „Dependencies minimal halten", und der Dienst laeuft
auf Raspberry Pi OS Lite: ein Multipart-Rumpf ist ein paar Zeilen, eine Abhaengigkeit
mit Unterabhaengigkeiten ist eine Baustelle bei jedem Update.
"""

from __future__ import annotations

import contextlib
import http.client
import json
import logging
import random
import socket
import ssl
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any
from urllib.parse import urlencode, urlsplit

from motherplant_edge.spool import Eintrag

log = logging.getLogger("motherplant-camera-edge")

HEADER_NODE_ID = "X-Node-Id"
HEADER_NODE_TOKEN = "X-Node-Token"
"""Dieselben Header wie fuer jeden anderen Node (§15, ADR-0008).

Ausdruecklich **keine** eigene Raspberry-Pi-Authentifizierung: eine zweite Art, sich
anzumelden, waere eine zweite Stelle, an der sie falsch sein kann.
"""

PERMANENT_STATUS = frozenset({400, 401, 403, 404, 405, 413, 415, 422})
"""Antworten, bei denen ein zweiter Versuch dasselbe ergibt.

`404` gehoert dazu, obwohl es verlockend ist, es fuer einen Tippfehler in der URL zu
halten, der sich von selbst behebt: eine Kamera, die es nicht gibt, gibt es beim
naechsten Versuch auch nicht. Sichtbar werden ist hier mehr wert als hoffen.
"""

TEMPORARY_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504, 507, 509})
"""Antworten, die vergehen. `500` ist dabei: ein Fehler in der Cloud ist deren Baustelle,
und die Aufnahme soll ihn ueberleben."""


class Verdikt(Enum):
    """Wie der Versuch ausgegangen ist."""

    ANGENOMMEN = "angenommen"
    SPAETER = "spaeter"
    ENDGUELTIG = "endgueltig"


@dataclass(frozen=True, slots=True)
class Ergebnis:
    verdikt: Verdikt
    status: int | None = None
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.verdikt is Verdikt.ANGENOMMEN


class Uploader:
    """Schickt Aufnahmen an den Cloud-Ingest.

    **Die Verbindung wird wiederverwendet, nicht der Aufbau** (WP-390). Vorher baute
    jede einzelne Anfrage — jeder Konfigurationsabruf, jedes Live-Bild alle `TICK_S`,
    jeder Upload — ueber `urllib.request.urlopen` eine eigene, neue TCP+TLS-Verbindung
    auf. Im lokalen Netz ist das unsichtbar; zu einem entfernten Server kostet ein
    kompletter Handshake einen zusaetzlichen Umlauf **pro Anfrage**, und bei der
    Live-Ansicht (ein Bild alle 5s, solange sie offen ist) summiert sich das spuerbar.
    `http.client.HTTPConnection`/`HTTPSConnection` haelt die Verbindung stattdessen
    zwischen Aufrufen offen; `_anfrage()` erkennt eine inzwischen vom Server oder einem
    Leerlauf-Timeout geschlossene Verbindung (Keep-Alive ist nie garantiert) und baut
    genau einmal neu auf, statt bei jedem Leerlauf endgueltig aufzugeben.
    """

    def __init__(
        self,
        *,
        base_url: str,
        node_id: str,
        token: str,
        request_timeout_s: float = 60.0,
        allow_plaintext: bool = False,
        runtime_version: str = "",
    ) -> None:
        aufteilung = urlsplit(base_url)
        if aufteilung.scheme != "https" and not allow_plaintext:
            raise ValueError(
                f"cloud.url ist '{aufteilung.scheme}://…' — §24 verlangt HTTPS. "
                "Fuer einen Test gegen denselben Rechner: cloud.allow_plaintext: true."
            )
        self._https = aufteilung.scheme == "https"
        self._host = aufteilung.hostname or ""
        self._port = aufteilung.port
        self._pfad_praefix = aufteilung.path.rstrip("/")
        self._node_id = node_id
        self._token = token
        self._timeout = request_timeout_s
        self._runtime_version = runtime_version
        # Zertifikatspruefung immer an (§24). `create_default_context` prueft Kette und
        # Hostnamen; das ist die Vorgabe und wird hier nur nicht abgeschaltet.
        self._ssl = ssl.create_default_context()
        self._verbindung: http.client.HTTPConnection | None = None
        self.letzter_status: int | None = None
        """HTTP-Status der letzten `stream_wait`-Antwort, sonst `None`."""

    # ── Bild ────────────────────────────────────────────────────────────────────

    def upload(self, eintrag: Eintrag, data: bytes) -> Ergebnis:
        """Laedt eine Aufnahme hoch (§14.1).

        `captured_at` ist der Zeitpunkt **der Aufnahme**, nicht des Uploads (§13). Er
        kommt aus dem Eintrag und wird hier nie neu erzeugt — sonst laege ein Bild, das
        zwei Stunden in der Warteschlange gewartet hat, in der Timeline zwei Stunden
        falsch, und der Vergleich zweier Tage verglichen verschiedene Tageszeiten.
        """
        felder = {
            "capture_id": eintrag.capture_id,
            "captured_at": eintrag.captured_at.isoformat(),
            "width": str(eintrag.width),
            "height": str(eintrag.height),
            "sha256": eintrag.sha256,
            "runtime_version": self._runtime_version or eintrag.runtime_version,
        }
        rumpf, content_type = _multipart(felder, dateiname=f"{eintrag.capture_id}.jpg", data=data)
        pfad = f"{self._pfad_praefix}/api/v1/ingest/cameras/{eintrag.camera_id}/images"
        # **Nicht selbst wiederholbar.** Ob und wann ein gescheiterter Upload erneut
        # versucht wird, entscheidet die Warteschlange mit dem stabilen `capture_id`
        # (§12) — ein stiller zweiter Versuch hier koennte genau den Fall treffen, in
        # dem der Server das Bild schon gespeichert hat und nur die Antwort verloren
        # ging, und legte es dann zweimal ab.
        return self._sende(pfad, rumpf, content_type=content_type, wiederholbar=False)

    # ── Heartbeat ───────────────────────────────────────────────────────────────

    def heartbeat(self, payload: dict[str, Any]) -> Ergebnis:
        """Meldet den Zustand (§22). Ein Fehler hier darf nichts aufhalten."""
        pfad = f"{self._pfad_praefix}/api/v1/ingest/nodes/{self._node_id}/heartbeat"
        rumpf = json.dumps(payload).encode()
        # Ein doppelter Heartbeat ist folgenlos (reiner Zustandsbericht, keine
        # Kennung) — hier darf ein stiller zweiter Versuch stattfinden.
        return self._sende(pfad, rumpf, content_type="application/json", wiederholbar=True)

    # ── Live-Ansicht ────────────────────────────────────────────────────────────

    def stream_wait(
        self, camera_id: str, bekannt: datetime | None, timeout_s: float
    ) -> dict[str, Any] | None:
        """Wartet, bis die Anlage meldet, dass jemand die Live-Ansicht sehen will
        (WP-450, ADR-0034).

        Kehrt zurueck, sobald sich `stream_requested_until` gegenueber `bekannt`
        aendert, spaetestens nach `timeout_s`. **Braucht einen eigenen `Uploader`**, denn
        die Verbindung ist nicht fuer zwei Threads gedacht — der Aufrufer legt dafuer
        eine zweite Instanz an, deren `request_timeout_s` groesser ist als `timeout_s`.

        `None` heisst „nicht erreichbar oder abgelehnt"; der Aufrufer unterscheidet
        `self.letzter_status`, ob es sich lohnt, es weiter zu versuchen.
        """
        pfad = f"{self._pfad_praefix}/api/v1/ingest/cameras/{camera_id}/stream-wait"
        abfrage = {"timeout": f"{timeout_s:g}"}
        if bekannt is not None:
            abfrage["bekannt"] = bekannt.isoformat()
        pfad = f"{pfad}?{urlencode(abfrage)}"
        headers = {HEADER_NODE_ID: self._node_id, HEADER_NODE_TOKEN: self._token}
        self.letzter_status = None
        try:
            status, gelesen = self._anfrage("GET", pfad, None, headers, wiederholbar=True)
        except (TimeoutError, socket.timeout, ssl.SSLError, OSError) as fehler:  # noqa: UP041
            log.debug("Weckruf nicht abrufbar: %s", fehler)
            return None
        self.letzter_status = status
        if status >= 400:
            log.debug("Weckruf abgelehnt (HTTP %s): %s", status, _kurz(gelesen))
            return None
        try:
            geladen = json.loads(gelesen)
        except json.JSONDecodeError:
            return None
        return geladen if isinstance(geladen, dict) else None

    def stream_frame(self, camera_id: str, data: bytes) -> Ergebnis:
        """Schickt ein einzelnes Bild fuer die Live-Ansicht (WP-261, ADR-0030).

        **Kein Feld ausser dem Bild.** Anders als `upload()` gibt es hier keine
        `capture_id`, kein `captured_at`, keine Pruefsumme — ein Live-Bild wird nicht
        abgelegt und hat keine Historie, gegen die es abgeglichen werden muesste. Ein
        Fehlschlag wird vom Aufrufer verschluckt (wie beim Heartbeat): das naechste Bild
        kommt in wenigen Sekunden, ein Wiederholungsversuch waere zu spaet, um noch
        „live" zu sein.
        """
        rumpf, content_type = _multipart({}, dateiname=f"{camera_id}-live.jpg", data=data)
        pfad = f"{self._pfad_praefix}/api/v1/ingest/cameras/{camera_id}/stream-frame"
        # Kein abgelegtes Bild, keine Kennung — ein doppelt geschicktes Live-Bild
        # fällt nirgends auf. Hier darf ein stiller zweiter Versuch stattfinden.
        return self._sende(pfad, rumpf, content_type=content_type, wiederholbar=True)

    # ── Einstellungen abholen ───────────────────────────────────────────────────

    def einstellungen(self, camera_id: str) -> dict[str, Any] | None:
        """Holt die Einstellungen der Kamera aus der Anlage (WP-233, ADR-0029).

        `None` heisst „nicht erreichbar oder abgelehnt" und **nicht** „keine
        Einstellungen": der Aufrufer behaelt dann den letzten bekannten Stand. Ein
        Netzausfall darf die Kamera nicht auf Werkseinstellung zuruecksetzen — Local
        First (§1) heisst, dass der Node ohne die Anlage weiterarbeitet.

        Fehler werden hier verschluckt und protokolliert, nicht geworfen: dieser Abruf
        ist eine Verbesserung des Durchgangs, nie seine Voraussetzung.
        """
        pfad = f"{self._pfad_praefix}/api/v1/ingest/cameras/{camera_id}/config"
        headers = {HEADER_NODE_ID: self._node_id, HEADER_NODE_TOKEN: self._token}
        try:
            # Ein GET ohne Seiteneffekt — ein stiller zweiter Versuch ist immer sicher.
            status, gelesen = self._anfrage("GET", pfad, None, headers, wiederholbar=True)
        except (TimeoutError, socket.timeout, ssl.SSLError, OSError) as fehler:  # noqa: UP041
            log.debug("Einstellungen nicht abrufbar: %s", fehler)
            return None
        if status >= 400:
            log.warning("Einstellungen nicht abrufbar (HTTP %s): %s", status, _kurz(gelesen))
            return None

        try:
            geladen = json.loads(gelesen)
        except json.JSONDecodeError as fehler:
            log.warning("Einstellungen unlesbar: %s", fehler)
            return None
        if not isinstance(geladen, dict):
            log.warning("Einstellungen haben die falsche Form: %s", type(geladen).__name__)
            return None
        return geladen

    # ── Senden ──────────────────────────────────────────────────────────────────

    def _sende(self, pfad: str, rumpf: bytes, *, content_type: str, wiederholbar: bool) -> Ergebnis:
        headers = {
            "Content-Type": content_type,
            HEADER_NODE_ID: self._node_id,
            HEADER_NODE_TOKEN: self._token,
        }
        try:
            status, gelesen = self._anfrage("POST", pfad, rumpf, headers, wiederholbar=wiederholbar)
        except (TimeoutError, socket.timeout) as fehler:  # noqa: UP041
            return Ergebnis(Verdikt.SPAETER, detail=f"Zeitueberschreitung: {fehler}")
        except (ssl.SSLError, OSError) as fehler:
            # DNS, Verbindung abgelehnt, Zertifikat, eine vom Server endgueltig
            # getrennte Leitung. **Auch das Zertifikat ist „spaeter"**: ein
            # abgelaufenes Zertifikat in der Cloud wird erneuert, und bis dahin sollen
            # die Bilder warten, nicht verschwinden.
            return Ergebnis(Verdikt.SPAETER, detail=str(fehler))

        detail = _kurz(gelesen)
        if status < 400:
            return Ergebnis(Verdikt.ANGENOMMEN, status=status, detail=detail)
        if status in PERMANENT_STATUS:
            return Ergebnis(Verdikt.ENDGUELTIG, status=status, detail=detail)
        # `TEMPORARY_STATUS` und jeder unbekannte Status: **im Zweifel spaeter.** Die
        # Alternative waere, eine Aufnahme wegen einer Antwort zu verwerfen, die wir
        # nicht einordnen koennen — und ein neuer Statuscode aus einem Reverse Proxy
        # ist wahrscheinlicher als ein neuer Grund, endgueltig aufzugeben.
        return Ergebnis(Verdikt.SPAETER, status=status, detail=detail)

    # ── Verbindung (WP-390) ─────────────────────────────────────────────────────

    def _verbindung_holen(self) -> http.client.HTTPConnection:
        if self._verbindung is None:
            if self._https:
                self._verbindung = http.client.HTTPSConnection(
                    self._host, self._port, timeout=self._timeout, context=self._ssl
                )
            else:
                self._verbindung = http.client.HTTPConnection(
                    self._host, self._port, timeout=self._timeout
                )
        return self._verbindung

    def _verbindung_schliessen(self) -> None:
        if self._verbindung is not None:
            with contextlib.suppress(OSError):
                self._verbindung.close()
            self._verbindung = None

    def _einmal_senden(
        self, methode: str, pfad: str, rumpf: bytes | None, headers: dict[str, str]
    ) -> tuple[int, bytes]:
        verbindung = self._verbindung_holen()
        verbindung.request(methode, pfad, body=rumpf, headers=headers)
        antwort = verbindung.getresponse()
        return antwort.status, antwort.read()

    def _anfrage(
        self,
        methode: str,
        pfad: str,
        rumpf: bytes | None,
        headers: dict[str, str],
        *,
        wiederholbar: bool,
    ) -> tuple[int, bytes]:
        """Eine Anfrage ueber die wiederverwendete Verbindung.

        **Ein Wiederholungsversuch nur, wenn ein zweiter, identischer Versuch dem
        Server nicht schaden kann.** Der Server kann eine Leerlaufverbindung
        jederzeit schliessen, und zwischen zwei Aufrufen koennen Minuten liegen — der
        erste Schreibversuch auf einer inzwischen so geschlossenen Verbindung
        schlaegt dann mit einem Verbindungsfehler fehl. Ob dieser Fehler bedeutet
        „der Server hat nichts gesehen" oder „der Server hat die Anfrage bereits
        verarbeitet, nur die Antwort ging verloren", laesst sich von hier aus nicht
        unterscheiden (dieselbe Unklarheit wie bei jedem Timeout, siehe Moduldoc).

        **Deshalb entscheidet der Aufrufer, nicht die Verbindung.** `wiederholbar`
        ist `True` nur dort, wo ein zweiter, identischer Versuch folgenlos waere
        (`einstellungen()`: ein GET ohne Seiteneffekt; `heartbeat()`/`stream_frame()`:
        ein doppelter Zustandsbericht bzw. ein doppelt geschicktes, nirgends
        abgelegtes Live-Bild). Bei `upload()` ist es `False` — dort koennte ein
        stiller zweiter Versuch genau den Fall treffen, in dem der Server das Bild
        bereits gespeichert hat (§12,
        `test_eine_verlorene_antwort_ergibt_denselben_capture_id_beim_zweiten_versuch`)
        und legte es dann zweimal ab. Ob und wann ein gescheiterter Upload erneut
        versucht wird, entscheidet dort bewusst die Warteschlange mit dem stabilen
        `capture_id`, nicht diese Ebene.
        """
        try:
            return self._einmal_senden(methode, pfad, rumpf, headers)
        except (
            http.client.BadStatusLine,
            http.client.RemoteDisconnected,
            ConnectionError,
            BrokenPipeError,
        ):
            self._verbindung_schliessen()
            if not wiederholbar:
                raise
        except Exception:
            self._verbindung_schliessen()
            raise
        try:
            return self._einmal_senden(methode, pfad, rumpf, headers)
        except Exception:
            self._verbindung_schliessen()
            raise


def _kurz(rumpf: bytes, grenze: int = 300) -> str:
    """Die Antwort fuers Log — gekuerzt und ohne Zeilenumbrueche.

    Eine Fehlerseite kann eine ganze HTML-Datei sein; im Journal steht sie dann quer
    ueber den Bildschirm und verdeckt die Zeile, die zaehlt.
    """
    text = rumpf.decode(errors="replace").strip().replace("\n", " ")
    return text[:grenze]


def _multipart(felder: dict[str, str], *, dateiname: str, data: bytes) -> tuple[bytes, str]:
    """Baut einen `multipart/form-data`-Rumpf (§14.1).

    Die Grenze ist eine Zufalls-UUID: sie darf im Inhalt nicht vorkommen, und ein JPEG
    enthaelt beliebige Bytes.

    Der Dateiname wird mitgeschickt, weil das Format ihn vorsieht — **die Cloud darf ihn
    nicht als Pfad verwenden** (§24), und sie tut es nicht: der Ablagepfad entsteht dort
    aus ID und Aufnahmedatum.
    """
    grenze = f"----motherplant-{uuid.uuid4().hex}"
    teile: list[bytes] = []
    for name, wert in felder.items():
        teile.append(
            f'--{grenze}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{wert}\r\n".encode()
        )
    teile.append(
        f'--{grenze}\r\nContent-Disposition: form-data; name="image"; '
        f'filename="{dateiname}"\r\nContent-Type: image/jpeg\r\n\r\n'.encode()
    )
    teile.append(data)
    teile.append(f"\r\n--{grenze}--\r\n".encode())
    return b"".join(teile), f"multipart/form-data; boundary={grenze}"


_MAX_STUFE = 32
"""Obergrenze fuer den Verdoppelungsschritt.

`initial * 2**32` liegt bei jeder brauchbaren Anfangswartezeit weit ueber jedem
`maximum`; hoeher zu zaehlen aendert das Ergebnis nicht und bringt nur den
Ueberlauf.
"""


def backoff(versuche: int, *, initial: float, maximum: float, jitter: float = 0.2) -> float:
    """Der Abstand bis zum naechsten Versuch (§21).

    30 s, 60 s, 120 s, 240 s … bis hoechstens 30 min, mit einem kleinen Zufallsanteil.

    **Der Zufall ist nicht Kosmetik.** Nach einem Cloud-Ausfall haben alle Nodes ihren
    letzten Fehlversuch zur gleichen Zeit; ohne Streuung kommen sie exakt gleichzeitig
    wieder — und legen die Cloud im Moment ihrer Erholung erneut um.

    `versuche` ist die Anzahl der **bisherigen** Fehlversuche: nach dem ersten Fehler
    kommt `initial`.
    """
    # **Der Exponent wird begrenzt, nicht erst das Ergebnis.** `2.0**5000` ist kein
    # grosser Wert, sondern ein `OverflowError` — und ein Node, der eine Woche offline
    # war, hat genau solche Zaehler. Gefunden von
    # `test_der_abstand_bleibt_unter_der_obergrenze`.
    stufe = min(max(0, versuche - 1), _MAX_STUFE)
    wartezeit = min(initial * 2.0**stufe, maximum)
    return wartezeit * (1.0 + random.uniform(-jitter, jitter))
