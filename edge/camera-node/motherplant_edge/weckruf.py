"""Der Weckruf der Live-Ansicht (WP-450, ADR-0034).

**Ein einziger Hintergrund-Thread, sonst bleibt der Dienst einschleifig.** Der Node hat
keinen offenen Port und erfuhr bisher erst beim Konfigurationsabruf (hoechstens alle 60 s,
ADR-0029), dass jemand die Live-Ansicht oeffnet. Dieser Thread haelt stattdessen eine
kurze Anfrage an die Anlage offen (`GET .../stream-wait`) und weckt die Hauptschleife,
sobald sich etwas aendert — Wartezeit bis zum ersten Bild: eine Sekunde plus Aufnahme,
statt bis zu einer Minute.

**Er tut genau eine Sache und beruehrt nichts anderes.** Er liest keine Kamera, schreibt
keine Datei und teilt mit der Hauptschleife nur zwei Dinge: den zuletzt gemeldeten
Zeitpunkt (unter einer Sperre) und ein `Event`, das die Hauptschleife aus ihrem Schlaf
holt. Faellt er aus, bleibt der Konfigurationsabruf der Weg — die Live-Ansicht ist dann so
langsam wie vorher, aber nicht kaputt (Local First, §1).
"""

from __future__ import annotations

import logging
import threading
import time as zeit
from datetime import datetime

from motherplant_edge.fernkonfig import zeitpunkt_lesen
from motherplant_edge.uploader import Uploader

log = logging.getLogger("motherplant-camera-edge")

WARTEN_S = 20.0
"""So lange haelt eine einzelne Anfrage hoechstens offen. Unter den 25 s, die die Anlage
zulaesst, und unter jeder ueblichen Leerlaufgrenze eines Proxys."""

PAUSE_NACH_FEHLER_S = 5.0
"""Wartezeit nach einem Fehlschlag, damit ein toter Weg keine enge Schleife ergibt."""

AUFGEBEN_NACH = 3
"""Antwortet die Anlage so oft in Folge mit 404/405, kennt sie den Weg nicht (eine
aeltere Cloud) — dann wird nicht weiter gefragt, der Konfigurationsabruf genuegt."""


class Weckruf:
    def __init__(self, uploader: Uploader, camera_id: str, aufwecken: threading.Event) -> None:
        self._uploader = uploader
        self._camera_id = camera_id
        self._aufwecken = aufwecken
        self._sperre = threading.Lock()
        self._stand: datetime | None = None
        self._laeuft = False
        self._thread: threading.Thread | None = None

    @property
    def stream_requested_until(self) -> datetime | None:
        """Der zuletzt gemeldete Zeitpunkt — `None`, solange die Anlage nichts sagte."""
        with self._sperre:
            return self._stand

    def bekannt_machen(self, wert: datetime | None) -> None:
        """Nimmt einen Stand aus dem gewoehnlichen Konfigurationsabruf entgegen, damit
        der Weckruf nicht gegen einen veralteten Wert fragt und sofort zurueckkehrt."""
        with self._sperre:
            if wert is not None and (self._stand is None or wert > self._stand):
                self._stand = wert

    def starten(self) -> None:
        if self._thread is not None:
            return
        self._laeuft = True
        self._thread = threading.Thread(target=self._schleife, name="weckruf", daemon=True)
        self._thread.start()

    def stoppen(self) -> None:
        # Kein `join`: der Thread steckt evtl. bis zu 20 s in einer Anfrage. Er ist ein
        # Daemon und endet mit dem Prozess; ein `SIGTERM` soll nicht darauf warten.
        self._laeuft = False

    def _schleife(self) -> None:
        fehlversuche = 0
        while self._laeuft:
            with self._sperre:
                bekannt = self._stand
            antwort = self._uploader.stream_wait(self._camera_id, bekannt, WARTEN_S)
            if antwort is None:
                if self._uploader.letzter_status in (404, 405):
                    fehlversuche += 1
                    if fehlversuche >= AUFGEBEN_NACH:
                        log.info("Weckruf: die Anlage kennt den Weg nicht — bleibe beim Abruf")
                        return
                self._pause(PAUSE_NACH_FEHLER_S)
                continue
            fehlversuche = 0
            try:
                neu = zeitpunkt_lesen(antwort.get("stream_requested_until"))
            except ValueError:
                self._pause(PAUSE_NACH_FEHLER_S)
                continue
            with self._sperre:
                geaendert = neu != self._stand
                self._stand = neu
            if geaendert:
                self._aufwecken.set()

    def _pause(self, sekunden: float) -> None:
        ende = zeit.monotonic() + sekunden
        while self._laeuft and zeit.monotonic() < ende:
            zeit.sleep(0.2)
