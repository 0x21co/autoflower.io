"""Zeit als austauschbare Abhängigkeit.

Kein Modul ruft `datetime.now()` direkt auf. Gründe:

* Der Simulationsmodus läuft im Zeitraffer (Spec §49) — ein Grow-Tag in Sekunden.
* Regeln mit Cooldown (Spec §18) und Hysterese (§19) sind nur testbar, wenn Zeit
  im Test kontrollierbar ist.
"""

from __future__ import annotations

import asyncio
import time
from abc import ABC, abstractmethod
from datetime import UTC, datetime, timedelta


class Clock(ABC):
    """Zeitquelle."""

    @abstractmethod
    def now(self) -> datetime:
        """Aktueller Zeitpunkt, immer zeitzonenbewusst in UTC."""

    @abstractmethod
    def monotonic(self) -> float:
        """Monoton steigende Sekunden. Für Dauern, nie für Zeitstempel."""

    @abstractmethod
    async def sleep(self, seconds: float) -> None:
        """Wartet die angegebene Anzahl Sekunden dieser Zeitquelle."""


class SystemClock(Clock):
    """Echtzeit. Standard für LOCAL und LOCAL_CLOUD."""

    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class SimulationClock(Clock):
    """Beschleunigte Zeit für den Simulationsmodus.

    `speed=60` bedeutet: eine Sekunde Echtzeit entspricht einer Minute Grow-Zeit.
    Schlafen wird entsprechend verkürzt, damit Automationen im Zeitraffer
    tatsächlich durchlaufen.
    """

    def __init__(self, speed: float = 1.0, start: datetime | None = None) -> None:
        if speed <= 0:
            raise ValueError("speed muss größer als 0 sein")
        self._speed = speed
        self._start_virtual = start or datetime.now(UTC)
        self._start_real = time.monotonic()

    @property
    def speed(self) -> float:
        return self._speed

    def now(self) -> datetime:
        elapsed = (time.monotonic() - self._start_real) * self._speed
        return self._start_virtual + timedelta(seconds=elapsed)

    def monotonic(self) -> float:
        return (time.monotonic() - self._start_real) * self._speed

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds / self._speed)


class FrozenClock(Clock):
    """Manuell gesteuerte Zeit. Nur für Tests.

    `sleep()` wartet nicht, sondern schiebt die Uhr weiter — damit laufen Tests von
    Cooldowns und Hysterese ohne echte Wartezeit.
    """

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        self._monotonic = 0.0

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    async def sleep(self, seconds: float) -> None:
        self.advance(seconds)

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)
        self._monotonic += seconds
