"""WebSocket für Echtzeitdaten (Spec §44).

**Über den Socket gehen Benachrichtigungen, nicht Zustand** — die Entscheidung und
ihre Begründung stehen in ADR-0007. Kurz: der Zustand kommt weiterhin aus
`GET /grows/{id}/dashboard`, weil ihn zweimal zu bauen bedeutet, dass die zweite Fassung
still veraltet. Der Socket sagt nur, dass es etwas Neues gibt.

Der Endpunkt ist **Abnehmer** des internen Event-Busses (`EventBus.subscribe_all`) und
nie ein zweiter Erzeuger. Wer eine neue Benachrichtigung braucht, veröffentlicht ein
Event auf dem Bus; hier ist dann höchstens die Übersetzungstabelle zu ergänzen.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
from typing import Any

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from alerts.events import AlertRaised, AlertResolved
from api.auth_guard import authenticate
from api.deps import WsContextDep
from auth.service import COOKIE_NAME
from automation.events import ActionExecuted
from core.events import Event
from core.logging import get_logger
from devices.events import DeviceHealthChanged, DeviceStateChanged
from sensors.events import ImplausibleValue, MeasurementsIngested, SensorWentStale

log = get_logger(__name__)

router = APIRouter(tags=["realtime"])

HEARTBEAT_S = 20.0
"""Abstand der `ping`-Nachrichten.

Zwanzig Sekunden, weil verbreitete Reverse Proxies eine untätige Verbindung nach 30
bis 60 Sekunden schliessen. Ohne Heartbeat fällt der Socket in einem
Produktionsaufbau nach einer Minute weg, und im Entwicklungsaufbau merkt es niemand.
"""

QUEUE_LIMIT = 200
"""Wie viele Benachrichtigungen für einen Abnehmer zwischengespeichert werden.

Ein langsamer Client darf den Event-Bus nicht bremsen — der treibt die Regelung. Ist
die Warteschlange voll, werden **die ältesten** verworfen und ein `overflow` gemeldet:
lieber weiss der Client, dass er etwas verpasst hat und lädt alles neu, als dass er
minutenlang alte Meldungen abarbeitet.
"""

TRANSLATIONS: tuple[tuple[type[Event], str, tuple[str, ...]], ...] = (
    # (Event-Typ, Nachrichtentyp, Felder, die mitgehen)
    #
    # Absichtlich wenige Felder: sie dienen der Einordnung („welches Gerät"), nicht dem
    # Aufbau des Zustands. Wer mehr braucht, holt es über REST (ADR-0007).
    (MeasurementsIngested, "measurement", ("accepted", "rejected", "flagged")),
    (ImplausibleValue, "measurement_implausible", ("sensor_id", "sensor_type_id", "value")),
    (SensorWentStale, "sensor_stale", ("sensor_id", "sensor_type_id")),
    (DeviceStateChanged, "device_state", ("device_id", "source")),
    (DeviceHealthChanged, "device_health", ("device_id", "status")),
    (ActionExecuted, "action", ("device_id", "outcome", "actor", "applied")),
    (AlertRaised, "alert", ("alert_id", "code", "severity", "subject_id")),
    (AlertResolved, "alert_resolved", ("alert_id", "code", "subject_id")),
)


def translate(event: Event) -> dict[str, Any] | None:
    """Übersetzt ein Bus-Event in eine Benachrichtigung, oder `None`.

    `None` heisst: dieses Event geht die Oberfläche nichts an. Ein unbekanntes Event
    still durchzulassen wäre schlechter — dann stünde die interne Struktur des Busses
    im öffentlichen Protokoll und liesse sich nicht mehr ändern.
    """
    for event_type, kind, fields in TRANSLATIONS:
        if isinstance(event, event_type):
            message: dict[str, Any] = {
                "type": kind,
                "at": event.occurred_at.isoformat(),
                "grow_id": event.grow_id,
            }
            for field in fields:
                value = getattr(event, field, None)
                if value is None:
                    value = event.payload.get(field)
                if value is not None:
                    message[field] = value
            return message
    return None


def unknown_fields() -> list[tuple[str, str]]:
    """Felder in `TRANSLATIONS`, die es am jeweiligen Event nicht gibt.

    Existiert, weil ein Tippfehler sonst **still** eine leere Nachricht ergibt:
    `getattr(..., None)` und `payload.get(...)` liefern beide `None`, und das Feld
    fällt einfach weg. Genau das ist beim Bauen dieses Moduls passiert — die
    Benachrichtigung kam an und war leer. Der Test dazu steht in
    `tests/test_api_realtime.py`.
    """
    missing: list[tuple[str, str]] = []
    for event_type, _, fields in TRANSLATIONS:
        known = {item.name for item in dataclasses.fields(event_type)}
        missing.extend((event_type.__name__, field) for field in fields if field not in known)
    return missing


class Subscriber:
    """Eine offene Verbindung mit ihrer Warteschlange.

    Eigene Klasse, weil das Verwerfen bei Überlauf sonst im Handler stehen würde —
    und dort würde man es beim Lesen übersehen.
    """

    def __init__(self, grow_id: str | None) -> None:
        self.grow_id = grow_id
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=QUEUE_LIMIT)
        self.dropped = 0

    def wants(self, message: dict[str, Any]) -> bool:
        """Ob diese Verbindung die Nachricht sehen will.

        Ohne `grow_id` beim Verbinden: alles. Mit: nur der eigene Grow und Ereignisse
        ohne Grow-Bezug — ein ausgefallener Node betrifft jeden.
        """
        if self.grow_id is None:
            return True
        target = message.get("grow_id")
        return target is None or target == self.grow_id

    def offer(self, message: dict[str, Any]) -> None:
        """Legt eine Nachricht ab. Blockiert nie — siehe `QUEUE_LIMIT`."""
        while True:
            try:
                self.queue.put_nowait(message)
                return
            except asyncio.QueueFull:
                with contextlib.suppress(asyncio.QueueEmpty):
                    self.queue.get_nowait()
                    self.dropped += 1


@router.websocket("/ws")
async def realtime(
    websocket: WebSocket,
    context: WsContextDep,
    grow_id: str | None = Query(default=None),
) -> None:
    """Benachrichtigungen in Echtzeit (Spec §44).

    Ablauf:

    1. `hello` mit Grow, Serverzeit und der Liste der Nachrichtentypen. Der Client holt
       danach seinen Zustand über REST — das ist die Momentaufnahme, und damit auch
       der „Backfill" nach einem Neuverbinden.
    2. Benachrichtigungen, sobald sie auf dem Bus erscheinen.
    3. `ping` alle `HEARTBEAT_S` Sekunden, damit Reverse Proxies die Verbindung nicht
       schliessen.

    Der Client sendet nichts. Das ist Absicht: alles, was er tun kann, geht über REST,
    und ein Rückkanal wäre eine zweite Schnittstelle mit eigenen Rechten.

    **Die Anmeldepflicht steht hier und nicht in der Middleware** (Review P0-3).
    `BaseHTTPMiddleware` — und damit `AuthGuardMiddleware`, das Zugriffsprotokoll und die
    Korrelations-ID — reicht jeden Scope unverändert weiter, dessen `type` nicht `"http"`
    ist. Ein WebSocket-Handshake ist `type == "websocket"`, lief also an allen dreien
    vorbei, und der Endpunkt prüfte nichts: `accept()` war seine erste Zeile. Wer den Port
    erreichte, bekam ohne Anmeldung jeden Messwert, jeden Alarm und jede Schalthandlung
    samt Audit-ID — und stand in keinem Protokoll (§56).

    Geprüft wird mit `authenticate` aus `api/auth_guard.py`, derselben Funktion, die die
    Middleware benutzt. Abgelehnt wird **vor** `accept()` mit 1008 (policy violation):
    danach angenommen und sofort geschlossen sähe für den Client aus wie ein Netzfehler.
    """
    if context.settings.require_auth:
        token = websocket.cookies.get(COOKIE_NAME)
        user = (
            await authenticate(
                context.database, context.clock, token, context.settings.session_idle
            )
            if token
            else None
        )
        if user is None:
            log.warning("WebSocket abgelehnt: nicht angemeldet")
            await websocket.close(code=1008, reason="Nicht angemeldet.")
            return
        # Lesen darf jeder angemeldete Benutzer — hier fliesst nichts zurück, also gilt
        # dieselbe Schwelle wie für ein GET (`auth_guard._needed_role`).

    await websocket.accept()
    subscriber = Subscriber(grow_id)

    def on_event(event: Event) -> None:
        # Bewusst synchron: der Bus stellt im laufenden Task zu, und hier darf nichts
        # warten. Ein langsamer Client würde sonst die Regelung ausbremsen.
        message = translate(event)
        if message is not None and subscriber.wants(message):
            subscriber.offer(message)

    unsubscribe = context.events.subscribe_all(on_event)
    try:
        await websocket.send_json(
            {
                "type": "hello",
                "at": context.clock.now().isoformat(),
                "grow_id": grow_id,
                "kinds": [kind for _, kind, _ in TRANSLATIONS],
                "note": (
                    "Benachrichtigungen, kein Zustand — den Zustand über REST holen " "(ADR-0007)."
                ),
            }
        )
        while True:
            try:
                message = await asyncio.wait_for(subscriber.queue.get(), timeout=HEARTBEAT_S)
            except TimeoutError:
                await websocket.send_json({"type": "ping", "at": context.clock.now().isoformat()})
                continue

            if subscriber.dropped:
                # Erst melden, dass etwas fehlt, dann die Nachricht: der Client soll
                # alles neu laden und nicht auf einer Lücke weiterrechnen.
                await websocket.send_json(
                    {
                        "type": "overflow",
                        "at": context.clock.now().isoformat(),
                        "dropped": subscriber.dropped,
                    }
                )
                subscriber.dropped = 0
            await websocket.send_json(message)
    except WebSocketDisconnect:
        pass
    except Exception as error:  # noqa: BLE001 — ein Socketfehler darf nichts anderes stoppen
        log.info("WebSocket beendet", extra={"error": str(error)})
    finally:
        # **Immer** abmelden. Ein Abonnent, der beim Schliessen bleibt, ist ein
        # Speicherleck, das erst nach Tagen auffällt — und er hält eine Warteschlange
        # am Leben, die niemand mehr liest.
        unsubscribe()
