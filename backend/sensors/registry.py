"""Sensor-Typen aus Plugins (Spec §7, §60, WP-033c).

§7 verlangt ausdrücklich, dass **neue Sensor-Typen über Plugins** dazukommen können. Sie
sind seit WP-003 Daten und kein Enum — es fehlte also nur der Weg, auf dem ein Plugin Zeilen
mitbringt.

**Die offene Frage war: Migration, Seed oder Laufzeit? Antwort: Laufzeit, beim Start,
idempotent.**

* Eine **Migration** kann ein Plugin nicht mitbringen — die Alembic-Kette gehört der
  Anwendung, und ein Plugin, das daran hängt, macht das Aufspielen einer Version davon
  abhängig, welche Plugins gerade installiert sind.
* Der **Seed** läuft einmal. Ein Plugin, das danach installiert wird, brauchte einen zweiten
  Weg — und zwei Wege in dieselbe Tabelle sind zwei Wahrheiten.
* Also **beim Start**: das Register liest, was angemeldet ist, und legt an, **was fehlt**.

**Was schon da ist, wird nicht überschrieben** — und das ist die eigentliche Entscheidung.
Jemand kann die Plausibilitätsgrenzen seines Typs angepasst haben, weil sein Sensor anders
misst; ein Plugin-Update würde das sonst still zurücksetzen, und die nächste Messreihe
hätte Lücken, die niemand erklären kann. Ein Plugin **schlägt vor**, es setzt nicht durch.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.logging import get_logger
from core.plugins import PluginRegistry

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class SensorTypeSpec:
    """Ein Sensor-Typ, wie ein Plugin ihn mitbringt.

    Dieselben Felder wie `sensors.models.SensorType` — bewusst als eigene Klasse und nicht das
    ORM-Modell: ein Plugin soll eine Beschreibung liefern, keinen Datenbankzustand. Wer ein
    ORM-Objekt herausreicht, lädt dazu ein, es zu speichern, zu ändern oder an eine Session
    zu hängen, die es nicht kennt.
    """

    id: str
    name: str
    unit: str
    category: str = "environment"
    description: str | None = None
    default_interval_s: int = 30
    min_value: float | None = None
    max_value: float | None = None
    precision: int = 1


@dataclass(frozen=True, slots=True)
class SensorTypePlugin:
    """Anmeldung eines oder mehrerer Sensor-Typen."""

    key: str
    types: tuple[SensorTypeSpec, ...]
    version: str = "0.1.0"
    description: str = ""
    config_schema: dict[str, Any] = field(default_factory=dict)


class SensorTypeRegistry(PluginRegistry[SensorTypePlugin]):
    """Verzeichnis der mitgebrachten Sensor-Typen.

    **Ein Modul ohne `SENSOR_TYPES` ist kein Fehler** — dieselbe Asymmetrie wie bei Kameras
    und Zustellkanälen: in `drivers/` liegen alle Arten zusammen (ADR-0003).
    """

    def __init__(self) -> None:
        super().__init__(
            kind="Sensor-Typen",
            plugin_type=SensorTypePlugin,
            attribute="SENSOR_TYPES",
            entry_point_group="motherplant.sensor_types",
            missing_attribute_is_error=False,
        )


@dataclass(frozen=True, slots=True)
class Applied:
    """Was das Anlegen ergeben hat — **beides, und beides gehört protokolliert**."""

    created: list[str]
    kept: list[str]
    """Typen, die es schon gab. Sie werden **nicht** überschrieben; wer sie angepasst hat,
    behält seine Anpassung."""

    conflicts: list[tuple[str, str, str]]
    """`(id, vorhandene Quelle, anbietende Quelle)` — zwei Plugins wollen denselben Typ.

    Das ist kein Fehler, den man wegdrücken darf: der zweite bekommt seinen Typ nicht, und
    wenn seine Einheit eine andere ist, misst er ab sofort in einer fremden. Sichtbar in
    `GET /plugins` und im Log.
    """


def _origin(row: Any) -> str:
    """Woher ein vorhandener Typ kommt — in einem Wort, das in einer Meldung stehen kann."""
    if row.plugin:
        return str(row.plugin)
    return "builtin" if row.is_builtin else "von Hand angelegt"


async def apply(session: AsyncSession, registry: SensorTypeRegistry) -> Applied:
    """Legt fehlende Sensor-Typen an. Idempotent.

    Läuft beim Start und bei jedem Neustart. Was schon existiert, bleibt unberührt — auch
    dann, wenn das Plugin inzwischen andere Werte nennt.
    """
    from sensors.models import SensorType

    # `plugin` und `is_builtin` gibt es seit dem ersten Datenmodell und sie sagen genau das
    # (§60). **Drei Fälle, nicht zwei:** mitgeliefert, von einem Plugin — und von Hand
    # angelegt (`POST /sensors/types`, weder das eine noch das andere). Der dritte ist beim
    # Testschreiben aufgefallen, und er gehört benannt: „ein Plugin wollte einen Typ, den es
    # schon gibt" liest sich anders, je nachdem, ob der Kern oder ein Mensch ihn angelegt hat.
    existing = {row.id: _origin(row) for row in (await session.scalars(select(SensorType))).all()}
    created: list[str] = []
    kept: list[str] = []
    conflicts: list[tuple[str, str, str]] = []

    for plugin in registry.plugins():
        for spec in plugin.types:
            if spec.id in existing:
                previous = existing[spec.id]
                if previous != plugin.key:
                    conflicts.append((spec.id, previous, plugin.key))
                else:
                    kept.append(spec.id)
                continue
            session.add(
                SensorType(
                    id=spec.id,
                    name=spec.name,
                    unit=spec.unit,
                    category=spec.category,
                    description=spec.description,
                    default_interval_s=spec.default_interval_s,
                    min_value=spec.min_value,
                    max_value=spec.max_value,
                    precision=spec.precision,
                    is_builtin=False,
                    plugin=plugin.key,
                )
            )
            existing[spec.id] = plugin.key
            created.append(spec.id)

    if created or conflicts:
        await session.flush()
        log.info(
            "Sensor-Typen aus Plugins",
            extra={"angelegt": created, "vorhanden": len(kept), "konflikte": conflicts},
        )
    return Applied(created=created, kept=kept, conflicts=conflicts)
