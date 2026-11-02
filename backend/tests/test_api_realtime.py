"""WebSocket für Echtzeitdaten (Spec §44).

Die Entscheidung, die hier geprüft wird, steht in ADR-0007: über den Socket gehen
**Benachrichtigungen, kein Zustand**. Die Tests halten das fest — eine spätere Session,
die versucht, den Dashboard-Zustand durch den Socket zu schicken, fällt hier auf.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from alerts.events import AlertRaised, AlertResolved
from api.main import create_app
from api.v1.realtime import (
    QUEUE_LIMIT,
    TRANSLATIONS,
    Subscriber,
    translate,
    unknown_fields,
)
from automation.events import ActionExecuted
from core.config import Settings
from core.events import Event, EventBus
from devices.events import DeviceStateChanged
from sensors.events import MeasurementsIngested

NOW = datetime(2026, 8, 1, 12, 0, tzinfo=UTC)


# ── Übersetzung ───────────────────────────────────────────────────────────────


def test_an_action_becomes_a_notification() -> None:
    message = translate(
        ActionExecuted(
            occurred_at=NOW,
            grow_id="grow-1",
            device_id="exhaust-main",
            outcome="clamped",
            actor="automation",
            requested=100.0,
            applied=85.0,
            audit_id="audit-1",
        )
    )
    assert message is not None
    assert message["type"] == "action"
    assert message["device_id"] == "exhaust-main"
    assert message["outcome"] == "clamped"
    assert message["applied"] == 85.0


def test_a_notification_carries_no_state() -> None:
    """ADR-0007: der Zustand kommt über REST.

    Konkret darf keine Nachricht Messwerte, Kennzahlen oder Zielabweichungen tragen —
    sonst gibt es zwei Wege, dieselbe Ansicht zu bauen, und der zweite veraltet still.
    """
    forbidden = {"readings", "metrics", "targets", "climate_stability", "dashboard"}
    events: list[Event] = [
        MeasurementsIngested(occurred_at=NOW, grow_id="grow-1", payload={"count": 3}),
        DeviceStateChanged(occurred_at=NOW, grow_id="grow-1", device_id="exhaust-main"),
        ActionExecuted(
            occurred_at=NOW,
            grow_id="grow-1",
            device_id="exhaust-main",
            outcome="applied",
            actor="automation",
            requested=70.0,
        ),
        AlertRaised(
            occurred_at=NOW, grow_id="grow-1", alert_id="a", code="temp_high", severity="critical"
        ),
    ]
    for event in events:
        message = translate(event)
        assert message is not None, f"{event.name} muss übersetzt werden"
        assert not (forbidden & set(message)), f"{event.name} trägt Zustand"


def test_an_unknown_event_is_not_forwarded() -> None:
    """Sonst stünde die interne Struktur des Busses im öffentlichen Protokoll und
    liesse sich nicht mehr ändern."""

    class Internes(Event):
        pass

    assert translate(Internes(occurred_at=NOW)) is None


def test_every_translation_has_a_distinct_kind() -> None:
    """Zwei Events unter demselben Nachrichtentyp wären für den Client nicht
    unterscheidbar."""
    kinds = [kind for _, kind, _ in TRANSLATIONS]
    assert len(kinds) == len(set(kinds))


def test_a_resolved_alert_is_its_own_kind() -> None:
    """Eine Oberfläche reagiert darauf anders: ein ausgelöster Alert will
    Aufmerksamkeit, ein aufgelöster will verschwinden."""
    raised = translate(
        AlertRaised(occurred_at=NOW, alert_id="a", code="temp_high", severity="critical")
    )
    resolved = translate(AlertResolved(occurred_at=NOW, alert_id="a", code="temp_high"))
    assert raised is not None and resolved is not None
    assert raised["type"] != resolved["type"]


# ── Filter je Grow ────────────────────────────────────────────────────────────


def test_a_subscriber_with_a_grow_sees_only_that_grow() -> None:
    subscriber = Subscriber("grow-1")
    assert subscriber.wants({"grow_id": "grow-1"})
    assert not subscriber.wants({"grow_id": "grow-2"})


def test_events_without_a_grow_reach_everyone() -> None:
    """Ein ausgefallener Node betrifft jeden — er hängt an keinem Grow."""
    assert Subscriber("grow-1").wants({"grow_id": None})


def test_a_subscriber_without_a_grow_sees_everything() -> None:
    assert Subscriber(None).wants({"grow_id": "grow-2"})


# ── Überlauf ──────────────────────────────────────────────────────────────────


def test_a_slow_client_does_not_block_the_bus() -> None:
    """Der Bus treibt die Regelung. Ein Client, der nicht liest, darf sie nicht
    anhalten — die ältesten Nachrichten fallen weg."""
    subscriber = Subscriber(None)
    for index in range(QUEUE_LIMIT + 50):
        subscriber.offer({"type": "action", "n": index})

    assert subscriber.queue.qsize() == QUEUE_LIMIT
    assert subscriber.dropped == 50
    # Die **neuesten** sind da: bei einem Überlauf ist der aktuelle Zustand
    # interessanter als der von vor fünf Minuten.
    first = subscriber.queue.get_nowait()
    assert first["n"] == 50


# ── Der Endpunkt ──────────────────────────────────────────────────────────────


@pytest.fixture
def socket_app(settings: Settings) -> FastAPI:
    """Eine App für den WebSocket.

    Eigene Fixture statt `app`, weil `TestClient` den Lifespan selbst fährt und
    `app.state.context` erst danach steht — der Socket braucht den Kontext.
    """
    return create_app(settings)


def test_the_socket_greets_and_names_its_message_kinds(socket_app: FastAPI) -> None:
    """Der Client muss wissen, was kommen kann, ohne die Quellen zu lesen."""
    with TestClient(socket_app) as client, client.websocket_connect("/api/v1/ws") as socket:
        hello = socket.receive_json()
        assert hello["type"] == "hello"
        assert set(hello["kinds"]) == {kind for _, kind, _ in TRANSLATIONS}
        assert "ADR-0007" in hello["note"], "der Hinweis auf die Entscheidung gehört dazu"


def test_an_event_arrives_at_the_socket(socket_app: FastAPI) -> None:
    events: EventBus = socket_app.state.context.events
    with TestClient(socket_app) as client, client.websocket_connect("/api/v1/ws") as socket:
        socket.receive_json()  # hello

        asyncio.run(
            events.publish(
                ActionExecuted(
                    occurred_at=NOW,
                    grow_id="grow-1",
                    device_id="exhaust-main",
                    outcome="applied",
                    actor="user",
                    requested=70.0,
                    applied=70.0,
                )
            )
        )
        message = socket.receive_json()
        assert message["type"] == "action"
        assert message["device_id"] == "exhaust-main"


def test_a_filtered_socket_does_not_get_other_grows(socket_app: FastAPI) -> None:
    events: EventBus = socket_app.state.context.events
    with (
        TestClient(socket_app) as client,
        client.websocket_connect("/api/v1/ws?grow_id=grow-1") as socket,
    ):
        socket.receive_json()  # hello

        asyncio.run(
            events.publish(
                ActionExecuted(
                    occurred_at=NOW,
                    grow_id="grow-2",
                    device_id="fremd",
                    outcome="applied",
                    actor="user",
                    requested=1.0,
                )
            )
        )
        asyncio.run(
            events.publish(
                ActionExecuted(
                    occurred_at=NOW,
                    grow_id="grow-1",
                    device_id="eigen",
                    outcome="applied",
                    actor="user",
                    requested=1.0,
                )
            )
        )
        message = socket.receive_json()
        assert message["device_id"] == "eigen", "das fremde Ereignis hätte nie kommen dürfen"


def test_closing_removes_the_subscriber(socket_app: FastAPI) -> None:
    """Ein Abonnent, der beim Schliessen bleibt, ist ein Speicherleck — und es fällt
    erst nach Tagen auf."""
    events: EventBus = socket_app.state.context.events
    before = len(events._wildcard)  # noqa: SLF001 — genau das ist hier zu prüfen

    with TestClient(socket_app) as client, client.websocket_connect("/api/v1/ws") as socket:
        socket.receive_json()
        assert len(events._wildcard) == before + 1  # noqa: SLF001

    assert len(events._wildcard) == before  # noqa: SLF001


def test_every_translated_field_exists_on_its_event() -> None:
    """Ein Tippfehler im Feldnamen ergäbe **still** eine leere Nachricht.

    Genau das ist beim Bauen passiert: `count` statt `accepted`, und die
    Benachrichtigung kam ohne Inhalt an. Der Fehler war nur zu sehen, weil ich am
    laufenden Stack zugeschaut habe — kein Test hätte ihn gefunden, denn eine leere
    Nachricht ist syntaktisch in Ordnung.
    """
    assert unknown_fields() == []


def test_a_measurement_notification_carries_its_counts() -> None:
    """Gegenprobe mit Werten: eine Nachricht, die nur `type` und `at` enthält, ist
    keine Benachrichtigung."""
    message = translate(MeasurementsIngested(occurred_at=NOW, accepted=3, rejected=1, flagged=0))
    assert message is not None
    assert message["accepted"] == 3
    assert message["rejected"] == 1
