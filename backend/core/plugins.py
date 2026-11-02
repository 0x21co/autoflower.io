"""Plugin-Kern (Spec §60, WP-033a).

§60 verlangt einen **einheitlichen** Mechanismus für alle Plugin-Typen. Vor diesem Paket
gab es ihn zweimal: `devices/registry.py` für Gerätetreiber und `media/camera.py` für
Kameras, mit demselben Aufbau und demselben Umgang mit Fehlern. Ein dritter und vierter Typ
stehen im Plan (WP-033b, WP-034) — also einmal richtig.

Was jedes Register braucht und hier steht:

* **Fund im mitgelieferten Paket** (`drivers/`) und über **Entry-Points**, damit fremde
  Plugins sich anmelden können, ohne den Kern zu ändern (§60).
* **Fehler melden statt durchwerfen.** Ein defektes Plugin darf den Hub nicht mitnehmen;
  ein Importfehler wird gesammelt und übersprungen. Verschwiegen wird er nicht — `GET
  /plugins` und `GET /health` nennen ihn.
* **Manifest**: Schlüssel, Version, Beschreibung, Konfigurationsschema. Die Oberfläche
  baut daraus ihre Formulare, statt Felder zu verdrahten.

**Was hier absichtlich ein Parameter ist und keine Vereinheitlichung:** ob ein Modul ohne
das erwartete Attribut ein **Fehler** ist. Im Geräte-Register ist es einer — ein Modul in
`drivers/`, das keinen Treiber anmeldet, ist mit hoher Wahrscheinlichkeit kaputt. Im
Kamera-Register ist es keiner, denn dieselben Module liegen dort und melden nur nichts an
(WP-028b). Wer diesen Unterschied wegabstrahiert, verliert die Meldung für einen wirklich
defekten Treiber — genau die, die WP-028b einmal ausgelöst hat.
"""

from __future__ import annotations

import importlib
import pkgutil
from dataclasses import dataclass
from importlib.metadata import entry_points
from typing import Any, Protocol, runtime_checkable

from core.errors import ConfigurationError
from core.logging import get_logger

log = get_logger(__name__)

BUILTIN_PACKAGE = "drivers"
"""Paket mit den mitgelieferten Plugins.

Alle Arten liegen dort zusammen — gerätespezifischer Code steht nur in `drivers/`
(ADR-0003), und das gilt für eine Kamera so wie für ein Relais.
"""

KNOWN_ATTRIBUTES: frozenset[str] = frozenset(
    {"PLUGIN", "CAMERA", "NOTIFIER", "SENSOR_TYPES", "BOARD_ACCESS"}
)
"""Alle Attributnamen, unter denen sich ein Plugin anmelden kann.

**Diese Liste ist der Grund, warum ein Modul einer anderen Art kein Fehler ist.** Im
Geräte-Register ist ein Modul ohne `PLUGIN` ein Fehler — es sei denn, es meldet sich unter
einem anderen bekannten Namen an, dann gehört es einer anderen Art.

Genau das ist beim Umbau auf diesen Kern einmal verlorengegangen: `GET /plugins` meldete
`drivers.camera_simulation` wieder als „kein PLUGIN definiert". Der Test aus WP-028b hat es
gefangen. Eine neue Art trägt ihren Namen hier ein, und `test_plugins.py` prüft, dass
keine fehlt.

**Und einmal wieder, in WP-175.** Die Board-Zugriffe aus WP-166b2
(`drivers/esp32_serial.py`, `drivers/esp32_simulation.py`) hiessen zunächst ebenfalls
`PLUGIN` — das Geräte-Register hielt sie damit für kaputte Gerätetreiber
(„PLUGIN ist kein DriverPlugin"). Derselbe Test hat es wieder gefangen. Sie heissen jetzt
`BOARD_ACCESS`.
"""


@runtime_checkable
class Plugin(Protocol):
    """Was jedes Plugin-Manifest mitbringen muss (Spec §60).

    `key` ist die Kennung, unter der es benutzt wird — `simulation`, `mqtt`, `shelly`.
    Die bestehenden Manifeste nennen ihr Feld `driver_type`; sie liefern `key` als
    Eigenschaft nach, statt umbenannt zu werden. Eine Umbenennung wäre eine Änderung an
    jedem Treiber, auch an fremden, für einen Namen.
    """

    @property
    def key(self) -> str: ...

    @property
    def version(self) -> str: ...

    @property
    def description(self) -> str: ...

    @property
    def config_schema(self) -> dict[str, Any]: ...


@dataclass(frozen=True, slots=True)
class LoadError:
    """Ein Plugin liess sich nicht laden. Wird gemeldet, nicht verschwiegen."""

    source: str
    error: str


class PluginRegistry[PluginT: Plugin]:
    """Verzeichnis einer Plugin-Art.

    Wird je Art einmal angelegt und trägt ihren Namen (`attribute`, `entry_point_group`).
    Der Vertrag selbst — was ein Treiber können muss — steht **nicht** hier: er gehört zu
    seinem Fachbereich (`devices.driver`, `media.camera`), und dieser Kern kennt nur die
    Anmeldung.
    """

    def __init__(
        self,
        *,
        kind: str,
        plugin_type: type[PluginT],
        attribute: str,
        entry_point_group: str,
        missing_attribute_is_error: bool,
        builtin_package: str = BUILTIN_PACKAGE,
    ) -> None:
        self.kind = kind
        """Menschlicher Name der Art, für Meldungen und `GET /plugins`."""

        self._plugin_type = plugin_type
        self._attribute = attribute
        self._group = entry_point_group
        self._missing_is_error = missing_attribute_is_error
        self._builtin = builtin_package
        self._plugins: dict[str, PluginT] = {}
        self._errors: list[LoadError] = []

    # ── Anmeldung ──────────────────────────────────────────────────────────────

    def register(self, plugin: PluginT, *, replace: bool = False) -> None:
        """Meldet ein Plugin an.

        Ein zweites mit demselben Schlüssel wird abgelehnt, ausser `replace` ist gesetzt:
        zwei Treiber unter demselben Namen sind ein Konfigurationsfehler, und still den
        einen zu überschreiben macht ihn unauffindbar.
        """
        if plugin.key in self._plugins and not replace:
            raise ConfigurationError(
                f"{self.kind} '{plugin.key}' ist bereits angemeldet",
                existing=self._plugins[plugin.key].version,
            )
        self._plugins[plugin.key] = plugin

    def discover(self) -> None:
        """Lädt mitgelieferte und installierte Plugins."""
        self._discover_builtin()
        self._discover_entry_points()
        log.info(
            "Plugins geladen",
            extra={"art": self.kind, "count": len(self._plugins), "failed": len(self._errors)},
        )

    def _discover_builtin(self) -> None:
        try:
            package = importlib.import_module(self._builtin)
        except ImportError as error:
            self._errors.append(LoadError(source=self._builtin, error=str(error)))
            return

        for module_info in pkgutil.iter_modules(package.__path__):
            if module_info.name.startswith("_"):
                continue
            self._load_module(f"{self._builtin}.{module_info.name}")

    def _load_module(self, module_name: str) -> None:
        try:
            module = importlib.import_module(module_name)
            plugin = getattr(module, self._attribute, None)
            if plugin is None:
                if self._missing_is_error and not self._belongs_elsewhere(module):
                    self._errors.append(
                        LoadError(
                            source=module_name,
                            error=f"kein {self._attribute} definiert",
                        )
                    )
                # Sonst: das Modul gehört einer anderen Art, oder diese Art meldet
                # fehlende Attribute nicht. Beides ist kein Fehler — siehe Modulkopf.
                return
            if not isinstance(plugin, self._plugin_type):
                self._errors.append(
                    LoadError(
                        source=module_name,
                        error=f"{self._attribute} ist kein {self._plugin_type.__name__}",
                    )
                )
                return
            self.register(plugin, replace=True)
        except Exception as error:  # noqa: BLE001 — ein Plugin darf den Hub nicht töten
            self._errors.append(
                LoadError(source=module_name, error=f"{type(error).__name__}: {error}")
            )
            log.warning(
                "Plugin konnte nicht geladen werden",
                # Nicht "module": das ist ein reserviertes Feld im LogRecord.
                extra={"art": self.kind, "plugin_module": module_name, "error": str(error)},
            )

    def _belongs_elsewhere(self, module: object) -> bool:
        """Ob das Modul sich unter dem Namen einer **anderen** Art anmeldet.

        Dann ist das fehlende eigene Attribut keine Nachlässigkeit, sondern die
        Arbeitsteilung: in `drivers/` liegen alle Arten zusammen (ADR-0003).
        """
        return any(
            getattr(module, attribute, None) is not None
            for attribute in KNOWN_ATTRIBUTES - {self._attribute}
        )

    def _discover_entry_points(self) -> None:
        for entry_point in entry_points(group=self._group):
            try:
                plugin = entry_point.load()
                if callable(plugin) and not isinstance(plugin, self._plugin_type):
                    # Eine Fabrik ist erlaubt: ein Plugin, das erst beim Laden weiss, was
                    # es anmeldet (etwa nach Prüfung einer Bibliothek).
                    plugin = plugin()
                if not isinstance(plugin, self._plugin_type):
                    self._errors.append(
                        LoadError(
                            source=entry_point.name,
                            error=f"liefert kein {self._plugin_type.__name__}",
                        )
                    )
                    continue
                self.register(plugin, replace=True)
            except Exception as error:  # noqa: BLE001
                self._errors.append(
                    LoadError(source=entry_point.name, error=f"{type(error).__name__}: {error}")
                )
                log.warning(
                    "Plugin-Entry-Point fehlerhaft",
                    extra={"art": self.kind, "entry_point": entry_point.name, "error": str(error)},
                )

    # ── Nutzung ────────────────────────────────────────────────────────────────

    def get(self, key: str) -> PluginT | None:
        return self._plugins.get(key)

    def require(self, key: str) -> PluginT:
        """Wie `get`, wirft aber mit der Liste des Vorhandenen.

        „Unbekannter Treibertyp 'gopro'" allein lässt den Aufrufer raten; mit der Liste
        sieht er den Tippfehler.
        """
        plugin = self._plugins.get(key)
        if plugin is None:
            raise ConfigurationError(
                f"{self.kind} '{key}' ist nicht verfügbar",
                available=self.available(),
            )
        return plugin

    def available(self) -> tuple[str, ...]:
        return tuple(sorted(self._plugins))

    def plugins(self) -> tuple[PluginT, ...]:
        return tuple(self._plugins[key] for key in sorted(self._plugins))

    def errors(self) -> tuple[LoadError, ...]:
        return tuple(self._errors)

    def describe(self) -> list[dict[str, Any]]:
        """Manifeste für `GET /plugins` und die Oberfläche (§60)."""
        return [
            {
                "key": plugin.key,
                "version": plugin.version,
                "description": plugin.description,
                "config_schema": plugin.config_schema,
            }
            for plugin in self.plugins()
        ]

    def __contains__(self, key: object) -> bool:
        return key in self._plugins

    def __len__(self) -> int:
        return len(self._plugins)
