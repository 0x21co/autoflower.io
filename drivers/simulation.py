"""Simulationstreiber.

Nimmt Schaltbefehle an und meldet sie zurueck, ohne Hardware. Damit laeuft der
komplette Stack ohne ein einziges Geraet (Spec §49) — Voraussetzung dafuer, dass
Regeln, API und Oberflaeche automatisch getestet werden koennen.

Dieser Treiber ist absichtlich **dumm**: er merkt sich nur seinen Zustand. Das
physikalische Modell, in dem Abluft die Luftfeuchtigkeit tatsaechlich senkt, kommt mit
WP-006 (`simulations/`) und benutzt diesen Treiber als Stellglied.
"""

from __future__ import annotations

from typing import Any

from core.clock import Clock
from devices.driver import BaseDriver
from devices.registry import DriverPlugin
from devices.schemas import (
    ControlMode,
    DeviceCapabilities,
    DeviceHealth,
    DeviceState,
    HealthStatus,
)

DRIVER_TYPE = "simulation"


class SimulationDriver(BaseDriver):
    """Treiber ohne Hardware.

    Konfiguration (`driver_config`), alles optional:

    | Feld | Bedeutung |
    |------|-----------|
    | `dimming` | ob das Geraet stufenlos regelbar ist (Default: ja) |
    | `min_output` / `max_output` | technische Grenzen in Prozent |
    | `rated_power_w` | Nennleistung; daraus wird `power_w` linear geschaetzt |
    | `power_measurement` | ob `power_w` gemeldet wird (Default: ja bei Nennleistung) |
    | `initial_output` | Ausgang beim Start in Prozent (Default 0) |
    | `fail` | `true` laesst jeden Zugriff scheitern — fuer Fail-Safe-Tests (§36) |
    | `latency_ms` | vorgetaeuschte Antwortzeit, fuer Health-Tests |

    Zu `initial_output`: ein echtes Geraet kennt seinen Zustand nach einem Neustart des
    Hubs — ein MQTT-Node liefert ihn aus dem Retained-Topic. Ein simuliertes Geraet hat
    kein Gedaechtnis, also muss der Startzustand aus der Konfiguration kommen. Ohne das
    stuende ein Grow nach jedem Neustart auf 0 %, obwohl die Abluft vorher lief.
    """

    driver_type = DRIVER_TYPE

    def __init__(
        self, device_id: str, config: dict[str, Any], clock: Clock, **extra: object
    ) -> None:
        super().__init__(device_id, config, clock, **extra)
        initial = float(config.get("initial_output", 0.0))
        self._state = DeviceState(power=initial > 0.0, output=max(0.0, min(100.0, initial)))
        self._changes = 0

    # ── Faehigkeiten ───────────────────────────────────────────────────────────

    def capabilities(self) -> DeviceCapabilities:
        dimming = bool(self._config.get("dimming", True))
        rated = self._config.get("rated_power_w")
        modes: tuple[ControlMode, ...] = (
            (ControlMode.ON_OFF, ControlMode.PERCENT) if dimming else (ControlMode.ON_OFF,)
        )
        return DeviceCapabilities(
            power=True,
            dimming=dimming,
            min_output=float(self._config.get("min_output", 0.0)),
            max_output=float(self._config.get("max_output", 100.0)),
            telemetry=True,
            power_measurement=bool(self._config.get("power_measurement", rated is not None)),
            control_modes=modes,
        )

    # ── Zustand ────────────────────────────────────────────────────────────────

    async def get_state(self) -> DeviceState:
        self._fail_if_configured()
        return self._state

    async def _apply(self, state: DeviceState) -> DeviceState:
        self._fail_if_configured()
        if state.output != self._state.output or state.power != self._state.power:
            self._changes += 1
        self._state = state.model_copy(update={"power_w": self._estimate_power(state)})
        return self._state

    def _estimate_power(self, state: DeviceState) -> float | None:
        """Schaetzt die Leistungsaufnahme linear aus dem Ausgang.

        Linear ist physikalisch falsch — ein Luefter zieht bei halber Drehzahl
        deutlich weniger als die Haelfte. Fuer den Simulationsmodus reicht es; sobald
        echte Geraete messen, kommt der Wert von dort.
        """
        if not self.capabilities().power_measurement:
            return None
        rated = self._config.get("rated_power_w")
        if rated is None:
            return None
        return round(float(rated) * state.output / 100.0, 2) if state.power else 0.0

    async def health_check(self) -> DeviceHealth:
        if self._config.get("fail"):
            return DeviceHealth(
                status=HealthStatus.UNREACHABLE,
                detail="Simulierter Ausfall (driver_config.fail)",
                checked_at=self._clock.now(),
            )
        latency = float(self._config.get("latency_ms", 0.0))
        return DeviceHealth(
            status=HealthStatus.DEGRADED if latency > 500 else HealthStatus.OK,
            detail=f"Simulation, {self._changes} Änderungen",
            latency_ms=latency,
            checked_at=self._clock.now(),
            last_seen_at=self._clock.now(),
        )

    def _fail_if_configured(self) -> None:
        if self._config.get("fail"):
            from core.errors import DeviceUnavailableError

            raise DeviceUnavailableError("Simulierter Geräteausfall", device_id=self._device_id)

    @property
    def change_count(self) -> int:
        """Wie oft der Zustand tatsaechlich gewechselt hat.

        Nuetzlich fuer Tests von Hysterese (§19) und Schaltintervallen (§35): flattert
        eine Regel, steigt diese Zahl.
        """
        return self._changes


PLUGIN = DriverPlugin(
    driver_type=DRIVER_TYPE,
    factory=SimulationDriver,
    version="0.1.0",
    description="Geraet ohne Hardware, fuer Simulationsmodus und Tests",
    config_schema={
        "dimming": {"type": "boolean", "default": True},
        "min_output": {"type": "number", "default": 0, "unit": "percent"},
        "max_output": {"type": "number", "default": 100, "unit": "percent"},
        "initial_output": {"type": "number", "default": 0, "unit": "percent"},
        "rated_power_w": {"type": "number", "required": False, "unit": "watt"},
        "power_measurement": {"type": "boolean", "required": False},
        "fail": {"type": "boolean", "default": False},
        "latency_ms": {"type": "number", "default": 0},
    },
)
