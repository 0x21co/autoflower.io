"""Treiber-Abstraktion (Spec §9, ADR-0003).

Ein Treiber ist die einzige Stelle, die weiss, wie ein bestimmtes Gerät technisch
angesprochen wird. Die Automationslogik kennt nur dieses Protokoll und die
Capabilities.

Zwei Regeln, die nicht verhandelbar sind:

* **Kein gerätespezifischer Code außerhalb von `drivers/`.** Wenn die Rule Engine
  wissen muss, ob ein Gerät ein Shelly ist, ist die Abstraktion kaputt.
* **Kein Aufruf von `set_state()` außerhalb des Actuation Gateway** (ADR-0004).
  Das Gateway kommt mit WP-012; bis dahin schaltet nur Testcode.
"""

from __future__ import annotations

import abc
from typing import Any, Protocol, runtime_checkable

from core.clock import Clock
from core.errors import DriverError
from core.logging import get_logger
from devices.schemas import DeviceCapabilities, DeviceHealth, DeviceState, HealthStatus

log = get_logger(__name__)


@runtime_checkable
class DeviceDriver(Protocol):
    """Schnittstelle eines Gerätetreibers.

    Entspricht dem Interface aus Spec §9 in Python-Konvention:
    `getState` -> `get_state`, `healthCheck` -> `health_check`.
    """

    @property
    def device_id(self) -> str:
        """ID des Geräts, das dieser Treiber bedient."""
        ...

    async def connect(self) -> None:
        """Stellt die Verbindung her. Idempotent."""
        ...

    async def disconnect(self) -> None:
        """Gibt Ressourcen frei. Idempotent, wirft nicht."""
        ...

    async def get_state(self) -> DeviceState:
        """Liest den aktuellen Zustand."""
        ...

    async def set_state(self, state: DeviceState) -> DeviceState:
        """Setzt den Zustand und liefert den tatsächlich erreichten zurück.

        Der Rückgabewert ist nicht zwingend der übergebene: ein Gerät mit
        `min_output = 20` bekommt 10 % und meldet 20 % zurück. Der Aufrufer muss den
        Rückgabewert verwenden, nicht seine Anforderung — sonst weicht der
        gespeicherte Zustand von der Realität ab.

        **Nur über das Actuation Gateway aufrufen** (ADR-0004).
        """
        ...

    def capabilities(self) -> DeviceCapabilities:
        """Fähigkeiten des Geräts. Synchron: darf keine Verbindung brauchen."""
        ...

    async def health_check(self) -> DeviceHealth:
        """Prüft Erreichbarkeit und Zustand. Wirft nicht, sondern meldet."""
        ...


class BaseDriver(abc.ABC):
    """Bequeme Grundlage für Treiber.

    Übernimmt das Wiederkehrende: Verbindungsstatus, Begrenzung auf die eigenen
    Capabilities, Zeitmessung für `health_check`. Ein Treiber muss diese Klasse nicht
    benutzen — `DeviceDriver` ist ein Protokoll, keine Basisklasse.
    """

    driver_type = "base"

    def __init__(self, device_id: str, config: dict[str, Any], clock: Clock, **_: object) -> None:
        self._device_id = device_id
        self._config = config
        self._clock = clock
        self._connected = False

    @property
    def device_id(self) -> str:
        return self._device_id

    @property
    def config(self) -> dict[str, Any]:
        return self._config

    @property
    def connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        if self._connected:
            return
        await self._open()
        self._connected = True
        log.debug(
            "Treiber verbunden",
            extra={"device": self._device_id, "driver": self.driver_type},
        )

    async def disconnect(self) -> None:
        if not self._connected:
            return
        try:
            await self._close()
        except Exception as error:  # noqa: BLE001 — Aufräumen darf nie werfen
            log.warning(
                "Fehler beim Trennen",
                extra={"device": self._device_id, "error": str(error)},
            )
        finally:
            self._connected = False

    async def _open(self) -> None:  # noqa: B027 — optionaler Haken, kein Pflichtteil
        """Verbindung aufbauen. Standard: nichts zu tun."""

    async def _close(self) -> None:  # noqa: B027 — optionaler Haken, kein Pflichtteil
        """Verbindung abbauen. Standard: nichts zu tun."""

    @abc.abstractmethod
    def capabilities(self) -> DeviceCapabilities: ...

    @abc.abstractmethod
    async def get_state(self) -> DeviceState: ...

    @abc.abstractmethod
    async def _apply(self, state: DeviceState) -> DeviceState:
        """Setzt den Zustand tatsächlich. Wird von `set_state` aufgerufen."""

    async def set_state(self, state: DeviceState) -> DeviceState:
        """Begrenzt auf die eigenen Capabilities und setzt den Zustand.

        Die Begrenzung passiert hier, damit sie kein Treiber vergessen kann. Sie
        ersetzt **nicht** die Safety Policy Engine (Spec §34) — das sind technische
        Gerätegrenzen, keine Sicherheitsregeln.
        """
        if not self._connected:
            await self.connect()

        capabilities = self.capabilities()
        if not capabilities.dimming and 0.0 < state.output < 100.0:
            # Ein ON/OFF-Gerät kennt kein "halb". Aufrunden wäre gefährlich
            # (Heizung), abrunden verschenkt Wirkung — deshalb die Hälfte als Grenze.
            state = state.with_output(100.0 if state.output >= 50.0 else 0.0)

        if state.power:
            state = state.with_output(capabilities.clamp(state.output))

        return await self._apply(state)

    async def health_check(self) -> DeviceHealth:
        """Standardprüfung: Zustand lesen und die Dauer messen."""
        started = self._clock.monotonic()
        try:
            if not self._connected:
                await self.connect()
            await self.get_state()
        except DriverError as error:
            return DeviceHealth(
                status=HealthStatus.UNREACHABLE,
                detail=str(error),
                checked_at=self._clock.now(),
            )
        except Exception as error:  # noqa: BLE001 — jeder Treiberfehler ist ein Befund
            return DeviceHealth(
                status=HealthStatus.FAILED,
                detail=f"{type(error).__name__}: {error}",
                checked_at=self._clock.now(),
            )
        return DeviceHealth(
            status=HealthStatus.OK,
            latency_ms=(self._clock.monotonic() - started) * 1000,
            checked_at=self._clock.now(),
            last_seen_at=self._clock.now(),
        )
