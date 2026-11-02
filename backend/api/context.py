"""Anwendungskontext.

Ein Container für die langlebigen Abhängigkeiten (Settings, Uhr, Event-Bus, später
Datenbank und Treiber-Registry). Er hängt an `app.state` und wird per Dependency in
die Endpunkte gegeben — damit gibt es keine globalen Singletons, und Tests können
jede Abhängigkeit ersetzen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from alerts.engine import AlertEngine
from auth.service import LoginThrottle
from automation.gateway import ActuationGateway
from automation.scheduler import AutomationScheduler
from automation.simulation import SimulationScheduler
from core.backup_remote import S3Target
from core.backup_scheduler import BackupScheduler
from core.clock import Clock, SimulationClock, SystemClock
from core.config import Settings
from core.cron import parse as parse_cron
from core.database import Database
from core.encryption import Recipe
from core.events import EventBus
from core.logging import get_logger
from devices.driver import DeviceDriver
from devices.manager import DeviceManager
from devices.mqtt import MqttClient
from devices.registry import DriverRegistry
from devices.telemetry import MqttTelemetryBridge
from integrations.home_assistant import HomeAssistantBridge
from media.camera import CameraRegistry
from media.canopy_scheduler import CanopyScheduler
from media.scheduler import CameraScheduler
from media.stream import StreamHub
from sensors.ingest import IngestThrottle
from sensors.metrics import StabilityCache
from sensors.registry import SensorTypeRegistry

log = get_logger(__name__)

VERSION = "1.0.0"
"""Plattformversion. Spec §66-§70."""


@dataclass(slots=True)
class AppContext:
    settings: Settings
    clock: Clock
    events: EventBus
    database: Database
    drivers: DriverRegistry
    mqtt: MqttClient
    telemetry: MqttTelemetryBridge
    devices: DeviceManager
    gateway: ActuationGateway
    scheduler: AutomationScheduler
    alerts: AlertEngine
    cameras: CameraRegistry
    sensor_types: SensorTypeRegistry
    """Sensor-Typen, die Plugins mitbringen (§7, §60, WP-033c).

    Angelegt werden sie beim Start (`apply`), und zwar nur die **fehlenden**: was schon da ist,
    kann jemand angepasst haben.
    """
    camera_scheduler: CameraScheduler
    canopy_scheduler: CanopyScheduler
    simulation_scheduler: SimulationScheduler
    """Simulationsmodus (WP-474b): rechnet mit, was die Klima-Automatik täte.

    Ein eigener Scheduler statt eines Zweigs im `AutomationScheduler`: der dort läuft im
    Zehn-Sekunden-Takt und endet am Actuation Gateway. Die Simulation braucht keinen
    schnellen Takt und darf das Gateway gar nicht erst kennen.
    """
    backups: BackupScheduler
    home_assistant: HomeAssistantBridge
    ingest_throttle: IngestThrottle
    """Mengenbegrenzung am Ingest-Pfad (WP-183b).

    Am Kontext aus demselben Grund wie `login_throttle`: ein Modul, das seinen Zustand
    selbst hält, teilt ihn zwischen allen Tests — und ein Test, der eine Grenze ausreizt,
    machte den nächsten grundlos rot.
    """

    image_ingest_throttle: IngestThrottle
    """Mengenbegrenzung am **Bild**-Ingest (WP-216, §24).

    Ein zweiter Zähler neben `ingest_throttle` und kein gemeinsamer: die beiden zählen
    verschiedene Größen (Zeilen gegen Dateien), und ein gemeinsamer Zähler liesse eine
    Kamera die Messwertquote ihres Nodes aufbrauchen. Die Begründung steht bei
    `Settings.ingest_max_images_per_minute`.
    """

    stability_cache: StabilityCache
    """Frist fuer den Climate Stability Score (WP-230).

    Am Kontext aus demselben Grund wie `ingest_throttle` und `login_throttle`: als
    Modulzustand teilten alle Tests eine Rechnung, und ein Test, der einen Score
    erzeugt, machte den naechsten falsch.
    """

    login_throttle: LoginThrottle
    """Fehlversuchszählung der Anmeldung (Review P1-7).

    Am Kontext und nicht als Modulzustand: sonst teilten sich alle Tests eine Zählung, und
    ein Test, der fünfmal ein falsches Passwort probiert, machte den nächsten langsam.
    """

    stream_hub: StreamHub
    """Verteiler der Live-Ansicht, ein Kanal je Kamera (WP-261, ADR-0030).

    Am Kontext aus demselben Grund wie jeder andere geteilte Laufzeitzustand hier: er
    haelt echte Abonnenten (offene HTTP-Antworten), und zwei Instanzen in einem Prozess
    haetten Betrachter, die nie ein Bild sehen.
    """

    started_at: datetime = field(init=False)

    def __post_init__(self) -> None:
        self.started_at = self.clock.now()

    @property
    def uptime_seconds(self) -> float:
        return (self.clock.now() - self.started_at).total_seconds()

    async def aclose(self) -> None:
        await self.scheduler.stop()
        await self.camera_scheduler.stop()
        await self.canopy_scheduler.stop()
        await self.simulation_scheduler.stop()
        await self.backups.stop()
        await self.devices.stop()
        await self.home_assistant.stop()
        await self.telemetry.stop()
        await self.mqtt.stop()
        await self.database.close()

    def create_driver(
        self, driver_type: str, device_id: str, config: dict[str, object]
    ) -> DeviceDriver:
        """Erzeugt einen Treiber mit den Abhängigkeiten des Hubs.

        Der MQTT-Client und die Datenbank werden immer mitgegeben — Treiber, die sie
        nicht brauchen, ignorieren sie. So muss der Aufrufer nicht wissen, welcher
        Treiber was benötigt. `database` kam mit WP-333 dazu: der AC-Infinity-Treiber
        liest darüber das eine gemeinsame Konto (`devices/ac_infinity_account.py`,
        WP-332) statt eigener Zugangsdaten je Gerät.
        """
        return self.drivers.create(
            driver_type,
            device_id=device_id,
            config=config,
            clock=self.clock,
            client=self.mqtt,
            database=self.database,
        )

    def uebernimm_einstellungen(self, geaendert: Settings) -> None:
        """Tauscht die Einstellungen und alles, was sie festhält (WP-118).

        **Nötig, weil `Settings` `frozen=True` ist** — eine laufende Konfiguration lässt
        sich nicht verbiegen, nur ersetzen.

        Bewusst **nicht** hier: Datenbank, MQTT, Treiber. Was die betrifft, steht nicht in
        `settings_store.AENDERBAR` und ist zur Laufzeit nicht änderbar.
        """
        self.settings = geaendert
        self.backups.configure(
            enabled=geaendert.backup_enabled,
            interval_h=geaendert.backup_interval_h,
            keep=geaendert.backup_keep,
            cron=parse_cron(geaendert.backup_cron) if geaendert.backup_cron else None,
            target=geaendert.backup_target,
            media_root=geaendert.media_root if geaendert.backup_media else None,
            notify=geaendert.backup_notify,
        )
        # media_target (WP-515) betrifft dieselben zwei laufenden Aufgaben.
        self.camera_scheduler.configure(geaendert)
        self.canopy_scheduler.configure(geaendert)


def build_context(settings: Settings, *, database: Database | None = None) -> AppContext:
    """Erzeugt den Kontext passend zum Betriebsmodus.

    Im Simulationsmodus läuft die Uhr im Zeitraffer (Spec §49), sonst in Echtzeit.

    `database` gibt eine schon gebaute Datenbank mit, statt hier eine zu erzeugen. Das
    braucht die Testreihe (WP-142), die sich **eine** Engine für alle Tests teilt; im
    Betrieb bleibt der Parameter leer.
    """
    clock: Clock = (
        SimulationClock(speed=settings.simulation_speed)
        if settings.is_simulation
        else SystemClock()
    )

    drivers = DriverRegistry()
    drivers.discover()
    for failure in drivers.errors():
        # Ein defekter Treiber wird gemeldet, nicht verschwiegen — er darf den Hub
        # aber auch nicht am Start hindern (Spec §60).
        log.warning(
            "Treiber nicht geladen",
            extra={"source": failure.source, "error": failure.error},
        )

    cameras = CameraRegistry()
    cameras.discover()
    for camera_failure in cameras.errors():
        log.warning(
            "Kameratreiber nicht geladen",
            extra={"source": camera_failure.source, "error": camera_failure.error},
        )

    events = EventBus()
    database = database if database is not None else Database(settings)
    mqtt = MqttClient(settings, clock)

    device_manager = DeviceManager(
        session_factory=database.session_factory,
        clock=clock,
        events=events,
        # Der Manager kennt keine Treiber-Abhängigkeiten; er bekommt eine Fabrik,
        # die sie kennt.
        build_driver=lambda driver_type, device_id, config: _driver_factory(
            drivers, driver_type, device_id, config, clock, mqtt, database
        ),
    )
    sensor_types = SensorTypeRegistry()
    sensor_types.discover()

    alert_engine = AlertEngine(
        session_factory=database.session_factory,
        clock=clock,
        events=events,
        timezone=str(settings.zone),
    )
    alert_engine.subscribe()
    gateway = ActuationGateway(
        session_factory=database.session_factory,
        clock=clock,
        events=events,
        devices=device_manager,
    )

    # Ein Zaehler fuer beide Ingest-Wege (WP-211, Punkt 5).
    ingest_throttle = IngestThrottle(clock, settings.ingest_max_per_minute)
    image_ingest_throttle = IngestThrottle(
        clock,
        settings.ingest_max_images_per_minute,
        einheit="Bilder",
        variable="MOTHERPLANT_INGEST_MAX_IMAGES_PER_MINUTE",
    )
    # Ein Speicher fuer den ganzen Prozess: Dashboard, Ueberwachung und Rule Engine
    # fragen dieselbe Zahl, und getrennte Speicher hiessen getrennte Laeufe (WP-230).
    stability_cache = StabilityCache(clock)

    context = AppContext(
        settings=settings,
        clock=clock,
        events=events,
        database=database,
        drivers=drivers,
        mqtt=mqtt,
        telemetry=MqttTelemetryBridge(
            client=mqtt,
            session_factory=database.session_factory,
            clock=clock,
            events=events,
            # **Dasselbe Objekt wie am HTTPS-Weg** (WP-211, Punkt 5). Zwei Zaehler waeren
            # zwei Grenzen: ein Node, der beide Wege benutzt, haette die doppelte Menge
            # frei. Die Firmware soll das nicht tun (`UsesCloudIngest()`, „nie beide"),
            # aber eine Begrenzung darf sich nicht darauf verlassen.
            throttle=ingest_throttle,
        ),
        devices=device_manager,
        gateway=gateway,
        alerts=alert_engine,
        scheduler=AutomationScheduler(
            session_factory=database.session_factory,
            clock=clock,
            events=events,
            devices=device_manager,
            gateway=gateway,
            zone=settings.zone,
            stability_cache=stability_cache,
        ),
        cameras=cameras,
        sensor_types=sensor_types,
        camera_scheduler=CameraScheduler(
            session_factory=database.session_factory,
            clock=clock,
            registry=cameras,
            settings=settings,
            zone=settings.zone,
        ),
        canopy_scheduler=CanopyScheduler(
            session_factory=database.session_factory,
            clock=clock,
            settings=settings,
        ),
        simulation_scheduler=SimulationScheduler(
            session_factory=database.session_factory,
            clock=clock,
        ),
        backups=BackupScheduler(
            session_factory=database.session_factory,
            clock=clock,
            directory=settings.backup_dir,
            media_root=settings.media_root if settings.backup_media else None,
            interval_h=settings.backup_interval_h,
            keep=settings.backup_keep,
            min_free_gb=settings.backup_min_free_gb,
            enabled=settings.backup_enabled,
            encryption=Recipe.from_settings(settings),
            remote_target=S3Target.from_settings(settings),
            cron=parse_cron(settings.backup_cron) if settings.backup_cron else None,
            zone=settings.zone,
            target=settings.backup_target,
            usb_mount_dir=settings.backup_usb_dir,
            usb_agent_dir=settings.usb_agent_dir,
            events=events,
            notify=settings.backup_notify,
        ),
        ingest_throttle=ingest_throttle,
        image_ingest_throttle=image_ingest_throttle,
        stability_cache=stability_cache,
        login_throttle=LoginThrottle(clock),
        stream_hub=StreamHub(),
        home_assistant=HomeAssistantBridge(
            mqtt,
            session_factory=database.session_factory,
            events=events,
            gateway=gateway,
            enabled=settings.home_assistant_enabled,
            discovery_prefix=settings.home_assistant_discovery_prefix,
        ),
    )
    return context


def _driver_factory(
    registry: DriverRegistry,
    driver_type: str,
    device_id: str,
    config: dict[str, object],
    clock: Clock,
    mqtt: MqttClient,
    database: Database,
) -> DeviceDriver:
    return registry.create(
        driver_type,
        device_id=device_id,
        config=config,
        clock=clock,
        client=mqtt,
        database=database,
    )
