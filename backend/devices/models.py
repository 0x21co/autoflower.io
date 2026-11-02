"""ORM-Modelle für Nodes, Geräte und Gerätezustände (Spec §6, §8, §9, §10)."""

from __future__ import annotations

import enum
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from core.database import Base
from core.models import HasMetadata, JsonDict, SlugPrimaryKey, Timestamped, UUIDPrimaryKey

if TYPE_CHECKING:
    from grow.models import Grow, Zone
    from sensors.models import Sensor


class NodeStatus(enum.StrEnum):
    ONLINE = "online"
    OFFLINE = "offline"
    FALLBACK = "fallback"
    """Der Node hat den Heartbeat verloren und fährt sein lokales Fallback-Profil
    (Spec §36, §37)."""


class Node(Base, SlugPrimaryKey, Timestamped, HasMetadata):
    """Ein Grow Node, üblicherweise ein ESP32 (Spec §6).

    Sensoren und Aktorkanäle hängen am Node, nicht am Hub. Der Node kennt ein
    lokales Fallback-Profil, damit der Grow beim Ausfall des Hubs weiterläuft.
    """

    __tablename__ = "node"
    __table_args__ = (UniqueConstraint("mac_address", name="uq_node_mac_address"),)

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    location: Mapped[str | None] = mapped_column(String(120), default=None)
    kind: Mapped[str] = mapped_column(String(40), default="esp32", nullable=False)

    status: Mapped[NodeStatus] = mapped_column(
        Enum(NodeStatus, name="node_status"), default=NodeStatus.OFFLINE, nullable=False
    )
    firmware_version: Mapped[str | None] = mapped_column(String(40), default=None)
    """Zuletzt vom Node im Heartbeat gemeldete Version (Spec §45, `MqttTelemetryBridge`).

    Was für *diesen* Node verfügbar wäre, ist keine gespeicherte Spalte mehr, sondern
    wird aus `FirmwareRelease` live errechnet (`devices/firmware.py`, WP-039a) — sonst
    gäbe es zwei Wahrheiten, und die gespeicherte war nie geschrieben worden (Fund beim
    Bauen dieses Pakets: die Spalte stand seit WP-019 ungenutzt in der Datenbank, dieselbe
    Lage wie `Node.token_hash` vor ADR-0008).
    """

    ip_address: Mapped[str | None] = mapped_column(String(45), default=None)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    heartbeat_timeout_s: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    """Nach dieser Zeit ohne Heartbeat gilt der Node als offline (Spec §37)."""

    token_hash: Mapped[str | None] = mapped_column(String(128), default=None)
    """Hash des Node-Tokens. Klartext wird nie gespeichert (Spec §58)."""

    mqtt_password_hash: Mapped[str | None] = mapped_column(String(200), default=None)
    """Derselbe Klartext, im Hash-Format des Brokers (WP-213, ADR-0028).

    **Kein zweites Geheimnis, ein zweites Derivat.** Der Node hat genau ein Token; der
    Broker prueft es mit seinem eigenen Verfahren (`$7$`, PBKDF2-SHA512), und das laesst
    sich aus `token_hash` nicht ableiten — darum steht es hier noch einmal, aus demselben
    Klartext im Moment der Erzeugung gerechnet.

    **`NULL` heisst: dieser Node hat kein eigenes Broker-Konto** und laeuft ueber das
    gemeinsame, bis sein Token erneuert wird. Ein Bestand, der beim Ausrollen verstummt,
    waere die Falle, die WP-038c1 schon einmal gestellt hat.

    Steht in keinem Log und in keinem Export."""

    fallback_profile: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Lokal zu fahrende Ausgänge bei Heartbeat-Verlust, z. B.
    `{"exhaust": 50, "circulation": 50, "irrigation": "disabled"}` (Spec §36)."""

    # ── Inbetriebnahme am Kabel (WP-166b2) ──────────────────────────────────────────

    mac_address: Mapped[str | None] = mapped_column(String(17), default=None)
    """Die MAC des Boards, kleingeschrieben mit Doppelpunkten.

    **Die einzige Kennung, die vor der Einrichtung feststeht.** Sie steht im Chip, `esptool`
    liest sie ohne Zutun des Benutzers, und die Firmware nennt sie nach dem Start in ihrem
    Banner (WP-166a). Damit lässt sich ein Node vorab anlegen und nach dem Neustart
    **wiedererkennen** — bei mehreren angesteckten Boards ist das keine Selbstverständlichkeit.

    Eindeutig, denn zwei Node-Einträge für dasselbe Board wären zwei Wahrheiten über ein
    Gerät. `None` bei allem, was nicht über das Kabel eingerichtet wurde — die Spalte ist
    kein Pflichtfeld, sondern ein Ergebnis."""

    provisioned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    """Wann der Hub diesem Board zuletzt eine Konfiguration geschrieben hat.

    **Zusammen mit `last_seen_at` beantwortet das die Frage, die am Ende des Vorgangs
    zählt:** ist der Node angekommen? Gesetzt und `last_seen_at is None` heisst „beschrieben,
    aber noch nie gemeldet" — und genau das ist der Zustand, in dem ein Flash-Vorgang
    fehlschlägt, ohne dass es jemand merkt (WP-166, Akzeptanzkriterium 3)."""

    @property
    def commissioning(self) -> str:
        """`unknown`, `pending` oder `confirmed`.

        **Bestätigt wird aus Sicht des Hubs**, nicht weil die serielle Ausgabe es behauptet:
        `confirmed` heisst, dass sich der Node über MQTT gemeldet hat. Ein Vorgang, der nur
        auf der Konsole gut aussah, bleibt `pending` — und das ist die Auskunft, die den
        Benutzer davor bewahrt, ein Zelt zu schliessen und drei Tage später nachzusehen.
        """
        if self.last_seen_at is not None:
            return "confirmed"
        if self.provisioned_at is not None:
            return "pending"
        return "unknown"

    sensors: Mapped[list[Sensor]] = relationship(back_populates="node", lazy="noload")


class FirmwareRelease(Base, UUIDPrimaryKey, Timestamped):
    """Ein verfügbares Firmware-Release für einen Node-Typ (Spec §59, WP-039a).

    `target` ist `Node.kind` (z. B. `esp32`) und keine Kopplung an eine feste Liste — ein
    neuer Node-Typ (Spec §9: hardware-agnostisch) registriert seine eigenen Releases, ohne
    dass dieses Modul etwas davon wissen muss.

    Die Binärdatei liegt **in der Datenbank**, nicht im Dateisystem wie Bilder (ADR-0009).
    Das ist eine bewusst andere Entscheidung, keine Inkonsequenz: ADR-0009 wiegt die
    Bildablage gegen 4-9 GB je Grow ab, das mit Abstand größte Datum der Installation.
    Ein Firmware-Release ist unter 1 MB (gemessen: der WP-027b-Build liegt bei 780 KB) und
    ändert sich selten — der Aufwand einer zweiten Ablage mit Waisen-/Konsistenzprüfung
    (wie bei Bildern) wäre hier größer als der Nutzen.
    """

    __tablename__ = "firmware_release"
    __table_args__ = (
        UniqueConstraint("target", "version", name="uq_firmware_release_target_version"),
        Index("ix_firmware_release_target", "target"),
    )

    target: Mapped[str] = mapped_column(String(40), nullable=False)
    version: Mapped[str] = mapped_column(String(40), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, default=None)

    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    """Nur informativ (Anzeige) — der Speicherort hängt nie von ihr ab."""

    binary: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    """SHA-256 **am tatsächlichen Inhalt** berechnet, nicht vom Absender behauptet — ein
    Node, der später darüber verifiziert (WP-039b/WP-038d), muss sich auf einen Wert
    verlassen können, den niemand einfach mitschicken konnte."""

    signature: Mapped[str] = mapped_column(Text, nullable=False)
    """ECDSA-Signatur (P-256, DER, hex) über `checksum_sha256` — nicht über die
    Binärdatei selbst noch einmal (WP-039b, ADR-0018). Ein Node prüft diese Signatur
    **vor** jedem Download; ohne einen konfigurierten Signierschlüssel entsteht kein
    Release (siehe `core/firmware_signing.py`)."""

    # ── Factory-Image (WP-166b1) ────────────────────────────────────────────────────
    #
    # **Ein zweites Bild derselben Version, für einen anderen Weg.** `binary` oben ist das
    # Anwendungs-Image, das ein laufender Node per OTA lädt; es setzt voraus, dass auf dem
    # Board schon ein Bootloader und eine Partitionstabelle liegen. Ein fabrikneuer ESP32
    # hat beides nicht — dort wird ab Offset 0 geschrieben, und dafür braucht es
    # Bootloader, Partitionstabelle, `boot_app0` und Anwendung in einer Datei.
    #
    # **Optional, und das ist Absicht.** Ein Release ohne Factory-Image ist ein gültiges
    # Update-Release; es taugt nur nicht zur Erstinbetriebnahme. Das Feld zur Pflicht zu
    # machen hiesse, jedes bestehende Release ungültig zu erklären.

    factory_binary: Mapped[bytes | None] = mapped_column(LargeBinary, default=None)
    factory_size_bytes: Mapped[int | None] = mapped_column(Integer, default=None)
    """Auch die Antwort auf „gibt es eins?" — siehe `has_factory_image`."""
    factory_checksum_sha256: Mapped[str | None] = mapped_column(String(64), default=None)
    """SHA-256 am tatsächlichen Inhalt, wie bei `checksum_sha256`.

    **Keine Signatur.** Beim OTA-Weg trägt sie die ganze Sicherheit: der Node lädt über ein
    Netz, dem er nicht traut, und prüft selbst. Das Factory-Image schreibt der Hub über ein
    Kabel, das eine Handbreit lang ist — dazwischen liegt niemand, der etwas austauschen
    könnte. Eine Signatur hier wäre eine Zeremonie, die nichts absichert, und sie zu prüfen
    kann das Ziel gar nicht: ein leerer ESP32 hat noch keine Firmware, die etwas prüft."""

    @property
    def has_factory_image(self) -> bool:
        """Ob dieses Release zur Erstinbetriebnahme taugt.

        **Gefragt wird die Grösse, nicht die Binärdatei.** `factory_binary` ist ein Blob von
        rund einem Megabyte; ihn nur anzufassen, um „ist er da?" zu beantworten, zöge ihn
        für jedes Release der Liste aus der Datenbank. Genau deshalb lädt
        `GET /firmware/releases` beide Blobs gar nicht erst (`defer`, siehe
        `api/v1/firmware.py`) — und diese Eigenschaft muss ohne sie auskommen.
        """
        return self.factory_size_bytes is not None


class ControlMode(enum.StrEnum):
    """Steuerungsart eines Geräts (Spec §8)."""

    ON_OFF = "on_off"
    PERCENT = "percent"
    PWM = "pwm"
    ANALOG_0_10V = "analog_0_10v"
    COMMAND = "command"


class DeviceRole(enum.StrEnum):
    """Wofür ein Gerät im Rezept zuständig ist (WP-083, Spec §12).

    **Der Unterschied zu `Device.type` ist der ganze Zweck dieser Klasse.** `type` ist
    freier Text und beschreibt, *was das Gerät ist* — die Liste in Spec §8 ist ein
    Beispiel, und Plugins bringen eigene Arten mit. `role` sagt, *was es im Regelkreis
    tut*, und daraus leitet die Regelsynthese (WP-084) die **Wirkrichtung** ab: hebt
    dieses Gerät die Temperatur oder senkt es sie?

    Darum ist die Liste **geschlossen**. Bei freiem Text stünden „Abluft", „abluft" und
    `exhaust-main` als drei Rollen nebeneinander, und die Anlage müsste raten, welche
    davon kühlt. Eine Anlage, die beim Raten danebenliegt, heizt.

    Ein Gerät hat höchstens eine Rolle; eine Rolle darf mehrere Geräte haben (zwei
    Umluftventilatoren). Ohne Rolle ist ein Gerät für den AI-Modus unsichtbar — es wird
    beim Einschalten gemeldet, nicht stillschweigend übergangen.
    """

    EXHAUST = "exhaust"
    """Abluft. Senkt Temperatur **und** Feuchte — die Rolle, wegen der es die
    Prioritätenliste im Template gibt."""

    INTAKE = "intake"
    CIRCULATION = "circulation"
    """Umluft im Zelt. Wirkt nicht auf einen Messwert, sondern auf die Grenzschicht am
    Blatt — läuft deshalb dauerhaft und wird nicht geregelt."""

    HEATER = "heater"
    COOLER = "cooler"
    HUMIDIFIER = "humidifier"
    DEHUMIDIFIER = "dehumidifier"
    LIGHT = "light"
    """Folgt dem Lichtplan der Phase, nicht einem Messwert."""

    PUMP = "pump"
    """**Im ersten Wurf des AI-Modus nicht geregelt** (Entwurf §6.4). Solange WP-079
    offen ist, schaltet die Höchstlaufzeit eine laufende Pumpe nicht ab."""

    CO2 = "co2"
    """**Im ersten Wurf nicht geregelt.** CO2-Zielwerte werden überwacht, nicht dosiert;
    ohne Messung dosieren ist bei CO2 eine Personengefahr."""


DEFAULT_MIN_SWITCH_INTERVAL_S: dict[DeviceRole, int] = {DeviceRole.HUMIDIFIER: 600}
"""Mindestschaltzeit, die ein **neues** Ein/Aus-Gerät dieser Rolle bekommt, wenn die Anlage
keine angibt (WP-444). Ein Luftbefeuchter ohne sie taktete im Rhythmus des Regelzyklus
(alle ~5 min an/aus). Nur eine Vorgabe: je Gerät änderbar, `0` schaltet sie ab.

Ein Luftbefeuchter bekommt sie in **jedem** Steuerungsmodus (WP-539): im Prozent-Modus wechselte
er an einem AC-Infinity-Port über 4.000-mal zwischen 0 und Stufe 1."""


class Device(Base, SlugPrimaryKey, Timestamped, HasMetadata):
    """Ein steuerbares Gerät (Spec §8, §10).

    Die ID ist sprechend — `exhaust-main` aus dem Beispiel in Spec §10. Wie das
    Gerät technisch erreicht wird, steht ausschliesslich in `driver_type` und
    `driver_config`; die Automationslogik kennt nur Capabilities und Limits
    (ADR-0003).
    """

    __tablename__ = "device"
    __table_args__ = (
        CheckConstraint("min_output >= 0 AND max_output <= 100", name="output_within_percent"),
        CheckConstraint("min_output <= max_output", name="output_range_ordered"),
        CheckConstraint("min_switch_interval_s >= 0", name="switch_interval_non_negative"),
        Index("ix_device_grow_type", "grow_id", "type"),
    )

    grow_id: Mapped[str | None] = mapped_column(
        ForeignKey("grow.id", ondelete="CASCADE"), default=None, index=True
    )
    zone_id: Mapped[str | None] = mapped_column(
        ForeignKey("zone.id", ondelete="SET NULL"), default=None, index=True
    )
    node_id: Mapped[str | None] = mapped_column(
        ForeignKey("node.id", ondelete="SET NULL"), default=None, index=True
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    type: Mapped[str] = mapped_column(String(48), nullable=False)
    """Geräteart als Text, z. B. `exhaust`, `light`, `humidifier`. Kein Enum: die
    Liste in Spec §8 ist ein Beispiel, und Plugins bringen eigene Arten mit."""

    role: Mapped[DeviceRole | None] = mapped_column(
        Enum(DeviceRole, name="device_role"), default=None, index=True
    )
    """Rolle im Regelkreis — **geschlossene** Liste, anders als `type` (siehe
    `DeviceRole`). Ohne Rolle ist das Gerät für den AI-Modus unsichtbar."""

    excluded_from_automation: Mapped[bool] = mapped_column(default=False, nullable=False)
    """Ausdrücklich „nicht für Klima-Automatik verwenden" (WP-376a,
    `docs/product/REGELBETRIEB_UX_KONZEPT.md` Abschnitt 6).

    **Der Unterschied zu `role is None` ist der ganze Zweck dieses Felds.** Ohne Rolle und
    ohne diese Markierung heisst „noch nicht entschieden" — die Oberfläche muss fragen.
    Gesetzt heisst „bewusst nicht verwendet" — dieselbe Frage wurde schon einmal gestellt
    und beantwortet, und ein Reload darf sie nicht wieder aufwerfen (kein Client-State,
    Konzept Abschnitt 6: „kein rein optisches Wegklicken").

    **Schliesst sich mit `role` gesetzt aus, absichtlich als Fehler und nicht als
    Vorrang.** Eine Rolle zu vergeben ändert Steuerungsverhalten; sie gleichzeitig als
    ausgeschlossen zu markieren wäre ein Widerspruch, den niemand ausdrücklich wollte.
    `api/v1/devices.py` weist die Kombination mit 422 zurück, statt still eine der beiden
    Angaben zu bevorzugen — eine stillschweigende Vorrangregel hätte hier genau die Art
    Automatik-Entscheidung getroffen, die laut Konzept nur nach ausdrücklicher Bestätigung
    fallen darf."""

    enabled: Mapped[bool] = mapped_column(default=True, nullable=False)

    driver_type: Mapped[str] = mapped_column(String(48), nullable=False)
    """Treiberkennung, z. B. `mqtt`, `shelly`, `simulation` (Spec §9)."""

    driver_config: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Treiberspezifisch, z. B. `{"node": "node-01", "channel": 2}` (Spec §10)."""

    control_mode: Mapped[ControlMode] = mapped_column(
        Enum(ControlMode, name="control_mode"), default=ControlMode.ON_OFF, nullable=False
    )
    capabilities: Mapped[JsonDict] = mapped_column(JSONB, default=dict, nullable=False)
    """Vom Treiber gemeldete Fähigkeiten (Spec §9)."""

    # ── Grenzen (Spec §10, §35) ────────────────────────────────────────────────
    min_output: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_output: Mapped[float] = mapped_column(Float, default=100.0, nullable=False)
    """Harte Gerätegrenzen. Die Safety Policy Engine clippt hierauf (Spec §34)."""

    min_switch_interval_s: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    """Mindestzeit zwischen Schaltvorgängen — schützt Relais und Kompressoren
    (Spec §35)."""

    max_runtime_s: Mapped[int | None] = mapped_column(Integer, default=None)
    """Maximale Laufzeit in einem Zug, vor allem für Pumpen (Spec §35)."""

    rated_power_w: Mapped[float | None] = mapped_column(Float, default=None)
    """Nennleistung. Fallback für die Energierechnung, wenn das Gerät nicht messen
    kann (Spec §39)."""

    description: Mapped[str | None] = mapped_column(Text, default=None)

    grow: Mapped[Grow | None] = relationship(back_populates="devices")
    zone: Mapped[Zone | None] = relationship(lazy="joined")
    node: Mapped[Node | None] = relationship(lazy="joined")
    state: Mapped[DeviceState | None] = relationship(
        back_populates="device", cascade="all, delete-orphan", uselist=False, lazy="joined"
    )

    def clamp(self, output: float) -> float:
        """Begrenzt einen Ausgangswert auf die Gerätegrenzen."""
        return min(self.max_output, max(self.min_output, output))

    @property
    def is_dimmable(self) -> bool:
        return self.control_mode is not ControlMode.ON_OFF


class DeviceHealthStatus(enum.StrEnum):
    OK = "ok"
    DEGRADED = "degraded"
    UNREACHABLE = "unreachable"
    FAILED = "failed"


class DeviceState(Base, Timestamped):
    """Aktueller Zustand eines Geräts.

    Genau eine Zeile pro Gerät. Der Verlauf steht in `device_output` (für Charts)
    und im Audit Log (für die Begründung) — hier steht nur das Jetzt, damit
    Dashboard und Rule Engine ohne Zeitreihenabfrage arbeiten können.
    """

    __tablename__ = "device_state"

    device_id: Mapped[str] = mapped_column(
        ForeignKey("device.id", ondelete="CASCADE"), primary_key=True
    )
    power: Mapped[bool] = mapped_column(default=False, nullable=False)
    output: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    """Ausgang in Prozent. Bei ON/OFF-Geräten 0 oder 100."""

    health: Mapped[DeviceHealthStatus] = mapped_column(
        Enum(DeviceHealthStatus, name="device_health"),
        default=DeviceHealthStatus.OK,
        nullable=False,
    )
    health_detail: Mapped[str | None] = mapped_column(Text, default=None)

    power_w: Mapped[float | None] = mapped_column(Float, default=None)
    changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    """Letzte tatsächliche Änderung. Grundlage für `min_switch_interval_s`."""

    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    source: Mapped[str | None] = mapped_column(String(48), default=None)
    """Wer die letzte Änderung ausgelöst hat: `user`, `automation`, `ai`, `system`
    (Spec §56)."""

    device: Mapped[Device] = relationship(back_populates="state")


class DeviceOutput(Base):
    """Zeitreihe der Geräteausgänge.

    Charts legen Geräteausgänge über die Messwerte (Spec §24), und die
    Energierechnung (§39) braucht Leistung über Zeit. Wird in der Migration zur
    Hypertable.
    """

    __tablename__ = "device_output"
    __table_args__ = (
        PrimaryKeyConstraint("time", "device_id", name="pk_device_output"),
        Index("ix_device_output_grow_time", "grow_id", "time"),
    )

    time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    device_id: Mapped[str] = mapped_column(String(64), nullable=False)
    """**Bewusst ohne Fremdschlüssel** (WP-446): die Historie überlebt das Löschen des Geräts.
    Ein `ON DELETE CASCADE` liess die Stromkosten sinken, sobald jemand ein Gerät löschte."""
    grow_id: Mapped[str | None] = mapped_column(String(64), default=None)
    power: Mapped[bool] = mapped_column(default=False, nullable=False)
    output: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    power_w: Mapped[float | None] = mapped_column(Float, default=None)
    energy_wh: Mapped[float | None] = mapped_column(Float, default=None)
    """Energie seit dem letzten Datenpunkt. Vorberechnet, damit Tagessummen eine
    einfache Aggregation sind."""

    on_seconds: Mapped[float | None] = mapped_column(Float, default=None)
    """Wie lange das Gerät im abgelaufenen Intervall lief.

    Dieselbe Rechnung wie `energy_wh` und aus derselben Quelle: der vorige Punkt sagt, ob
    das Gerät lief, dieser Punkt schliesst das Intervall ab.

    **Nicht aus der Zahl der Stichproben rechnen.** Geschrieben wird nicht nur im festen
    Abstand, sondern auch bei jeder Änderung — eine Lichtrampe erzeugt viele Punkte. Der
    erste Versuch ergab am laufenden Stack 15,83 Betriebsstunden an einem Tag, der erst
    13,4 Stunden alt war.
    """

    energy_estimated: Mapped[bool] = mapped_column(default=False, nullable=False)
    """Ob `energy_wh` aus der **Nennleistung geschätzt** ist statt aus einer Messung.

    Bezieht sich ausdrücklich auf `energy_wh`, also auf die Leistung, die **seit dem
    vorigen Punkt** anlag — daraus wird die Energie gerechnet.

    Ohne diese Angabe vermischt „Total 1.93 kWh" (Spec §39) Messung und Schätzung.
    30 EUR gemessen und 30 EUR geschätzt sind nicht dieselbe Aussage, und eine
    Kostenrechnung, die das nicht sagt, ist eine Behauptung.
    """
