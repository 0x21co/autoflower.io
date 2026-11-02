"""Treiber-Abstraktion und Capability-Modell (Spec §8, §9, ADR-0003)."""

from __future__ import annotations

from typing import Any

import pytest

from core.clock import FrozenClock
from core.errors import DeviceUnavailableError
from devices.driver import BaseDriver, DeviceDriver
from devices.schemas import (
    ControlMode,
    DeviceCapabilities,
    DeviceHealth,
    DeviceState,
    HealthStatus,
)
from drivers.simulation import SimulationDriver


def _driver(clock: FrozenClock, **config: Any) -> SimulationDriver:
    return SimulationDriver(device_id="exhaust-main", config=config, clock=clock)


# ── DeviceState ─────────────────────────────────────────────────────────────────


def test_off_with_output_is_rejected() -> None:
    """Ausgeschaltet und trotzdem 60 % Ausgang ist kein sinnvoller Zustand."""
    with pytest.raises(ValueError, match="output"):
        DeviceState(power=False, output=60.0)


def test_output_beyond_percent_is_rejected() -> None:
    with pytest.raises(ValueError, match="less than or equal to 100"):
        DeviceState(power=True, output=140.0)


def test_with_output_switches_implicitly() -> None:
    state = DeviceState(power=False, output=0.0)
    assert state.with_output(45.0).power is True
    assert state.with_output(0.0).power is False


def test_with_output_clamps_to_percent() -> None:
    state = DeviceState(power=True, output=50.0)
    assert state.with_output(180.0).output == 100.0
    assert state.with_output(-10.0).output == 0.0


def test_is_on_needs_both_power_and_output() -> None:
    assert DeviceState(power=True, output=1.0).is_on is True
    assert DeviceState(power=True, output=0.0).is_on is False
    assert DeviceState(power=False, output=0.0).is_on is False


def test_state_is_immutable() -> None:
    state = DeviceState(power=True, output=50.0)
    with pytest.raises(ValueError, match="frozen|Instance is frozen"):
        state.output = 60.0  # type: ignore[misc]


# ── DeviceCapabilities ──────────────────────────────────────────────────────────


def test_capabilities_clamp_to_technical_limits() -> None:
    """Ein Lüfter, der unter 20 % nicht anläuft, darf nicht auf 5 % gestellt werden."""
    capabilities = DeviceCapabilities(
        dimming=True,
        min_output=20.0,
        max_output=75.0,
        control_modes=(ControlMode.ON_OFF, ControlMode.PERCENT),
    )
    assert capabilities.clamp(5.0) == 20.0
    assert capabilities.clamp(99.0) == 75.0
    assert capabilities.clamp(50.0) == 50.0


def test_inverted_limits_are_rejected() -> None:
    with pytest.raises(ValueError, match="min_output"):
        DeviceCapabilities(min_output=80.0, max_output=20.0)


def test_dimming_without_a_matching_control_mode_is_rejected() -> None:
    """Ein Treiber, der hier zu viel verspricht, bricht die Regelung."""
    with pytest.raises(ValueError, match="dimming"):
        DeviceCapabilities(dimming=True, control_modes=(ControlMode.ON_OFF,))


def test_supports_checks_the_control_mode() -> None:
    capabilities = DeviceCapabilities(
        dimming=True, control_modes=(ControlMode.ON_OFF, ControlMode.PERCENT)
    )
    assert capabilities.supports(ControlMode.PERCENT) is True
    assert capabilities.supports(ControlMode.ANALOG_0_10V) is False


# ── DeviceHealth ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("status", "usable"),
    [
        (HealthStatus.OK, True),
        (HealthStatus.DEGRADED, True),
        (HealthStatus.UNREACHABLE, False),
        (HealthStatus.FAILED, False),
    ],
)
def test_only_reachable_devices_are_usable(status: HealthStatus, usable: bool) -> None:
    """Ein langsamer Lüfter ist besser als kein Lüfter — ein toter nicht (Spec §36)."""
    assert DeviceHealth(status=status).is_usable is usable


# ── Protokoll ───────────────────────────────────────────────────────────────────


def test_simulation_driver_satisfies_the_protocol(clock: FrozenClock) -> None:
    assert isinstance(_driver(clock), DeviceDriver)


def test_base_driver_requires_the_essentials() -> None:
    """Eine unvollständige Ableitung darf nicht instanziierbar sein."""

    class Incomplete(BaseDriver):
        pass

    with pytest.raises(TypeError):
        Incomplete(device_id="x", config={}, clock=FrozenClock())  # type: ignore[abstract]


# ── Verbindungsverwaltung ───────────────────────────────────────────────────────


async def test_connect_is_idempotent(clock: FrozenClock) -> None:
    driver = _driver(clock)
    await driver.connect()
    await driver.connect()
    assert driver.connected is True


async def test_disconnect_is_idempotent_and_silent(clock: FrozenClock) -> None:
    driver = _driver(clock)
    await driver.disconnect()
    await driver.connect()
    await driver.disconnect()
    await driver.disconnect()
    assert driver.connected is False


async def test_set_state_connects_on_demand(clock: FrozenClock) -> None:
    driver = _driver(clock)
    assert driver.connected is False
    await driver.set_state(DeviceState(power=True, output=40.0))
    assert driver.connected is True


# ── Zustand setzen ──────────────────────────────────────────────────────────────


async def test_set_state_returns_what_was_actually_reached(clock: FrozenClock) -> None:
    """Der Aufrufer muss den Rückgabewert verwenden, nicht seine Anforderung."""
    driver = _driver(clock, min_output=20.0)
    reached = await driver.set_state(DeviceState(power=True, output=5.0))
    assert reached.output == 20.0


async def test_output_above_the_technical_maximum_is_clamped(clock: FrozenClock) -> None:
    driver = _driver(clock, max_output=75.0)
    reached = await driver.set_state(DeviceState(power=True, output=100.0))
    assert reached.output == 75.0


async def test_non_dimmable_device_snaps_to_on_or_off(clock: FrozenClock) -> None:
    """Ein Relais kennt kein "halb"."""
    driver = _driver(clock, dimming=False)
    assert (await driver.set_state(DeviceState(power=True, output=70.0))).output == 100.0
    assert (await driver.set_state(DeviceState(power=True, output=30.0))).output == 0.0


async def test_switching_off_ignores_the_minimum(clock: FrozenClock) -> None:
    """`min_output` gilt für den Betrieb, nicht für das Ausschalten."""
    driver = _driver(clock, min_output=20.0)
    reached = await driver.set_state(DeviceState(power=False, output=0.0))
    assert reached.power is False
    assert reached.output == 0.0


async def test_state_is_read_back(clock: FrozenClock) -> None:
    driver = _driver(clock)
    await driver.set_state(DeviceState(power=True, output=47.0))
    assert (await driver.get_state()).output == 47.0


async def test_power_is_estimated_from_the_rated_value(clock: FrozenClock) -> None:
    driver = _driver(clock, rated_power_w=200.0)
    reached = await driver.set_state(DeviceState(power=True, output=50.0))
    assert reached.power_w == pytest.approx(100.0)


async def test_no_power_reading_without_a_rated_value(clock: FrozenClock) -> None:
    driver = _driver(clock)
    assert driver.capabilities().power_measurement is False
    assert (await driver.set_state(DeviceState(power=True, output=50.0))).power_w is None


async def test_switched_off_device_draws_nothing(clock: FrozenClock) -> None:
    driver = _driver(clock, rated_power_w=200.0)
    reached = await driver.set_state(DeviceState(power=False, output=0.0))
    assert reached.power_w == 0.0


async def test_change_count_only_counts_real_changes(clock: FrozenClock) -> None:
    """Grundlage für Tests von Hysterese (§19) und Schaltintervallen (§35)."""
    driver = _driver(clock)
    await driver.set_state(DeviceState(power=True, output=50.0))
    await driver.set_state(DeviceState(power=True, output=50.0))
    await driver.set_state(DeviceState(power=True, output=60.0))
    assert driver.change_count == 2


# ── Health und Ausfall ──────────────────────────────────────────────────────────


async def test_healthy_driver_reports_ok(clock: FrozenClock) -> None:
    health = await _driver(clock).health_check()
    assert health.status is HealthStatus.OK
    assert health.is_usable is True


async def test_slow_driver_reports_degraded(clock: FrozenClock) -> None:
    health = await _driver(clock, latency_ms=900).health_check()
    assert health.status is HealthStatus.DEGRADED
    assert health.is_usable is True


async def test_failing_driver_reports_unreachable(clock: FrozenClock) -> None:
    """Simulierter Ausfall für Fail-Safe-Tests (Spec §36)."""
    health = await _driver(clock, fail=True).health_check()
    assert health.status is HealthStatus.UNREACHABLE
    assert health.is_usable is False


async def test_failing_driver_raises_on_access(clock: FrozenClock) -> None:
    with pytest.raises(DeviceUnavailableError):
        await _driver(clock, fail=True).get_state()


async def test_health_check_never_raises(clock: FrozenClock) -> None:
    """Eine Prüfung, die wirft, kann kein Fail-Safe auslösen."""

    class Broken(BaseDriver):
        driver_type = "broken"

        def capabilities(self) -> DeviceCapabilities:
            return DeviceCapabilities()

        async def get_state(self) -> DeviceState:
            raise RuntimeError("Bus tot")

        async def _apply(self, state: DeviceState) -> DeviceState:
            return state

    health = await Broken(device_id="x", config={}, clock=clock).health_check()
    assert health.status is HealthStatus.FAILED
    assert health.detail is not None
    assert "Bus tot" in health.detail


async def test_health_check_measures_latency(clock: FrozenClock) -> None:
    driver = _driver(clock)
    health = await BaseDriver.health_check(driver)
    assert health.latency_ms is not None
    assert health.latency_ms >= 0
