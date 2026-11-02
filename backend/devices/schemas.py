"""Zustand, Fähigkeiten und Gesundheit eines Geräts (Spec §8, §9).

Diese Modelle sind die **einzige** Sprache, in der die Automationslogik über Geräte
redet. Sie enthalten nichts Herstellerspezifisches — was ein Shelly anders macht als
ein ESP32 mit PWM, bleibt im Treiber (ADR-0003).
"""

from __future__ import annotations

import enum
from datetime import datetime
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

Percent = Annotated[float, Field(ge=0.0, le=100.0)]


class ControlMode(enum.StrEnum):
    """Steuerungsart (Spec §8). Spiegelt `devices.models.ControlMode`."""

    ON_OFF = "on_off"
    PERCENT = "percent"
    PWM = "pwm"
    ANALOG_0_10V = "analog_0_10v"
    COMMAND = "command"


class DeviceState(BaseModel):
    """Zustand eines Geräts.

    `power` und `output` sind absichtlich beide vorhanden: ein dimmbares Gerät auf
    0 % ist nicht dasselbe wie ein ausgeschaltetes. Manche Lampen brauchen die
    Versorgung, um ihre Firmware zu halten, und manche Lüfter laufen unter 15 %
    überhaupt nicht an.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    power: bool = False
    output: Percent = 0.0
    power_w: float | None = None
    """Momentane Leistungsaufnahme, wenn das Gerät sie messen kann (Spec §39)."""

    command: str | None = None
    """Gerätespezifischer Befehl für `ControlMode.COMMAND`."""

    attributes: dict[str, Any] = Field(default_factory=dict)
    """Weitere vom Treiber gemeldete Werte. Die Automationslogik liest sie nicht —
    sie landen in der Telemetrie und im Audit Log."""

    @model_validator(mode="after")
    def _off_means_zero_output(self) -> Self:
        """Ausgeschaltet und trotzdem 60 % Ausgang ist kein sinnvoller Zustand."""
        if not self.power and self.output != 0.0:
            raise ValueError("output muss 0 sein, wenn power False ist")
        return self

    def with_output(self, output: float) -> DeviceState:
        """Neuer Zustand mit geändertem Ausgang. Schaltet implizit ein bzw. aus."""
        return DeviceState(
            power=output > 0.0,
            output=max(0.0, min(100.0, output)),
            power_w=self.power_w,
            command=self.command,
            attributes=self.attributes,
        )

    @property
    def is_on(self) -> bool:
        return self.power and self.output > 0.0


class DeviceCapabilities(BaseModel):
    """Was ein Gerät kann (Spec §9).

    Die Automationslogik prüft **nie** den Gerätetyp, sondern immer diese Angaben.
    Ein Treiber, der hier zu viel verspricht, bricht die Regelung — deshalb gilt:
    lieber weniger melden als raten.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    power: bool = True
    """Kann ein- und ausgeschaltet werden."""

    dimming: bool = False
    """Kann in seiner gemeldeten Auflösung geregelt werden."""

    output_step: Annotated[float, Field(gt=0.0, le=100.0)] | None = None
    """Diskrete Schrittweite in Prozentpunkten ab 0; None bedeutet stufenlos."""

    min_output: Percent = 0.0
    max_output: Percent = 100.0
    """Technische Grenzen des Geräts. Nicht zu verwechseln mit den konfigurierten
    Grenzen in `Device.min_output`/`max_output` — die Safety Policy nimmt das jeweils
    engere Paar."""

    telemetry: bool = False
    """Meldet seinen Zustand von sich aus."""

    power_measurement: bool = False
    """Kann die Leistungsaufnahme messen (Spec §39)."""

    control_modes: tuple[ControlMode, ...] = (ControlMode.ON_OFF,)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.min_output > self.max_output:
            raise ValueError("min_output darf nicht größer als max_output sein")
        if (
            self.dimming
            and ControlMode.ON_OFF in self.control_modes
            and len(self.control_modes) == 1
        ):
            raise ValueError("dimming gemeldet, aber nur ON/OFF als Steuerungsart")
        return self

    def clamp(self, output: float) -> float:
        """Begrenzt einen Wert auf die technischen Grenzen des Geräts."""
        return min(self.max_output, max(self.min_output, output))

    def supports(self, mode: ControlMode) -> bool:
        return mode in self.control_modes


class HealthStatus(enum.StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    """Erreichbar, aber auffällig — etwa hohe Latenz oder Telemetrie fällt aus."""

    UNREACHABLE = "unreachable"
    FAILED = "failed"
    """Erreichbar, meldet aber einen Defekt."""


class DeviceHealth(BaseModel):
    """Ergebnis einer Geräteprüfung (Spec §9, §36)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    status: HealthStatus = HealthStatus.OK
    detail: str | None = None
    latency_ms: float | None = None
    checked_at: datetime | None = None
    last_seen_at: datetime | None = None

    @property
    def is_usable(self) -> bool:
        """Ob auf diesem Gerät noch geregelt werden darf.

        `DEGRADED` gilt als benutzbar: ein langsamer Lüfter ist besser als kein
        Lüfter. `UNREACHABLE` und `FAILED` nicht — dort greift das Fail-Safe-Verhalten
        (Spec §36).
        """
        return self.status in (HealthStatus.OK, HealthStatus.DEGRADED)
