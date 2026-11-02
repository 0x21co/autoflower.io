"""Event-Bus."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import ClassVar

from core.events import Event, EventBus


@dataclass(frozen=True, kw_only=True)
class Measured(Event):
    name: ClassVar[str] = "measured"
    value: float = 0.0


@dataclass(frozen=True, kw_only=True)
class Other(Event):
    name: ClassVar[str] = "other"


def _event(value: float = 1.0) -> Measured:
    return Measured(occurred_at=datetime(2026, 1, 1, tzinfo=UTC), value=value)


async def test_subscriber_receives_matching_event() -> None:
    bus = EventBus()
    seen: list[float] = []
    bus.subscribe(Measured, lambda e: seen.append(e.value))

    await bus.publish(_event(25.4))
    assert seen == [25.4]


async def test_subscriber_does_not_receive_other_types() -> None:
    bus = EventBus()
    seen: list[Event] = []
    bus.subscribe(Measured, seen.append)

    await bus.publish(Other(occurred_at=datetime(2026, 1, 1, tzinfo=UTC)))
    assert seen == []


async def test_wildcard_receives_everything() -> None:
    """Das Audit Log hängt hieran (Spec §56) — es darf kein Event verpassen."""
    bus = EventBus()
    seen: list[Event] = []
    bus.subscribe_all(seen.append)

    await bus.publish(_event())
    await bus.publish(Other(occurred_at=datetime(2026, 1, 1, tzinfo=UTC)))
    assert len(seen) == 2


async def test_async_handlers_are_awaited() -> None:
    bus = EventBus()
    seen: list[float] = []

    async def handler(event: Measured) -> None:
        seen.append(event.value)

    bus.subscribe(Measured, handler)
    await bus.publish(_event(7.0))
    assert seen == [7.0]


async def test_failing_handler_does_not_stop_the_others() -> None:
    """Ein defekter Abonnent darf den Bus nicht töten."""
    bus = EventBus()
    seen: list[str] = []

    def broken(_: Measured) -> None:
        raise RuntimeError("kaputt")

    bus.subscribe(Measured, broken)
    bus.subscribe(Measured, lambda _: seen.append("ok"))

    await bus.publish(_event())  # wirft nicht
    assert seen == ["ok"]


async def test_unsubscribe() -> None:
    bus = EventBus()
    seen: list[Event] = []
    unsubscribe = bus.subscribe(Measured, seen.append)

    unsubscribe()
    await bus.publish(_event())
    assert seen == []
    assert bus.subscriber_count() == 0


async def test_unsubscribe_is_idempotent() -> None:
    bus = EventBus()
    unsubscribe = bus.subscribe(Measured, lambda _: None)
    unsubscribe()
    unsubscribe()  # wirft nicht


async def test_publish_without_subscribers_is_a_noop() -> None:
    await EventBus().publish(_event())
