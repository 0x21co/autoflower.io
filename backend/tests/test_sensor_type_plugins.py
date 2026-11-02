"""Sensor-Typen aus Plugins (Spec §7, §60, WP-033c).

**Die Entscheidung, um die es geht:** ein Plugin **schlägt vor**, es setzt nicht durch. Was
schon in der Datenbank steht, bleibt — auch wenn das Plugin inzwischen andere Werte nennt.
Jemand kann die Plausibilitätsgrenzen seines Typs angepasst haben, weil sein Sensor anders
misst; ein Plugin-Update würde das sonst still zurücksetzen, und die nächste Messreihe hätte
Lücken, die niemand erklären kann.
"""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.plugins import KNOWN_ATTRIBUTES
from sensors.models import SensorType
from sensors.registry import SensorTypePlugin, SensorTypeRegistry, SensorTypeSpec, apply
from tests.conftest import ensure_sensor_types


def spec(type_id: str = "bodenleitfaehigkeit", **overrides: Any) -> SensorTypeSpec:
    base: dict[str, Any] = {
        "id": type_id,
        "name": "Bodenleitfähigkeit",
        "unit": "ms_cm",
        "category": "substrate",
        "min_value": 0.0,
        "max_value": 10.0,
    }
    return SensorTypeSpec(**(base | overrides))


def registry_with(*plugins: SensorTypePlugin) -> SensorTypeRegistry:
    found = SensorTypeRegistry()
    for plugin in plugins:
        found.register(plugin)
    return found


@pytest.fixture
def fake_package() -> Iterator[None]:
    """Ein Modul mit `SENSOR_TYPES`, von Hand gebaut.

    Im Speicher und nicht auf der Platte: der Fund läuft über `importlib`, und ein Modul im
    Speicher ist dafür genauso echt — ohne Dateien, die ein abgebrochener Test liegenlässt.
    """
    module = types.ModuleType("tests_fake_sensor_types")
    setattr(module, "SENSOR_TYPES", SensorTypePlugin(key="beispiel", types=(spec(),)))  # noqa: B010
    sys.modules["tests_fake_sensor_types"] = module
    yield
    del sys.modules["tests_fake_sensor_types"]


# ── Anmeldung ─────────────────────────────────────────────────────────────────


def test_the_attribute_is_known_to_the_other_registries() -> None:
    """Sonst melden Geräte- und Kameraregister ein Sensor-Typ-Modul als kaputt (WP-028b,
    WP-033a)."""
    assert "SENSOR_TYPES" in KNOWN_ATTRIBUTES


def test_a_module_with_sensor_types_is_found(fake_package: None) -> None:
    found = SensorTypeRegistry()
    found._load_module("tests_fake_sensor_types")  # noqa: SLF001

    assert found.available() == ("beispiel",)
    assert found.errors() == ()


def test_the_shipped_drivers_are_not_broken_sensor_type_plugins() -> None:
    """In `drivers/` liegen alle Arten zusammen (ADR-0003) — ein Gerätetreiber hat hier nichts
    zu melden."""
    found = SensorTypeRegistry()
    found.discover()
    assert found.errors() == (), found.errors()


# ── Anlegen ───────────────────────────────────────────────────────────────────


async def test_a_missing_type_is_created(session: AsyncSession) -> None:
    await ensure_sensor_types(session)
    result = await apply(session, registry_with(SensorTypePlugin(key="beispiel", types=(spec(),))))

    assert result.created == ["bodenleitfaehigkeit"]
    row = await session.get(SensorType, "bodenleitfaehigkeit")
    assert row is not None
    assert row.unit == "ms_cm"
    assert row.plugin == "beispiel", "die Herkunft steht dran"
    assert row.is_builtin is False


async def test_applying_twice_changes_nothing(session: AsyncSession) -> None:
    """Läuft bei jedem Start — also muss der zweite Lauf ein Nichtstun sein."""
    await ensure_sensor_types(session)
    plugin = SensorTypePlugin(key="beispiel", types=(spec(),))

    erste = await apply(session, registry_with(plugin))
    zweite = await apply(session, registry_with(plugin))

    assert erste.created == ["bodenleitfaehigkeit"]
    assert zweite.created == []
    assert zweite.kept == ["bodenleitfaehigkeit"]


async def test_an_existing_type_is_not_overwritten(session: AsyncSession) -> None:
    """**Ein Plugin schlägt vor, es setzt nicht durch.**

    Wer die Grenzen seines Typs angepasst hat, weil sein Sensor anders misst, behält die
    Anpassung — sonst setzt ein Plugin-Update sie still zurück, und die nächste Messreihe hat
    Lücken, die niemand erklären kann.
    """
    await ensure_sensor_types(session)
    await apply(session, registry_with(SensorTypePlugin(key="beispiel", types=(spec(),))))

    row = await session.get(SensorType, "bodenleitfaehigkeit")
    assert row is not None
    row.max_value = 3.0  # von Hand angepasst
    await session.flush()

    await apply(
        session,
        registry_with(SensorTypePlugin(key="beispiel", types=(spec(max_value=10.0),))),
    )
    assert row.max_value == 3.0


async def test_a_builtin_type_is_never_replaced(session: AsyncSession) -> None:
    """Ein Plugin, das `temperature` mitbringt, bekommt es nicht — und der Konflikt wird
    genannt, nicht verschluckt."""
    await ensure_sensor_types(session)
    result = await apply(
        session,
        registry_with(
            SensorTypePlugin(
                key="fremd", types=(spec("temperature", name="Andere Temperatur", unit="kelvin"),)
            )
        ),
    )

    assert result.created == []
    assert result.conflicts == [("temperature", "builtin", "fremd")]

    row = await session.get(SensorType, "temperature")
    assert row is not None
    assert row.unit == "celsius", "die kanonische Einheit bleibt"


async def test_two_plugins_offering_the_same_type_is_a_named_conflict(
    session: AsyncSession,
) -> None:
    """**Kein Fehler, den man wegdrücken darf.**

    Der zweite bekommt seinen Typ nicht — und wenn seine Einheit eine andere ist, misst er ab
    sofort in einer fremden. Das gehört gesagt.
    """
    await ensure_sensor_types(session)
    ersts = SensorTypePlugin(key="eins", types=(spec(unit="ms_cm"),))
    zweit = SensorTypePlugin(key="zwei", types=(spec(unit="us_cm"),))

    await apply(session, registry_with(ersts))
    result = await apply(session, registry_with(zweit))

    assert result.conflicts == [("bodenleitfaehigkeit", "eins", "zwei")]
    row = await session.get(SensorType, "bodenleitfaehigkeit")
    assert row is not None
    assert row.unit == "ms_cm"


async def test_the_builtin_types_are_marked_as_builtin(session: AsyncSession) -> None:
    """Ohne die Herkunft weiss niemand, was beim Entfernen eines Plugins zurückbleibt.

    Die Felder dafür — `is_builtin` und `plugin` — stehen seit dem ersten Datenmodell im
    Modell. WP-033c hat zwischenzeitlich eine dritte Spalte angelegt, die dasselbe sagte;
    aufgefallen ist die Verdopplung erst beim Frischtest gegen eine leere Datenbank.
    """
    await ensure_sensor_types(session)
    rows = {row.id: row for row in (await session.scalars(select(SensorType))).all()}
    for type_id in ("temperature", "humidity", "co2"):
        assert rows[type_id].is_builtin
        assert rows[type_id].plugin is None

    # **Nicht „alle Zeilen"**: ein Typ kann auch von Hand angelegt worden sein
    # (`POST /sensors/types`, dann `is_builtin=False` ohne Plugin). Der erste Anlauf dieses
    # Tests behauptete das Gegenteil und fiel um, sobald die ganze Testreihe lief — die
    # Tabelle wird zwischen Tests nicht geleert, weil sie Stammdaten enthält.


async def test_a_hand_made_type_is_named_as_such(session: AsyncSession) -> None:
    """**Drei Fälle, nicht zwei.**

    Mitgeliefert, von einem Plugin — und von Hand angelegt. „Ein Plugin wollte einen Typ, den
    es schon gibt" liest sich anders, je nachdem, wer ihn angelegt hat.
    """
    await ensure_sensor_types(session)
    session.add(
        SensorType(
            id="blattnaesse", name="Blattnässe", unit="percent", is_builtin=False, plugin=None
        )
    )
    await session.flush()

    result = await apply(
        session,
        registry_with(SensorTypePlugin(key="fremd", types=(spec("blattnaesse"),))),
    )
    assert result.conflicts == [("blattnaesse", "von Hand angelegt", "fremd")]


async def test_a_sensor_can_use_a_plugin_type(session: AsyncSession) -> None:
    """Der eigentliche Zweck: **§7 verlangt, dass neue Typen dazukommen können** — und ein
    Sensor mit einem Typ, den es nicht gibt, wird beim ersten Messwert abgelehnt."""
    from datetime import date

    from grow.models import Grow
    from sensors.models import Sensor

    await ensure_sensor_types(session)
    await apply(session, registry_with(SensorTypePlugin(key="beispiel", types=(spec(),))))

    grow = Grow(number=760, name="Plugin-Typ", started_at=date(2026, 8, 1))
    session.add(grow)
    await session.flush()
    sensor = Sensor(
        grow_id=grow.id,
        sensor_type_id="bodenleitfaehigkeit",
        name="EC im Substrat",
        external_key="760-ec",
    )
    session.add(sensor)
    await session.flush()

    assert sensor.sensor_type_id == "bodenleitfaehigkeit"
