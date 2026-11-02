"""Treiber-Registry (Spec §9, §60).

Treiber werden **nicht** im Kern aufgezählt. Sie melden sich an:

* mitgelieferte Treiber über das Paket `drivers/` (Attribut `PLUGIN`)
* fremde Treiber über den Entry-Point `motherplant.drivers`

Der Mechanismus dahinter steht seit WP-033a in `core/plugins.py` und ist für alle
Plugin-Arten derselbe (§60). Hier bleibt, was **diese** Art ausmacht: der Vertrag
(`DeviceDriver`), das Manifest und die Fabrik, die einen Treiber mit den Abhängigkeiten
des Hubs baut.

Ein fehlerhaftes Plugin darf den Hub nicht mitnehmen — Importfehler werden gemeldet und
übersprungen, damit ein defekter Community-Treiber nicht den Grow stoppt.

**Ein Modul in `drivers/` ohne `PLUGIN` ist hier ein Fehler.** Anders als im
Kamera-Register: dort liegen dieselben Module und melden nur nichts an. Der Unterschied ist
ein Parameter des Kerns und keine Ausnahme — er ist der Grund, warum ein wirklich defekter
Treiber auffällt.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from core.clock import Clock
from core.plugins import LoadError, PluginRegistry
from devices.driver import DeviceDriver

ENTRY_POINT_GROUP = "motherplant.drivers"
BUILTIN_PACKAGE = "drivers"

DriverFactory = Callable[..., DeviceDriver]

__all__ = [
    "BUILTIN_PACKAGE",
    "ENTRY_POINT_GROUP",
    "DriverFactory",
    "DriverPlugin",
    "DriverRegistry",
    "LoadError",
]


@dataclass(frozen=True, slots=True)
class DriverPlugin:
    """Anmeldung eines Treibers.

    Ein Treibermodul stellt eine Instanz davon unter dem Namen `PLUGIN` bereit.
    """

    driver_type: str
    factory: DriverFactory
    version: str = "0.1.0"
    description: str = ""
    config_schema: dict[str, Any] = field(default_factory=dict)
    """Beschreibung der erwarteten `driver_config` — die Oberfläche baut daraus das
    Formular, statt Felder fest zu verdrahten."""

    @property
    def key(self) -> str:
        """Kennung für den Plugin-Kern (`core.plugins.Plugin`).

        Eigenschaft statt Umbenennung von `driver_type`: der Name steht in jedem Treiber,
        auch in fremden, und eine Umbenennung wäre eine Änderung an allen für nichts.
        """
        return self.driver_type


class DriverRegistry(PluginRegistry[DriverPlugin]):
    """Verzeichnis der verfügbaren Gerätetreiber."""

    def __init__(self) -> None:
        super().__init__(
            kind="Gerätetreiber",
            plugin_type=DriverPlugin,
            attribute="PLUGIN",
            entry_point_group=ENTRY_POINT_GROUP,
            # Siehe Modulkopf: ein Modul in `drivers/` ohne `PLUGIN` ist mit hoher
            # Wahrscheinlichkeit kaputt und wird gemeldet.
            missing_attribute_is_error=True,
        )

    def create(
        self,
        driver_type: str,
        device_id: str,
        config: dict[str, Any],
        clock: Clock,
        **extra: object,
    ) -> DeviceDriver:
        """Erzeugt einen Treiber für ein Gerät."""
        plugin = self.require(driver_type)
        return plugin.factory(device_id=device_id, config=config, clock=clock, **extra)
