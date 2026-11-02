"""Live-Ansicht einer Kamera — rollierende Einzelbilder, kein Video (WP-261, ADR-0030).

**Warum hier kein Video-Codec und kein WebRTC steht.** Die Begruendung ist ausfuehrlich
in ADR-0030 festgehalten; kurz: eine entfernte Kamera haengt an einem Edge Node, der
absichtlich einschleifig und blockierend ist (`edge/camera-node/motherplant_edge/main.py`)
und alle paar Sekunden einen Durchgang macht — kein Platz fuer eine gehaltene
Video-Verbindung, ohne die Architektur des Node umzubauen, die ADR-0029 aus gutem Grund
so gelassen hat. Eine Kamera am Hub liesse ein echtes Video zu, aber **beide Wege sollen
sich gleich verhalten** — sonst waere „live" zweierlei, je nachdem, wo die Kamera haengt.

**Dieses Modul haelt darum nur das juengste Bild je Kamera**, nicht eine Historie. Eine
Live-Ansicht zeigt „gerade jetzt", keine Aufnahme wird abgelegt (§26 bleibt unberuehrt:
die Bildtabelle enthaelt nach wie vor nur echte Aufnahmen, kein Live-Frame taucht in der
Galerie oder im Zeitraffer auf).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Coroutine
from dataclasses import dataclass, field
from typing import Any

from core.logging import get_logger

log = get_logger(__name__)


@dataclass
class _Kanal:
    """Ein Kamera-Kanal: das juengste Bild und wer gerade zusieht."""

    frame: bytes | None = None
    abonnenten: dict[int, asyncio.Queue[bytes]] = field(default_factory=dict)
    naechste_id: int = 0


class StreamHub:
    """Verteilt Einzelbilder einer Kamera an alle, die gerade zusehen.

    **Rein im Speicher, bewusst.** Ein Neustart des Backends beendet jede Live-Ansicht —
    das ist hinnehmbar, weil eine Ansicht ohnehin nur so lange etwas zeigt, wie jemand
    hinsieht (§26, „kein leeres Bild als Ersatz" gilt sinngemaess: ein Frame aus der Zeit
    vor dem Neustart waere ein Standbild, das wie live aussieht und keins mehr ist).
    """

    def __init__(self) -> None:
        self._kanaele: dict[str, _Kanal] = {}
        self._sperre = asyncio.Lock()
        self._lokale_laeufe: dict[str, asyncio.Task[None]] = {}
        self._anfragen: dict[str, asyncio.Event] = {}

    def anfrage_ereignis(self, camera_id: str) -> asyncio.Event:
        """Das Ereignis, auf das ein wartender Edge Node lauscht (WP-451, ADR-0034).

        **Vor dem Lesen der Datenbank holen, danach warten** — so geht kein Wecken
        zwischen Lesen und Warten verloren. Nur im Speicher und je Prozess: bei mehreren
        Backend-Prozessen greift stattdessen die regelmaessige Nachpruefung im Endpunkt.
        """
        return self._anfragen.setdefault(camera_id, asyncio.Event())

    def anfrage_melden(self, camera_id: str) -> None:
        """Weckt jeden, der auf diese Kamera wartet. Das Ereignis wird verbraucht; der
        naechste Wartende bekommt ein frisches."""
        ereignis = self._anfragen.pop(camera_id, None)
        if ereignis is not None:
            ereignis.set()

    async def veroeffentlichen(self, camera_id: str, frame: bytes) -> None:
        """Ein neues Bild fuer diese Kamera — geht an alle wartenden Betrachter.

        **Ohne Abonnenten wird nichts aufgehoben.** Ein Edge Node, der weiter Bilder
        schickt, obwohl der letzte Betrachter schon weg ist (der Zeitstempel
        `stream_requested_until` laeuft erst kurz danach ab), soll dafuer keinen Speicher
        anhaeufen — das juengste Bild reicht, es wird einfach ueberschrieben.
        """
        async with self._sperre:
            kanal = self._kanaele.setdefault(camera_id, _Kanal())
            kanal.frame = frame
            abonnenten = list(kanal.abonnenten.values())
        for warteschlange in abonnenten:
            # **Voll heisst: der Betrachter ist zu langsam, nicht die Quelle zu schnell.**
            # Das aelteste ungesehene Bild wird verworfen, nie das neue — eine Live-Ansicht
            # zeigt die Gegenwart, kein Nachholen einer Warteschlange.
            if warteschlange.full():
                with contextlib.suppress(asyncio.QueueEmpty):  # Race, harmlos
                    warteschlange.get_nowait()
            warteschlange.put_nowait(frame)

    async def abonnieren(self, camera_id: str) -> tuple[int, asyncio.Queue[bytes]]:
        """Meldet einen Betrachter an. Gibt sofort das juengste bekannte Bild mit, falls
        vorhanden — sonst waere der erste Moment einer Live-Ansicht ein leerer Bildschirm,
        obwohl schon ein Bild da ist."""
        async with self._sperre:
            kanal = self._kanaele.setdefault(camera_id, _Kanal())
            kanal.naechste_id += 1
            abonnenten_id = kanal.naechste_id
            warteschlange: asyncio.Queue[bytes] = asyncio.Queue(maxsize=2)
            if kanal.frame is not None:
                warteschlange.put_nowait(kanal.frame)
            kanal.abonnenten[abonnenten_id] = warteschlange
            anzahl = len(kanal.abonnenten)
        log.debug(
            "Live-Ansicht: Betrachter angemeldet",
            extra={"kamera": camera_id, "betrachter": anzahl},
        )
        return abonnenten_id, warteschlange

    async def abbestellen(self, camera_id: str, abonnenten_id: int) -> int:
        """Meldet einen Betrachter ab. Gibt die verbleibende Anzahl zurueck.

        **Beendet auch eine laufende lokale Aufnahmeschleife**, sobald niemand mehr
        zusieht (`abonnieren_mit_lokalem_lauf`) — eine Kamera am Hub soll nicht
        weiteraufnehmen, wenn die Live-Ansicht niemand mehr offen hat.
        """
        aufgabe: asyncio.Task[None] | None = None
        async with self._sperre:
            kanal = self._kanaele.get(camera_id)
            if kanal is None:
                return 0
            kanal.abonnenten.pop(abonnenten_id, None)
            anzahl = len(kanal.abonnenten)
            if anzahl == 0:
                # Kein Bild mehr aufheben, wenn niemand zusieht — sonst zeigt die naechste
                # Ansicht Minuten spaeter ein Standbild, bevor das erste frische Bild da ist.
                self._kanaele.pop(camera_id, None)
                aufgabe = self._lokale_laeufe.pop(camera_id, None)
        if aufgabe is not None:
            aufgabe.cancel()
        return anzahl

    def betrachter(self, camera_id: str) -> int:
        kanal = self._kanaele.get(camera_id)
        return len(kanal.abonnenten) if kanal is not None else 0

    async def abonnieren_mit_lokalem_lauf(
        self, camera_id: str, starten: Callable[[], Coroutine[Any, Any, None]]
    ) -> tuple[int, asyncio.Queue[bytes]]:
        """Wie `abonnieren`, startet zusaetzlich `starten()` als Hintergrundlauf, falls
        fuer diese Kamera noch keiner laeuft (Kamera am Hub, WP-261).

        **Nur einer je Kamera.** Zwei gleichzeitige Betrachter derselben Hub-Kamera
        sollen nicht zwei Aufnahmeschleifen anstossen — ein V4L2-Treiber erlaubt ohnehin
        meist nur einen Zugriff gleichzeitig (`drivers/camera_v4l2.py`).
        """
        abonnenten_id, warteschlange = await self.abonnieren(camera_id)
        async with self._sperre:
            bestehend = self._lokale_laeufe.get(camera_id)
            if bestehend is None or bestehend.done():
                self._lokale_laeufe[camera_id] = asyncio.create_task(starten())
        return abonnenten_id, warteschlange
