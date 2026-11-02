"""Prozessinterner Event-Bus.

Module sprechen sich über Events ab, nicht über Direktimporte
(docs/ARCHITECTURE.md: "Querverbindungen laufen über den internen Event-Bus").
Beispiel: der Telemetrie-Ingest veröffentlicht `MeasurementRecorded`; Rule Engine,
WebSocket-Layer und Alerting hören mit, ohne sich zu kennen.

Ein fehlerhafter Abonnent darf den Bus nie stoppen: Ausnahmen werden geloggt und
verworfen, die Zustellung an die übrigen Abonnenten läuft weiter.
"""

from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar, TypeVar

from core.logging import get_logger

log = get_logger(__name__)


@dataclass(frozen=True, kw_only=True)
class Event:
    """Basisklasse aller Events.

    `name` ist der stabile Bezeichner für Persistenz und MQTT-Weiterleitung —
    er darf sich nicht mit dem Klassennamen ändern.
    """

    name: ClassVar[str] = "event"

    occurred_at: datetime
    grow_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


E = TypeVar("E", bound=Event)
Handler = Callable[[Any], Awaitable[None] | None]


class EventBus:
    """Asynchroner Publish/Subscribe-Bus mit Zustellung im laufenden Task."""

    def __init__(self) -> None:
        self._handlers: dict[type[Event], list[Handler]] = defaultdict(list)
        self._wildcard: list[Handler] = []

    def subscribe(self, event_type: type[E], handler: Handler) -> Callable[[], None]:
        """Abonniert einen Event-Typ. Rückgabe: Funktion zum Abmelden."""
        self._handlers[event_type].append(handler)

        def unsubscribe() -> None:
            with contextlib.suppress(ValueError):
                self._handlers[event_type].remove(handler)

        return unsubscribe

    def subscribe_all(self, handler: Handler) -> Callable[[], None]:
        """Abonniert jedes Event — für Audit Log (Spec §56) und WebSocket-Broadcast."""
        self._wildcard.append(handler)

        def unsubscribe() -> None:
            with contextlib.suppress(ValueError):
                self._wildcard.remove(handler)

        return unsubscribe

    async def publish(self, event: Event) -> None:
        """Stellt ein Event allen passenden Abonnenten zu.

        Abonnenten laufen nebenläufig. Ein Fehler in einem Handler wird geloggt und
        beeinflusst die anderen nicht.
        """
        handlers = [*self._wildcard]
        for event_type, registered in self._handlers.items():
            if isinstance(event, event_type):
                handlers.extend(registered)

        if not handlers:
            return

        results = await asyncio.gather(
            *(self._invoke(handler, event) for handler in handlers),
            return_exceptions=True,
        )
        for handler, result in zip(handlers, results, strict=True):
            if isinstance(result, BaseException):
                log.exception(
                    "Event-Handler fehlgeschlagen",
                    extra={
                        "event": type(event).__name__,
                        "handler": getattr(handler, "__qualname__", repr(handler)),
                        "error": str(result),
                    },
                )

    @staticmethod
    async def _invoke(handler: Handler, event: Event) -> None:
        result = handler(event)
        if inspect.isawaitable(result):
            await result

    def subscriber_count(self) -> int:
        return len(self._wildcard) + sum(len(v) for v in self._handlers.values())
