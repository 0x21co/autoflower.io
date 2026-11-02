"""Events der Geräte-Domäne."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from core.events import Event
from devices.schemas import DeviceState, HealthStatus


@dataclass(frozen=True, kw_only=True)
class DeviceStateChanged(Event):
    """Der Zustand eines Geräts hat sich geändert.

    Wird auch veröffentlicht, wenn die Änderung vom Gerät selbst kam (etwa ein
    Handschalter oder ein lokales Fallback-Profil) — der Hub ist nicht die einzige
    Quelle von Zustandsänderungen (Spec §36).
    """

    name: ClassVar[str] = "device.state_changed"

    device_id: str
    before: DeviceState | None = None
    after: DeviceState | None = None
    source: str = "system"


@dataclass(frozen=True, kw_only=True)
class DeviceHealthChanged(Event):
    """Der Gesundheitszustand eines Geräts hat sich geändert (Spec §16, §38)."""

    name: ClassVar[str] = "device.health_changed"

    device_id: str
    status: HealthStatus = HealthStatus.OK
    previous: HealthStatus | None = None
    detail: str | None = None

    @property
    def became_unusable(self) -> bool:
        """Ob das Gerät gerade für die Regelung ausgefallen ist.

        Der Auslöser für Fail-Safe-Verhalten (Spec §36) und für einen Alert (§38).
        """
        return self.status in (HealthStatus.UNREACHABLE, HealthStatus.FAILED)
