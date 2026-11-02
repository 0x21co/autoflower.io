"""Treiber-Registry (Spec §9, §60)."""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from core.clock import FrozenClock
from core.errors import ConfigurationError
from devices.driver import BaseDriver
from devices.registry import DriverPlugin, DriverRegistry
from devices.schemas import DeviceCapabilities, DeviceState
from drivers.simulation import PLUGIN as SIMULATION_PLUGIN
from drivers.simulation import SimulationDriver


class _Dummy(BaseDriver):
    driver_type = "dummy"

    def capabilities(self) -> DeviceCapabilities:
        return DeviceCapabilities()

    async def get_state(self) -> DeviceState:
        return DeviceState()

    async def _apply(self, state: DeviceState) -> DeviceState:
        return state


def _plugin(name: str = "dummy", version: str = "1.0.0") -> DriverPlugin:
    return DriverPlugin(driver_type=name, factory=_Dummy, version=version)


# ── Anmeldung ───────────────────────────────────────────────────────────────────


def test_register_and_look_up() -> None:
    registry = DriverRegistry()
    registry.register(_plugin())
    assert "dummy" in registry
    assert len(registry) == 1
    assert registry.available() == ("dummy",)


def test_duplicate_registration_is_refused() -> None:
    """Zwei Treiber unter demselben Namen würden sich still gegenseitig ersetzen."""
    registry = DriverRegistry()
    registry.register(_plugin())
    with pytest.raises(ConfigurationError, match="bereits angemeldet"):
        registry.register(_plugin())


def test_duplicate_can_be_replaced_deliberately() -> None:
    registry = DriverRegistry()
    registry.register(_plugin(version="1.0.0"))
    registry.register(_plugin(version="2.0.0"), replace=True)
    plugin = registry.get("dummy")
    assert plugin is not None
    assert plugin.version == "2.0.0"


def test_available_is_sorted() -> None:
    registry = DriverRegistry()
    for name in ("zigbee", "mqtt", "shelly"):
        registry.register(_plugin(name))
    assert registry.available() == ("mqtt", "shelly", "zigbee")


# ── Erzeugung ───────────────────────────────────────────────────────────────────


def test_create_builds_a_driver(clock: FrozenClock) -> None:
    registry = DriverRegistry()
    registry.register(SIMULATION_PLUGIN)
    driver = registry.create(
        "simulation", device_id="exhaust-main", config={"min_output": 20}, clock=clock
    )
    assert isinstance(driver, SimulationDriver)
    assert driver.device_id == "exhaust-main"
    assert driver.capabilities().min_output == 20.0


def test_create_with_an_unknown_type_names_the_alternatives(clock: FrozenClock) -> None:
    """Ein Tippfehler in der Gerätekonfiguration soll sofort erklärbar sein."""
    registry = DriverRegistry()
    registry.register(SIMULATION_PLUGIN)
    with pytest.raises(ConfigurationError) as error:
        registry.create("shellyy", device_id="x", config={}, clock=clock)
    # Tupel seit WP-033a: `available()` liefert überall dasselbe, und in JSON ist der
    # Unterschied zu einer Liste keiner.
    assert error.value.details["available"] == ("simulation",)


# ── Discovery ───────────────────────────────────────────────────────────────────


def test_discover_finds_the_bundled_drivers() -> None:
    registry = DriverRegistry()
    registry.discover()
    assert "simulation" in registry
    assert registry.errors() == ()


def test_discovered_plugin_carries_a_config_schema() -> None:
    """Die Oberfläche baut das Formular daraus, statt Felder fest zu verdrahten."""
    registry = DriverRegistry()
    registry.discover()
    plugin = registry.get("simulation")
    assert plugin is not None
    assert "min_output" in plugin.config_schema
    assert plugin.description


def test_a_broken_module_does_not_kill_the_registry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ein defekter Community-Treiber darf den Grow nicht stoppen (Spec §60)."""
    module = types.ModuleType("drivers.kaputt")
    module.__dict__["PLUGIN"] = "kein DriverPlugin"
    monkeypatch.setitem(sys.modules, "drivers.kaputt", module)

    registry = DriverRegistry()
    registry._load_module("drivers.kaputt")  # noqa: SLF001 — Fehlerpfad gezielt prüfen

    assert len(registry) == 0
    assert registry.errors()[0].source == "drivers.kaputt"
    assert "DriverPlugin" in registry.errors()[0].error


def test_a_module_without_a_plugin_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("drivers.leer")
    monkeypatch.setitem(sys.modules, "drivers.leer", module)

    registry = DriverRegistry()
    registry._load_module("drivers.leer")  # noqa: SLF001

    assert registry.errors()[0].error == "kein PLUGIN definiert"


def test_an_import_error_is_reported_not_raised(monkeypatch: pytest.MonkeyPatch) -> None:
    registry = DriverRegistry()
    registry._load_module("drivers.gibt_es_nicht")  # noqa: SLF001
    assert len(registry) == 0
    assert "ModuleNotFoundError" in registry.errors()[0].error


def test_entry_point_drivers_are_loaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fremde Treiber melden sich über `motherplant.drivers` an (Spec §60)."""

    class _EntryPoint:
        name = "fremd"

        @staticmethod
        def load() -> DriverPlugin:
            return _plugin("fremd")

    monkeypatch.setattr("core.plugins.entry_points", lambda group: [_EntryPoint()] if group else [])
    registry = DriverRegistry()
    registry._discover_entry_points()  # noqa: SLF001
    assert "fremd" in registry


def test_entry_point_may_be_a_factory_function(monkeypatch: pytest.MonkeyPatch) -> None:
    class _EntryPoint:
        name = "fabrik"

        @staticmethod
        def load() -> Any:
            return lambda: _plugin("fabrik")

    monkeypatch.setattr("core.plugins.entry_points", lambda group: [_EntryPoint()])
    registry = DriverRegistry()
    registry._discover_entry_points()  # noqa: SLF001
    assert "fabrik" in registry


def test_a_broken_entry_point_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    class _EntryPoint:
        name = "boese"

        @staticmethod
        def load() -> Any:
            raise RuntimeError("Import kaputt")

    monkeypatch.setattr("core.plugins.entry_points", lambda group: [_EntryPoint()])
    registry = DriverRegistry()
    registry._discover_entry_points()  # noqa: SLF001
    assert len(registry) == 0
    assert "Import kaputt" in registry.errors()[0].error


def test_entry_point_returning_something_else_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _EntryPoint:
        name = "falsch"

        @staticmethod
        def load() -> Any:
            return 42

    monkeypatch.setattr("core.plugins.entry_points", lambda group: [_EntryPoint()])
    registry = DriverRegistry()
    registry._discover_entry_points()  # noqa: SLF001
    assert registry.errors()[0].error == "liefert kein DriverPlugin"
