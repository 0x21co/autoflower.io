"""Anmeldung von Zustellkanälen als Plugin (Spec §38, §60, WP-033b).

Der Mechanismus ist derselbe wie bei Geräte- und Kameratreibern (`core/plugins.py`, WP-033a):
ein Modul stellt eine Instanz unter einem bekannten Namen bereit, das Register findet sie im
mitgelieferten Paket und über Entry-Points, und **ein defektes Plugin nimmt den Hub nicht
mit**.

**Ein Modul ohne `NOTIFIER` ist kein Fehler** — dieselbe Asymmetrie wie bei den Kameras
(WP-028b): in `drivers/` liegen alle Arten zusammen (ADR-0003), und ein Gerätetreiber hat hier
nichts zu melden.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from alerts.channels import Channel
from core.plugins import PluginRegistry


@dataclass(frozen=True, slots=True)
class NotifierPlugin:
    """Anmeldung eines Zustellkanals.

    `config_schema` beschreibt, was der Kanal braucht — die Oberfläche baut daraus ihr
    Formular (§60), und `secret_fields` sagt, welche Felder **nicht** wieder hinausgehen.
    """

    channel_type: str
    factory: Callable[..., Channel]
    version: str = "0.1.0"
    description: str = ""
    config_schema: dict[str, Any] = field(default_factory=dict)
    secret_fields: tuple[str, ...] = ()
    """Felder, deren Werte nie in einer Antwort stehen (§58).

    Ein Token, das einmal in einer Liste steht, steht danach in einem Log, in einem
    Screenshot und in einem Fehlerbericht. Der Endpunkt liefert stattdessen `"***"` —
    **nicht** den gekürzten Wert: die ersten vier Zeichen eines Tokens sind schon eine
    Auskunft.
    """

    @property
    def key(self) -> str:
        return self.channel_type


class NotifierRegistry(PluginRegistry[NotifierPlugin]):
    """Verzeichnis der verfügbaren Zustellkanäle."""

    def __init__(self) -> None:
        super().__init__(
            kind="Notification Provider",
            plugin_type=NotifierPlugin,
            attribute="NOTIFIER",
            entry_point_group="motherplant.notifiers",
            missing_attribute_is_error=False,
        )

    def create(self, channel_type: str, config: dict[str, Any]) -> Channel:
        """Baut einen Kanal aus seiner Konfiguration."""
        return self.require(channel_type).factory(config=config)
