"""Kamera-Abstraktion (Spec §26, §9, ADR-0003).

**Eine Kamera ist eine Quelle, kein Aktor.** Das ist die tragende Entscheidung dieses
Moduls, und sie ist der Grund, warum hier ein eigener Vertrag steht statt eines
`DeviceDriver`.

Ein `DeviceDriver` (Spec §9) hat `get_state`/`set_state` und fährt nach ADR-0004
zwingend durch das Actuation Gateway: jede Wirkung auf die Anlage geht durch die Safety
Policy, wird geklammert und protokolliert. Eine Kamera hat nichts zu schalten. Sie durch
diesen Pfad zu ziehen hätte drei Folgen, alle schlecht:

1. Der sicherheitskritischste Pfad des Projekts trüge Aufrufe, die keine Wirkung auf die
   Anlage haben — jede künftige Sicherheitsprüfung müsste den Sonderfall kennen.
2. `set_state(output=…)` hätte für eine Kamera keine Bedeutung; ein Vertrag mit
   bedeutungslosen Feldern verleitet dazu, ihn zu missbrauchen.
3. Das Audit Log (§56) bekäme Zeilen für Aufnahmen. Es soll beantworten, **wer die
   Anlage verändert hat** — eine Aufnahme verändert nichts.

Was die Kamera mit den Gerätetreibern teilt, bleibt aber gültig: gerätespezifischer
Code steht **nur** in `drivers/` (ADR-0003), die Anmeldung läuft über ein Plugin, und
ein defektes Plugin darf den Hub nicht mitnehmen.
"""

from __future__ import annotations

import abc
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from core.clock import Clock
from core.errors import DriverError
from core.logging import get_logger
from core.plugins import PluginRegistry

log = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class Frame:
    """Ein aufgenommenes Bild.

    Rohe Bytes und nichts weiter: Format und Abmessungen ermittelt `media.storage` **am
    Inhalt** (ADR-0009). Ein Treiber, der sein Format selbst behaupten darf, wäre eine
    zweite Wahrheit — und die unzuverlässigere, denn er beschreibt, was er zu senden
    glaubt.
    """

    data: bytes
    width: int | None = None
    height: int | None = None
    """Nur als Hinweis. Verbindlich ist, was aus den Bytes gelesen wird."""


@runtime_checkable
class CameraDriver(Protocol):
    """Schnittstelle einer Kamera.

    Absichtlich klein: verbinden, aufnehmen, trennen. Alles Weitere — wann aufgenommen
    wird, wohin das Bild geht, welche Art es hat — ist Sache des Hubs. Ein Treiber, der
    seinen eigenen Zeitplan mitbringt, wäre ein zweiter Scheduler.
    """

    @property
    def camera_id(self) -> str: ...

    async def connect(self) -> None:
        """Stellt die Verbindung her. Idempotent."""
        ...

    async def disconnect(self) -> None:
        """Gibt Ressourcen frei. Idempotent, wirft nicht."""
        ...

    async def capture(self) -> Frame:
        """Nimmt ein Bild auf.

        Wirft `DriverError`, wenn es nicht geht. **Kein leeres Bild als Ersatz**: ein
        schwarzes Rechteck in einem Timelapse ist schlimmer als eine Lücke, weil es wie
        eine Aufnahme aussieht.
        """
        ...


class BaseCamera(abc.ABC):
    """Gemeinsamer Unterbau: Konfiguration halten, Verbindungszustand merken."""

    driver_type: str = "base"

    def __init__(
        self, camera_id: str, config: dict[str, Any], clock: Clock, **extra: object
    ) -> None:
        self._camera_id = camera_id
        self._config = dict(config)
        self._clock = clock
        self._connected = False

    @property
    def camera_id(self) -> str:
        return self._camera_id

    @property
    def connected(self) -> bool:
        return self._connected

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    @abc.abstractmethod
    async def capture(self) -> Frame: ...

    def _require_connected(self) -> None:
        if not self._connected:
            raise DriverError(f"Kamera '{self._camera_id}' ist nicht verbunden")


@dataclass(frozen=True, slots=True)
class DiscoveredCamera:
    """Eine gefundene, noch nicht eingerichtete Kamera (WP-091).

    `config` ist der Vorschlag, mit dem sie sich anlegen lässt — der Benutzer muss ihn
    nicht aus einem Gerätepfad zusammensetzen.
    """

    driver_type: str
    name: str
    config: dict[str, Any]
    usable: bool = True
    note: str | None = None
    """Warum sie **nicht** brauchbar ist, wenn `usable` falsch ist.

    Eine gefundene Kamera, die nicht geht, wird gezeigt und nicht verschwiegen: „sie ist
    da, aber sie liefert kein JPEG" ist eine Auskunft, „sie ist nicht da" wäre eine
    falsche.
    """


@dataclass(frozen=True, slots=True)
class CameraPlugin:
    """Anmeldung eines Kameratreibers.

    Ein Modul in `drivers/` stellt eine Instanz davon unter dem Namen `CAMERA` bereit —
    nicht `PLUGIN`, weil dort die Gerätetreiber stehen und die beiden Verträge
    verschieden sind.
    """

    driver_type: str
    factory: Callable[..., CameraDriver]
    version: str = "0.1.0"
    description: str = ""
    config_schema: dict[str, Any] = field(default_factory=dict)

    controls: Callable[[dict[str, Any]], Awaitable[list[dict[str, Any]]]] | None = None
    """Welche Bildeinstellungen dieses Geraet kennt — **optional** (WP-115).

    Nimmt die Treiberkonfiguration entgegen (aus ihr geht hervor, um welches Geraet es
    geht) und liefert je Steuerung Name, Typ, Wertebereich, Vorgabe und aktuellen Wert.
    Die Oberflaeche baut ihr Formular daraus; sie kennt keine einzige Kamera-Eigenschaft.

    Optional, weil nicht jeder Treiber etwas zu melden hat und weil ein Treiber ohne
    Steuerungen weiterhin gueltig ist. Wer nichts liefert, bekommt in der Oberflaeche
    den Hinweis, dass diese Kamera nichts zum Einstellen anbietet — was etwas anderes
    ist als eine leere Liste ohne Erklaerung.
    """

    discover: Callable[[], Awaitable[list[DiscoveredCamera]]] | None = None
    """Angeschlossene Kameras finden — **optional** (WP-091).

    Ohne diese Funktion muss jemand den Gerätepfad erraten und eintippen. Das war der
    Zustand vor WP-091, und es ist genau der Punkt, an dem eine Anlage „meine Kamera nicht
    erkennt": sie hing da, `v4l2-ctl` war installiert, aber nichts hat je nachgesehen.

    Optional, weil nicht jeder Treiber suchen kann. Die Simulation hat kein Gerät zu
    finden, und eine IP-Kamera bräuchte mDNS oder einen Netzscan — beides ist eine
    Entscheidung für sich, keine Selbstverständlichkeit.
    """

    remote: bool = False
    """Die Kamera haengt an einem anderen Rechner und wird **nicht** abgefragt (WP-233).

    Ein Camera Edge Node liefert von sich aus (§20: alle Verbindungen gehen von ihm
    aus). „Jetzt aufnehmen" kann ihn deshalb nicht ausloesen, sondern nur **anfordern**;
    der Node holt die Anforderung beim naechsten Abruf ab (ADR-0029).

    **Als Eigenschaft des Treibers und nicht als Abfrage auf `driver_type == "edge"` im
    Endpunkt.** Der Endpunkt darf keinen Treibernamen kennen — sonst steht beim naechsten
    entfernten Kameratyp derselbe Sonderfall ein zweites Mal in einer Datei, die von
    Kameras nichts wissen soll.
    """

    ptz: bool = False
    """Die Kamera laesst sich schwenken/neigen/zoomen (WP-548).

    Dasselbe Muster wie `remote`: eine Eigenschaft des Treibers, keine Abfrage auf
    einen Treibernamen im Endpunkt. `POST /cameras/{id}/ptz` lehnt ab, wenn der
    Treiber dieser Kamera hier `False` meldet, statt stillschweigend nichts zu tun.
    """

    @property
    def key(self) -> str:
        """Kennung für den Plugin-Kern (`core.plugins.Plugin`)."""
        return self.driver_type


class CameraRegistry(PluginRegistry[CameraPlugin]):
    """Verzeichnis der verfügbaren Kameratreiber.

    Der Mechanismus steht seit WP-033a in `core/plugins.py`; hier bleibt der Vertrag.

    **Ein Modul ohne `CAMERA` ist kein Fehler:** die meisten Module in `drivers/` sind
    Gerätetreiber und haben hier nichts zu melden. Umgekehrt gilt dasselbe — und im
    Geräte-Register ist es genau andersherum, mit Absicht (WP-028b).
    """

    def __init__(self) -> None:
        super().__init__(
            kind="Kameratreiber",
            plugin_type=CameraPlugin,
            attribute="CAMERA",
            entry_point_group="motherplant.cameras",
            missing_attribute_is_error=False,
        )

    def create(
        self, driver_type: str, camera_id: str, config: dict[str, Any], clock: Clock
    ) -> CameraDriver:
        """Baut einen Treiber.

        Die Uhr kommt von aussen, wie überall im Projekt (`core.clock`): ohne sie liesse
        sich eine Intervallaufnahme nicht im Zeitraffer testen, und der Simulationsmodus
        (§49) wäre an dieser Stelle blind.
        """
        return self.require(driver_type).factory(camera_id=camera_id, config=config, clock=clock)
