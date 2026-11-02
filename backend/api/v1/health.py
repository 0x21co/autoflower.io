"""Health- und Info-Endpunkte.

Grundsatz: `status` ist `ok`, solange die **Kernfunktion** läuft. Optionale
Komponenten — Cloud, AI-Provider, MQTT — führen nie zu `down` (Local First, Spec §2).
Nur die Datenbank ist unverzichtbar.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from api.context import VERSION, AppContext
from api.deps import ContextDep
from media.storage import build_store
from media.timelapse import ffmpeg_available

router = APIRouter(tags=["system"])

ComponentStatus = Literal["ok", "degraded", "down", "not_configured"]


class ComponentHealth(BaseModel):
    status: ComponentStatus
    detail: str | None = None


class HealthResponse(BaseModel):
    """Antwort von `/health`."""

    status: Literal["ok", "degraded", "down"]
    version: str
    build: str | None = None
    """Kurzer Git-Hash des laufenden Stands (`MOTHERPLANT_BUILD`), nur zur Anzeige."""
    mode: str
    uptime_seconds: float = Field(ge=0)
    components: dict[str, ComponentHealth]

    require_node_token: bool
    """Ob Nodes ein Token vorlegen müssen (ADR-0008).

    Steht hier, weil der gefährlichste Fall nicht eine offene Anlage ist, sondern eine,
    die man für geschlossen hält. Ablesbar ohne Zugriff auf die Konfiguration.
    """

    require_auth: bool
    """Ob die API eine Anmeldung verlangt (§57, ADR-0013).

    Aus demselben Grund hier wie `require_node_token`: eine Anlage, die man für geschlossen
    hält, ist gefährlicher als eine, von der man weiss, dass sie offen ist.
    """

    node_transport: str
    """Worüber ein neu eingerichteter Node sendet — `MQTT` oder `API` (WP-211).

    Steht hier, weil man es sonst nirgends sieht: der Wert wirkt erst beim **nächsten**
    Einrichten, und ein Betreiber, der ihn umgestellt hat und es vergisst, wundert sich
    über einen Node, der den alten Weg benutzt.
    """

    session_idle_days: int
    """Nach wie vielen Tagen ohne Benutzung eine Sitzung endet (WP-202). `0` = kein
    Leerlauf-Ablauf, dann gilt nur die absolute Hoechstdauer aus ADR-0013."""

    public_instance: bool
    """Ob diese Anlage öffentlich erreichbar ist (ADR-0025).

    Der Wert **kann** hier nicht `true` sein, während eine der beiden Zeilen darüber
    `false` ist — dann wäre die Anlage gar nicht gestartet (`Settings`). Er steht trotzdem
    hier, und zwar für den umgekehrten Fall: eine Anlage, die im Internet steht und diesen
    Schalter **nicht** gesetzt hat. Den sieht man sonst nirgends.
    """


def _backup_health(context: AppContext) -> ComponentHealth:
    """Alter des letzten Backups (Spec §65, WP-037b).

    **Der wichtigste Eintrag dieser Liste**, und der Grund, warum es ihn gibt: ein
    Backup-Zeitplan, der still ausgefallen ist, sieht genau wie einer aus, der läuft. Die
    Anlage merkt nichts, der Betreiber merkt nichts — bis er ein Backup braucht.

    Älter als **zweimal** das Intervall heisst `degraded`: einmal daneben kann ein
    Neustart zur falschen Minute sein, zweimal ist ein Ausfall.
    """
    scheduler = context.backups
    if not scheduler.enabled:
        return ComponentHealth(
            status="not_configured", detail="abgeschaltet (MOTHERPLANT_BACKUP_ENABLED=false)"
        )

    age = scheduler.age(context.clock.now())
    hours = scheduler.interval.total_seconds() / 3600
    if age is None:
        return ComponentHealth(
            status="degraded",
            detail=(f"noch kein Backup in {scheduler.directory} — geplant alle {hours:g} h"),
        )

    age_h = age.total_seconds() / 3600
    detail = f"letztes Backup vor {age_h:.1f} h, geplant alle {hours:g} h"
    # **Wie das Backup geschützt ist, steht immer dabei** (§65, WP-037c1). „Es gibt ein
    # Backup" ohne diese Angabe lässt offen, ob dort Klartext liegt — und es liegen
    # Passwort-Hashes darin (WP-031a).
    detail += f" · {scheduler.encryption.describe}"
    last = scheduler.last_outcome
    # **Das entfernte Ziel steht ebenso immer dabei** (WP-037c2) — sonst sieht ein
    # ausgebliebener Upload (Monatsobergrenze, Netzwerkfehler) wie ein normales, nur
    # lokales Backup aus, und genau das ist es nicht.
    if last is not None and last.offsite is not None:
        detail += f" · {last.offsite}"
    if last is not None and last.error:
        # Ein Fehler des letzten Laufs bleibt sichtbar, auch wenn ein älteres Backup da
        # ist: „es gibt ein Backup" und „das Sichern funktioniert" sind zwei Aussagen.
        return ComponentHealth(status="degraded", detail=f"{detail} · letzter Lauf: {last.error}")
    if age > scheduler.interval * 2:
        return ComponentHealth(status="degraded", detail=f"{detail} — überfällig")
    return ComponentHealth(status="ok", detail=detail)


def _camera_health(context: AppContext) -> ComponentHealth:
    """Kameratreiber und Videoexport (Spec §26, ADR-0010).

    Der Videoexport steht hier, weil er von etwas abhängt, das nicht im Image liegt:
    ffmpeg. Ohne diese Zeile merkt man es erst, wenn jemand ein Video haben will — und
    dann sieht es wie ein Fehler aus, statt wie eine Entscheidung.
    """
    types = context.cameras.available()
    export = "Videoexport möglich" if ffmpeg_available() else "kein ffmpeg, kein Videoexport"
    if not types:
        return ComponentHealth(status="not_configured", detail=f"kein Kameratreiber · {export}")
    detail = f"{len(types)} Treiber ({', '.join(types)}) · {export}"
    if context.cameras.errors():
        # Ein Treiber, der sich nicht laden liess, ist der wahrscheinlichste Grund dafür,
        # dass eine Kamera fehlt. Ihn zu verschweigen macht die Suche unmöglich.
        detail += f" · {len(context.cameras.errors())} nicht geladen"
        return ComponentHealth(status="degraded", detail=detail)
    return ComponentHealth(status="ok", detail=detail)


async def _broker_konten(context: AppContext) -> str | None:
    """Wie viele Nodes ein **eigenes** Broker-Konto haben (WP-213, ADR-0028).

    **Ein Zustand, der gezählt wird, ist kein vergessener Zustand.** Der Schutz aus WP-213
    ist erst vollständig, wenn kein Node mehr das gemeinsame Konto benutzt — und das
    gemeinsame Konto bleibt absichtlich offen, weil die Brücke im Backend es braucht und
    ein Node, der noch damit läuft, sonst beim Ausrollen verstummt (erst verteilen, dann
    umstellen). Genau darum gehört die Zahl an eine Stelle, an die jemand hinsieht.

    **Gezählt werden nur Nodes, die überhaupt einmal ein Token bekommen haben**
    (`token_hash IS NOT NULL`). Ein Node ohne Token hat sich nie bei der Anlage
    ausgewiesen — über MQTT so wenig wie über HTTPS — und kann darum kein "noch am
    gemeinsamen Konto" sein. Gefunden am 2026-09-08 an `node-01`: ein reiner
    Simulations-Node für zwei Aktoren (`driver_type=simulation`), der nie ein Token
    bekommen hat und trotzdem in "alle" mitzählte — die Meldung sagte "3 von 4" und
    hätte "2 von 3" sagen müssen, weil dieser eine Node so oder so nie MQTT spricht.

    **Und Camera-Edge-Nodes zählen ebenfalls nicht mit** (`Node.kind != EDGE_KIND`).
    Derselbe Fund, andere Ursache: `edge/camera-node` spricht ausschließlich HTTPS mit
    seinem eigenen Node-Token (`token_file`) — es gibt in seiner Konfiguration kein
    `mqtt.user`/`mqtt.password`. Ein Camera-Edge-Node **hat** damit sein eigenes,
    isoliertes Zugangsmittel, nur eben nicht über MQTT, und kann strukturell nie ein
    Broker-Konto bekommen. Gefunden am 2026-09-08 an `edge-zelt-01`.
    """
    if context.settings.mqtt_auth_dir is None:
        return None

    from sqlalchemy import func, select

    from api.v1.edge_cameras import EDGE_KIND
    from devices.models import Node

    async with context.database.session_factory() as session:
        angemeldet = (
            select(Node).where(Node.token_hash.isnot(None)).where(Node.kind != EDGE_KIND).subquery()
        )
        eigene = await session.scalar(
            select(func.count())
            .select_from(angemeldet)
            .where(angemeldet.c.mqtt_password_hash.isnot(None))
        )
        alle = await session.scalar(select(func.count()).select_from(angemeldet))
    eigene = eigene or 0
    alle = alle or 0
    if alle == 0:
        return "Zugangsdaten je Node aktiv, noch kein Node angemeldet"
    if eigene == alle:
        return f"alle {alle} Nodes mit eigenem Broker-Konto"
    return (
        f"{eigene} von {alle} Nodes mit eigenem Broker-Konto — "
        f"{alle - eigene} laufen noch ueber das gemeinsame (Token neu erzeugen)"
    )


async def _mqtt_health(context: AppContext) -> ComponentHealth:
    if not context.settings.mqtt_enabled:
        return ComponentHealth(
            status="not_configured", detail="abgeschaltet (MOTHERPLANT_MQTT_ENABLED=false)"
        )
    if not context.mqtt.connected:
        return ComponentHealth(
            status="degraded",
            detail=f"nicht verbunden: {context.mqtt.last_error or 'Verbindungsaufbau'}",
        )
    messages = context.mqtt.statistics
    bridge = context.telemetry.statistics
    detail = (
        f"verbunden, {messages['received']} Nachrichten, " f"{bridge.written} Messwerte gespeichert"
    )
    if context.settings.mqtt_tls_ca_file is not None:
        detail += " · TLS"
        if context.settings.mqtt_tls_insecure:
            detail += " ohne Hostnamenprüfung (MOTHERPLANT_MQTT_TLS_INSECURE)"
    konten = await _broker_konten(context)
    if konten is not None:
        detail += f" · {konten}"
    if context.settings.mqtt_username:
        # **Was hier steht und was nicht.** Dass der Hub sich anmeldet, heisst nicht, dass der
        # Broker anonyme Verbindungen ablehnt — das steht in dessen Konfiguration, und die
        # kennt der Hub nicht. Die Compose-Datei verdrahtet beide an dieselbe Variable, damit
        # sie nicht auseinanderlaufen; wer den Broker anders betreibt, muss selbst nachsehen.
        detail += f" · Hub meldet sich als '{context.settings.mqtt_username}' an"
        if context.settings.mqtt_tls_ca_file is None:
            # **Zugangsdaten ohne TLS gehen im Klartext über das Netz.** Wer sie einträgt,
            # hält die Verbindung für geschützt; sie ist es gegen ein fremdes Gerät, das sie
            # nicht kennt, aber nicht gegen jemanden, der mitliest (WP-038c1).
            detail += (
                " · ohne TLS: die Zugangsdaten gehen im Klartext über das Netz "
                "(scripts/certs.sh, dann MOTHERPLANT_MQTT_TLS_CA_FILE und Port 8883)"
            )
    elif context.settings.require_node_token:
        # Der Widerspruch, vor dem ADR-0008 ausdrücklich warnt: `require_node_token`
        # schützt den HTTP-Ingest, MQTT bleibt offen (`allow_anonymous true`). Wer
        # `require_node_token: true` liest, hält die Anlage sonst für geschlossen —
        # und das ist gefährlicher als eine Anlage, von der man weiss, dass sie offen
        # ist. Seit WP-038b gibt es Zugangsdaten: `MQTT_PASSWORD` setzen.
        detail += (
            " · Achtung: MQTT ist anonym erreichbar, Messwerte über MQTT sind "
            "nicht durch ein Node-Token geschützt (ADR-0008) — MQTT_PASSWORD setzen"
        )
    if bridge.unresolved:
        # Nicht zugeordnete Messwerte sind ein Konfigurationsfehler, kein Ausfall —
        # aber sie müssen sichtbar sein, nicht in einem Zähler verschwinden.
        detail += f", {bridge.unresolved} ohne passenden Sensor"
        return ComponentHealth(status="degraded", detail=detail)
    return ComponentHealth(status="ok", detail=detail)


def _driver_health(context: AppContext) -> ComponentHealth:
    count = len(context.drivers)
    errors = context.drivers.errors()
    if errors:
        # Ein fehlgeschlagener Treiber ist eine Einschränkung, kein Ausfall: der Grow
        # läuft mit den übrigen weiter (Spec §60).
        return ComponentHealth(
            status="degraded",
            detail=f"{count} geladen, {len(errors)} fehlgeschlagen: {errors[0].source}",
        )
    return ComponentHealth(
        status="ok", detail=f"{count} geladen: {', '.join(context.drivers.available())}"
    )


def _device_health(context: AppContext) -> ComponentHealth:
    summary = context.devices.summary()
    if summary["total"] == 0:
        return ComponentHealth(status="not_configured", detail="kein Gerät registriert")
    detail = f"{summary['usable']}/{summary['enabled']} nutzbar, " f"{summary['total']} registriert"
    if summary["failed"]:
        # Ein Gerät mit fehlerhafter Konfiguration ist eine Einschränkung, kein
        # Ausfall des Hubs — aber es muss sichtbar sein.
        return ComponentHealth(
            status="degraded", detail=f"{detail}, {summary['failed']} ohne Treiber"
        )
    if summary["usable"] < summary["enabled"]:
        return ComponentHealth(status="degraded", detail=detail)
    return ComponentHealth(status="ok", detail=detail)


async def _alert_health(context: AppContext) -> ComponentHealth:
    """Offene Alerts (Spec §38).

    Ein offener CRITICAL-Alert macht `/health` **degraded**, nicht `down`: der Hub
    arbeitet, aber der Grow hat ein Problem — und genau das soll man an einer Stelle
    sehen.
    """
    from sqlalchemy import func, select

    from automation.models import Alert, Severity

    async with context.database.session_factory() as session:
        critical = await session.scalar(
            select(func.count())
            .select_from(Alert)
            .where(Alert.resolved_at.is_(None), Alert.severity == Severity.CRITICAL)
        )
        warnings = await session.scalar(
            select(func.count())
            .select_from(Alert)
            .where(Alert.resolved_at.is_(None), Alert.severity == Severity.WARNING)
        )
    if critical:
        return ComponentHealth(status="degraded", detail=f"{critical} kritische Alerts offen")
    if warnings:
        return ComponentHealth(status="degraded", detail=f"{warnings} Warnungen offen")
    return ComponentHealth(status="ok", detail="keine offenen Alerts")


def _simulator_health(context: AppContext) -> ComponentHealth:
    if not context.settings.is_simulation:
        return ComponentHealth(status="not_configured", detail="im Betriebsmodus nicht aktiv")
    return ComponentHealth(status="ok", detail=f"Zeitraffer x{context.settings.simulation_speed:g}")


GIGABYTE = 1024**3


def _media_health(context: AppContext) -> ComponentHealth:
    """Platzbedarf der Bildablage (§26, ADR-0009, WP-044).

    **Damit die Platte nicht still vollläuft.** Die Aufbewahrungsfrist ist vorgegeben aus —
    aus gutem Grund: ein geratener Vorgabewert löscht Daten, die niemand freigegeben hat. Der
    Preis dieser Vorsicht ist, dass jemand es merken muss, und dafür ist diese Zeile da.

    Die Meldung nennt **beides**: wie viel belegt ist und ob eine Frist gesetzt ist. „4,2 GB"
    allein sagt nicht, ob das ein Problem wird.

    **Ziel gerade nicht erreichbar** (WP-515: USB gewählt, Stick steckt nicht) meldet sich
    hier als eigener, klar benannter Zustand statt als 0 GB — 0 GB sähe aus wie „leer und
    gut", nicht wie „weiss es gerade nicht".
    """
    store, problem = build_store(context.settings, context.clock.now())
    if store is None:
        return ComponentHealth(status="degraded", detail=f"Bildablage nicht erreichbar: {problem}")
    used = store.used_bytes()
    keep_days = context.settings.image_retention_days
    frist = f"Aufbewahrung {keep_days} Tage" if keep_days > 0 else "keine Aufbewahrungsfrist"
    detail = f"{used / GIGABYTE:.2f} GB Bilder · {frist}"

    if used >= context.settings.media_warn_gb * GIGABYTE and keep_days <= 0:
        return ComponentHealth(
            status="degraded",
            detail=(
                f"{detail} — ohne Frist läuft das Volume voll, und der erste, der es merkt, "
                f"ist die Datenbank (MOTHERPLANT_IMAGE_RETENTION_DAYS)"
            ),
        )
    return ComponentHealth(status="ok", detail=detail)


@router.get("/health", response_model=HealthResponse, summary="Systemzustand")
async def health(context: ContextDep) -> HealthResponse:
    database_ok = await context.database.ping()
    components = {
        "database": ComponentHealth(
            status="ok" if database_ok else "down",
            detail=None if database_ok else "keine Verbindung",
        ),
        "mqtt": await _mqtt_health(context),
        "drivers": _driver_health(context),
        "devices": _device_health(context),
        "alerts": await _alert_health(context),
        "simulator": _simulator_health(context),
        "kameras": _camera_health(context),
        "backup": _backup_health(context),
        "bilder": _media_health(context),
    }
    return HealthResponse(
        status="ok" if database_ok else "down",
        version=VERSION,
        build=context.settings.build,
        mode=str(context.settings.mode),
        uptime_seconds=context.uptime_seconds,
        components=components,
        require_node_token=context.settings.require_node_token,
        require_auth=context.settings.require_auth,
        public_instance=context.settings.public_instance,
        node_transport=str(context.settings.node_transport),
        session_idle_days=context.settings.session_idle_days,
    )
