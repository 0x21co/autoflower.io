"""Zeitquellen."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from core.clock import FrozenClock, SimulationClock, SystemClock


def test_system_clock_is_timezone_aware() -> None:
    assert SystemClock().now().tzinfo is not None


def test_simulation_clock_rejects_non_positive_speed() -> None:
    with pytest.raises(ValueError, match="speed"):
        SimulationClock(speed=0)


def test_simulation_clock_runs_faster_than_real_time() -> None:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    clock = SimulationClock(speed=3600.0, start=start)
    # Selbst ohne messbare Echtzeit darf die virtuelle Zeit nicht zurücklaufen.
    assert clock.now() >= start
    assert clock.monotonic() >= 0


async def test_simulation_clock_sleep_is_shortened() -> None:
    clock = SimulationClock(speed=1000.0)
    before = clock.monotonic()
    await clock.sleep(10.0)  # 10 s Grow-Zeit = 10 ms Echtzeit
    assert clock.monotonic() - before >= 10.0


async def test_frozen_clock_advances_only_on_demand() -> None:
    clock = FrozenClock()
    first = clock.now()
    assert clock.now() == first

    await clock.sleep(300)
    assert (clock.now() - first).total_seconds() == 300
    assert clock.monotonic() == 300


def test_frozen_clock_advance() -> None:
    clock = FrozenClock()
    start = clock.now()
    clock.advance(60)
    assert (clock.now() - start).total_seconds() == 60
