"""Plugin-Kern (Spec §60, WP-033a).

Der Mechanismus ist für alle Arten derselbe; geprüft wird er an einer eigenen, kleinen
Art, damit die Tests nicht an Gerätetreibern hängen.

Die zwei wichtigen Tests:

* `test_a_module_of_another_kind_is_not_an_error` — die Eigenschaft, die beim Umbau auf den
  gemeinsamen Kern einmal verlorengegangen ist.
* `test_every_registry_attribute_is_known` — sie hält die Liste vollständig, damit es
  nicht wieder passiert.
"""

from __future__ import annotations

import sys
import types
from dataclasses import dataclass, field
from typing import Any

import pytest

from core.errors import ConfigurationError
from core.plugins import KNOWN_ATTRIBUTES, PluginRegistry


@dataclass(frozen=True, slots=True)
class ThingPlugin:
    """Ein Plugin-Manifest zum Testen."""

    key: str
    version: str = "1.0.0"
    description: str = "Ding"
    config_schema: dict[str, Any] = field(default_factory=dict)


def registry(
    *, missing_is_error: bool = True, package: str = "tests_fake_plugins"
) -> PluginRegistry[ThingPlugin]:
    return PluginRegistry(
        kind="Ding",
        plugin_type=ThingPlugin,
        attribute="THING",
        entry_point_group="motherplant.things.test",
        missing_attribute_is_error=missing_is_error,
        builtin_package=package,
    )


@pytest.fixture
def fake_package() -> Any:
    """Ein Paket mit vier Modulen: gutes Plugin, falscher Typ, fremde Art, gar nichts.

    Von Hand gebaut und nicht auf die Platte geschrieben: der Fund läuft über
    `importlib`, und ein Modul im Speicher ist dafür genauso echt — ohne Dateien, die ein
    abgebrochener Test liegenlässt.
    """
    package = types.ModuleType("tests_fake_plugins")
    package.__path__ = []
    sys.modules["tests_fake_plugins"] = package

    good = types.ModuleType("tests_fake_plugins.good")
    setattr(good, "THING", ThingPlugin(key="good"))  # noqa: B010

    wrong = types.ModuleType("tests_fake_plugins.wrong")
    setattr(wrong, "THING", "kein Manifest")  # noqa: B010

    foreign = types.ModuleType("tests_fake_plugins.foreign")
    setattr(foreign, "CAMERA", object())  # noqa: B010

    silent = types.ModuleType("tests_fake_plugins.silent")

    broken = types.ModuleType("tests_fake_plugins.broken")

    names = {
        "good": good,
        "wrong": wrong,
        "foreign": foreign,
        "silent": silent,
        "broken": broken,
    }
    for name, module in names.items():
        sys.modules[f"tests_fake_plugins.{name}"] = module

    yield names

    for name in list(sys.modules):
        if name.startswith("tests_fake_plugins"):
            del sys.modules[name]


def load(found: PluginRegistry[ThingPlugin], modules: list[str]) -> None:
    """Ruft den Fund je Modul auf.

    `pkgutil.iter_modules` findet in einem Paket ohne Dateien nichts, also wird der
    Ladeweg direkt benutzt — es ist derselbe.
    """
    for name in modules:
        found._load_module(f"tests_fake_plugins.{name}")  # noqa: SLF001


# ── Anmeldung ─────────────────────────────────────────────────────────────────


def test_a_good_plugin_is_registered(fake_package: Any) -> None:
    found = registry()
    load(found, ["good"])
    assert found.available() == ("good",)
    assert found.errors() == ()
    assert "good" in found


def test_a_wrong_type_is_reported(fake_package: Any) -> None:
    """Ein Manifest, das keins ist, wäre sonst ein Fehler beim ersten Benutzen — also
    irgendwann später und an einer anderen Stelle."""
    found = registry()
    load(found, ["wrong"])
    assert found.available() == ()
    assert len(found.errors()) == 1
    assert "ThingPlugin" in found.errors()[0].error


def test_a_module_without_the_attribute_is_reported_when_that_is_an_error(
    fake_package: Any,
) -> None:
    found = registry(missing_is_error=True)
    load(found, ["silent"])
    assert len(found.errors()) == 1
    assert "THING" in found.errors()[0].error


def test_a_module_without_the_attribute_is_fine_when_that_is_allowed(
    fake_package: Any,
) -> None:
    """Die Asymmetrie aus WP-028b, als Parameter: im Kamera-Register ist ein Modul ohne
    `CAMERA` kein Fehler, im Geräte-Register schon."""
    found = registry(missing_is_error=False)
    load(found, ["silent"])
    assert found.errors() == ()


def test_a_module_of_another_kind_is_not_an_error(fake_package: Any) -> None:
    """**Die Eigenschaft, die beim Umbau einmal verlorenging.**

    In `drivers/` liegen alle Arten zusammen (ADR-0003). Ein Modul, das sich unter dem
    Namen einer anderen bekannten Art anmeldet, hat hier nichts zu melden — das ist
    Arbeitsteilung und keine Nachlässigkeit. Nach dem Umbau meldete `GET /plugins`
    `drivers.camera_simulation` wieder als „kein PLUGIN definiert".
    """
    found = registry(missing_is_error=True)
    load(found, ["foreign"])
    assert found.errors() == (), "ein Modul mit CAMERA ist kein kaputter Ding-Treiber"


def test_registering_twice_is_refused_unless_replacing() -> None:
    found = registry()
    plugin = ThingPlugin(key="x")
    found.register(plugin)
    with pytest.raises(ConfigurationError):
        found.register(plugin)
    found.register(plugin, replace=True)
    assert len(found) == 1


def test_a_missing_builtin_package_is_reported_not_raised() -> None:
    """Ein defektes Plugin darf den Hub nicht mitnehmen — auch dann nicht, wenn das ganze
    Paket fehlt."""
    found = registry(package="gibt_es_nicht")
    found.discover()
    assert len(found.errors()) == 1
    assert "gibt_es_nicht" in found.errors()[0].source


# ── Nutzung ───────────────────────────────────────────────────────────────────


def test_require_names_what_exists(fake_package: Any) -> None:
    """„Unbekannter Typ 'gopro'" allein lässt den Aufrufer raten."""
    found = registry()
    load(found, ["good"])
    with pytest.raises(ConfigurationError) as error:
        found.require("gopro")
    assert "gopro" in str(error.value)


def test_describe_returns_the_manifest(fake_package: Any) -> None:
    """Die Oberfläche baut daraus ihre Formulare (§60)."""
    found = registry()
    load(found, ["good"])
    described = found.describe()
    assert described == [
        {"key": "good", "version": "1.0.0", "description": "Ding", "config_schema": {}}
    ]


# ── Die Liste der bekannten Attribute ─────────────────────────────────────────


def test_every_registry_attribute_is_known() -> None:
    """**Hält `KNOWN_ATTRIBUTES` vollständig.**

    Fehlt der Name einer Art in der Liste, melden die anderen Register deren Module als
    kaputt. Der Fehler ist harmlos aussehende Rauschmeldung — und deckt eine echte zu.
    """
    from devices.registry import DriverRegistry
    from media.camera import CameraRegistry

    for found in (DriverRegistry(), CameraRegistry()):
        attribute = found._attribute  # noqa: SLF001
        assert attribute in KNOWN_ATTRIBUTES, f"{attribute} fehlt in KNOWN_ATTRIBUTES"


def test_the_real_registries_load_without_errors() -> None:
    """Beide Register finden dieselben Module in `drivers/` und dürfen sich nicht
    gegenseitig als kaputt melden."""
    from devices.registry import DriverRegistry
    from media.camera import CameraRegistry

    devices = DriverRegistry()
    devices.discover()
    cameras = CameraRegistry()
    cameras.discover()

    assert devices.errors() == (), devices.errors()
    assert cameras.errors() == (), cameras.errors()
    assert "simulation" in devices
    assert "simulation" in cameras


# ── Der Endpunkt ──────────────────────────────────────────────────────────────


async def test_the_endpoint_lists_kinds_and_errors(client: Any) -> None:
    """`GET /plugins` (§60): was geladen ist, und was nicht geladen werden konnte.

    Geprüft wird auf **Teilmenge**, nicht auf Gleichheit: wer ein Beispiel-Plugin
    installiert hat (`examples/plugins/`), hat einen Treiber mehr — und der Test soll das
    nicht bestrafen.
    """
    body = (await client.get("/api/v1/plugins")).json()

    kinds = {kind["kind"]: kind for kind in body["kinds"]}
    assert "Gerätetreiber" in kinds
    assert "Kameratreiber" in kinds

    devices = kinds["Gerätetreiber"]
    assert devices["attribute"] == "PLUGIN"
    assert devices["entry_point_group"] == "motherplant.drivers"
    keys = {plugin["key"] for plugin in devices["loaded"]}
    assert {"simulation", "mqtt"} <= keys
    assert devices["errors"] == [], devices["errors"]


async def test_the_endpoint_names_the_kinds_that_do_not_exist_yet(client: Any) -> None:
    """Wer nach einer Plugin-Art sucht und nichts findet, weiss sonst nicht, ob er falsch
    gesucht hat.

    §60 nennt sechs Arten; vier sind gebaut (Gerät, Kamera, Zustellkanal seit WP-033b,
    Sensor-Typen seit WP-033c). Die geplanten müssen **ihren Grund nennen** — eine Liste von
    Namen ohne „woran hängt es" beantwortet die Frage nicht, die jemand hat.
    """
    body = (await client.get("/api/v1/plugins")).json()
    planned = {item["kind"]: item for item in body["planned"]}

    assert "AI Provider" in planned
    assert planned["AI Provider"]["workpackage"] == "WP-034"
    assert "Notification Provider" not in planned, "seit WP-033b gebaut"
    assert all(item["status"] for item in planned.values()), "jede nennt ihren Grund"


async def test_the_endpoint_lists_the_four_built_kinds(client: Any) -> None:
    """Vier der sechs Arten aus §60 sind gebaut — und jede hat ihren eigenen Anmeldenamen."""
    body = (await client.get("/api/v1/plugins")).json()
    kinds = {item["kind"]: item for item in body["kinds"]}

    assert {"Gerätetreiber", "Kameratreiber", "Notification Provider", "Sensor-Typen"} <= set(kinds)
    assert kinds["Notification Provider"]["attribute"] == "NOTIFIER"
    assert kinds["Sensor-Typen"]["attribute"] == "SENSOR_TYPES"
    assert all(kind["errors"] == [] for kind in kinds.values()), kinds


async def test_the_error_count_matches_the_kinds(client: Any) -> None:
    body = (await client.get("/api/v1/plugins")).json()
    assert body["error_count"] == sum(len(kind["errors"]) for kind in body["kinds"])
