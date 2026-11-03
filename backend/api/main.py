"""Anwendungs-Einstiegspunkt.

Start: `uvicorn api.main:app` mit Quell-Wurzel `/app` (siehe ADR-0006).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

import core.registry  # noqa: F401 — muss vor dem ersten Query importiert sein
from api import mcp as mcp_endpoints
from api import oauth as oauth_endpoints
from api.auth_guard import AuthGuardMiddleware
from api.context import VERSION, AppContext, build_context
from api.middleware import AccessLogMiddleware, CorrelationIdMiddleware
from api.v1 import health as health_endpoints
from api.v1.router import api_router
from core import settings_store
from core.config import Settings, get_settings
from core.database import Database
from core.errors import AutoFlowerError
from core.logging import configure_logging, get_correlation_id, get_logger
from devices.mqtt_auth_store import schreibe_broker_dateien
from sensors.registry import apply as apply_sensor_types

log = get_logger(__name__)

# `core.registry` importiert alle ORM-Modelle. Ohne diesen Import scheitert die erste
# Abfrage, die eine Relationship über Paketgrenzen benutzt (etwa `Sensor.node`), mit
# "failed to locate a name". Der Fehler tritt erst zur Laufzeit auf und nur bei
# Endpunkten, deren Modelle nicht schon anderweitig importiert wurden — deshalb hier
# ausdrücklich und mit Test abgesichert (tests/test_health.py).

DESCRIPTION = """
AutoFlower — lokal betreibbares Grow Operating System.

Die Kernfunktion läuft ohne Cloud und ohne Internet. Jede automatische Änderung
wird begründet und protokolliert. Zwischen AI und Hardware liegt immer die
Safety Policy Engine.

Fachliche Referenz: `docs/SPEC.md` · Aktueller Stand: `docs/STATUS.md`
"""


HTTP_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    410: "gone",
    413: "payload_too_large",
    422: "validation_error",
    429: "too_many_requests",
    500: "internal_error",
    502: "driver_error",
    503: "device_unavailable",
}
"""Stabiler Bezeichner je HTTP-Status (Review P2-6).

Dieselben Zeichenketten wie in `core/errors.py`, damit ein Client nicht zwei Vokabulare
lernen muss, je nachdem welche Stelle im Backend den Fehler geworfen hat.
"""


def _http_code(status_code: int) -> str:
    return HTTP_CODES.get(status_code, f"http_{status_code}")


NODE_WATCHDOG_INTERVAL_S = 15.0
DEVICE_HEALTH_INTERVAL_S = 30.0
DEVICE_HEALTH_STARTUP_DELAYS_S = (3.0, 10.0)
"""Kurz nach dem Start wird der Gerätezustand **zusätzlich** geprüft, nicht erst nach 30 s.

Beim Laden der Geräte ist der MQTT-Client oft noch nicht verbunden; ein Shelly meldet dann
„MQTT nicht verbunden" und die Oberfläche zeigt für die ganze erste Periode „nicht erreichbar",
obwohl nichts ausgefallen ist (Benutzerfund nach mehreren Updates am selben Tag). Zwei frühe
Prüfungen holen den echten Zustand nach; die zweite fängt einen langsameren Broker ab."""
EFFECT_EVALUATION_INTERVAL_S = 60.0
ALERT_INTERVAL_S = 20.0

INSIGHT_INTERVAL_S = 600.0
"""Takt der Insight-Analyse (Spec §29, WP-020a).

Zehn Minuten: ein Insight beschreibt einen Zustand über Stunden, und jeder Lauf sieht eine
Woche Vorgeschichte an. Häufiger wäre Arbeit ohne neue Aussage.
"""


async def _alert_loop(context: AppContext) -> None:
    """Prüft die Grenzen zyklisch (Spec §38).

    Eigener Takt: Alarme brauchen nicht die Auflösung der Regelung, aber sie dürfen
    auch nicht auf den nächsten Automationslauf warten, wenn der gerade blockiert.
    """
    while True:
        await asyncio.sleep(ALERT_INTERVAL_S)
        try:
            from grow.deletion import retry_cleanup
            from media.storage import build_store

            now = context.clock.now()
            store, _ = build_store(context.settings, now)
            if store is not None:
                async with context.database.session_factory() as session:
                    await retry_cleanup(session, store)
            await _check_usb_storage(context, now)
            await context.alerts.evaluate_all()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Alarmpruefung fehlgeschlagen", extra={"error": str(error)})


async def _check_usb_storage(context: AppContext, now: datetime) -> None:
    """Warnt über die normalen Alarmkanäle, wenn der geteilte USB-Stick wenig Platz hat
    (WP-515, Benutzerauftrag: „soll über die normalen Alarmfunktionen gehen").

    **Nur, wenn der Host-Dienst überhaupt läuft** (`state.available`) — sonst gibt es auf
    diesem Gerät keine USB-Verwaltung (Cloud-Instanzen), und ein Nachsehen wäre eine leere
    Übung bei jedem Zyklus.
    """
    from core import usb_storage
    from core.usb_events import UsbStorageLow, UsbStorageRecovered

    state = usb_storage.status(context.settings.usb_agent_dir, now)
    if not state.available:
        return
    message = usb_storage.low_space_message(state, context.settings.usb_storage_min_free_gb)
    if message is not None:
        await context.events.publish(UsbStorageLow(occurred_at=now, detail=message))
    else:
        await context.events.publish(UsbStorageRecovered(occurred_at=now))


async def _insight_loop(context: AppContext) -> None:
    """Sucht zyklisch nach ungewöhnlichen Mustern (Spec §29, WP-020a).

    **Eigener, langsamer Takt.** Ein Insight beschreibt einen Zustand über Stunden, nicht
    über Sekunden; jeder Lauf sieht eine Woche Vorgeschichte an. Alle zehn Minuten ist so
    oft, dass niemand wartet, und so selten, dass die Suche nicht dauernd über
    Zehntausende Zeilen läuft.

    **Nur aktive Grows.** Ein abgeschlossener Grow erzeugt keine neuen Beobachtungen, und
    seine alten bleiben ohnehin stehen (§41).
    """
    from sqlalchemy import select

    from ai.forecasts import generate as generate_forecasts
    from ai.insights import analyse
    from ai.recommendations import (
        AUTOPILOT_MIN_LEVEL,
        autopilot,
        generate,
        record_shadow_autopilot,
        shadow_autopilot,
    )
    from grow.models import Grow, GrowStatus

    while True:
        await asyncio.sleep(INSIGHT_INTERVAL_S)
        try:
            async with context.database.session_factory() as session:
                grow_ids = list(
                    (
                        await session.scalars(
                            select(Grow.id).where(Grow.status == GrowStatus.ACTIVE)
                        )
                    ).all()
                )
                for grow_id in grow_ids:
                    now = context.clock.now()
                    await analyse(session, grow_id=grow_id, now=now)
                    # Prognosen (WP-243) lesen keine Insights und werden von keinen
                    # gelesen — die Reihenfolge zu Empfehlungen ist beliebig, sie läuft
                    # einfach im selben Zug mit statt in einer dritten eigenen Schleife.
                    await generate_forecasts(
                        session, grow_id=grow_id, now=now, zone=context.settings.zone
                    )
                    # **Danach, nicht daneben:** eine Empfehlung liest die Insights desselben
                    # Laufs (WP-023a). Zwei getrennte Schleifen würden bedeuten, dass ein
                    # Vorschlag mit bis zu zehn Minuten alten Befunden entsteht — und dass
                    # er einmal zu einem Befund entsteht, den derselbe Lauf gerade
                    # geschlossen hat. Level 0 und 1 erzeugen nichts; die Prüfung steckt in
                    # `generate`.
                    await generate(session, grow_id=grow_id, now=now, zone=context.settings.zone)
                    # **Der Autopilot läuft im selben Zug** (§3, Level 4 und 5): er führt
                    # nur aus, was gerade entstanden und noch gültig ist. Ein eigener Takt
                    # hiesse, dass er Aktionen von vor zehn Minuten schaltet — und genau das
                    # soll die Frist an der Aktion verhindern.
                    grow = await session.get(Grow, grow_id)
                    if grow is not None and grow.autonomy_level >= AUTOPILOT_MIN_LEVEL:
                        await autopilot(
                            session,
                            grow_id=grow_id,
                            gateway=context.gateway,
                            now=now,
                            level=grow.autonomy_level,
                            safety_limits=dict(grow.safety_limits),
                        )
                    elif grow is not None and grow.autonomy_level >= 1:
                        # **Schattenprotokoll (WP-494):** auf Stufe 1–3 schaltet die Anlage
                        # nichts selbst — hier wird nur, rein lesend, festgehalten, was eine
                        # weiter gefasste Automatik mit denselben Empfehlungen getan hätte.
                        shadow = await shadow_autopilot(
                            session,
                            grow_id=grow_id,
                            gateway=context.gateway,
                            now=now,
                            real_level=grow.autonomy_level,
                            safety_limits=dict(grow.safety_limits),
                        )
                        await record_shadow_autopilot(
                            session,
                            grow_id=grow_id,
                            now=now,
                            real_level=grow.autonomy_level,
                            results=shadow,
                        )
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Analyse fehlgeschlagen", extra={"fehler": str(error)})


RETENTION_INTERVAL_S = 6 * 3600.0
"""Takt der Bildaufbewahrung (Spec §26, WP-044).

Viermal am Tag. Öfter wäre sinnlos — es geht um Tage —, und seltener hiesse, dass eine frisch
gesetzte Frist bis zu einem Tag lang nichts tut und jemand sie für kaputt hält.
"""


class SchemaMissingError(RuntimeError):
    """Die Datenbank hat noch kein Schema.

    Ein eigener Fehler mit einem Satz statt eines Tracebacks: **die Migrationen laufen in
    diesem Projekt von Hand** (`alembic upgrade head`, siehe `docs/DEVELOPMENT.md`), und das
    ist Absicht — eine Anwendung, die im Betrieb selbst migriert, ändert das Schema in dem
    Moment, in dem am wenigsten jemand hinsieht.

    Der Preis ist, dass ein frischer Start ohne Migration scheitert. Er soll dann **sagen,
    was zu tun ist**. Vorher stand dort ein sechzig Zeilen langer Traceback mit
    „relation sensor_type does not exist" — gefunden beim Frischtest gegen eine leere
    Datenbank, und nur dort zu finden.
    """


def _warne_bei_utc(settings: Settings) -> None:
    """Warnt, wenn die Anlage in UTC rechnet, der Rechner aber woanders steht (WP-122).

    **Ein Fehler, den niemand am Code sieht, sondern nur an der Pflanze.** Genau das sagt
    der Docstring von `Settings.timezone` voraus — und genau das ist am 2026-09-03
    eingetreten: eine Nachtruhe „08:00 bis 16:00" galt als 08:00–16:00 **UTC**, also
    10:00–18:00 vor Ort. Die Kamera nahm zur scheinbar falschen Zeit auf, und es sah aus
    wie ein Fehler der Kamera.

    Die Anlage kann nicht wissen, was der Betreiber meint. Sie kann aber merken, dass ihre
    Zeitzone die Vorgabe ist, während der Rechner unter ihr in einer anderen läuft — und
    das ist fast immer ein Versehen, kein Entschluss.

    Nur eine Warnung, kein Abbruch: UTC ist eine gültige Wahl, und wer sie trifft, soll
    sie behalten dürfen.
    """
    if settings.timezone != "UTC":
        return
    try:
        host = Path("/etc/timezone").read_text(encoding="utf-8").strip()
    except OSError:
        return
    if not host or host == "UTC":
        return
    log.warning(
        "Die Anlage rechnet in UTC, der Rechner steht in einer anderen Zeitzone. "
        "Nachtruhe, Referenzstunde und Lichtplan gelten damit versetzt — "
        "MOTHERPLANT_TIMEZONE in der .env setzen.",
        extra={"anlage": settings.timezone, "rechner": host},
    )


async def _require_schema(context: AppContext) -> None:
    """Prüft, ob die Migrationen gelaufen sind."""
    from sqlalchemy import text

    async with context.database.session_factory() as session:
        found = await session.scalar(text("SELECT to_regclass('public.sensor_type')"))
    if found is not None:
        return
    raise SchemaMissingError(
        "Die Datenbank hat noch kein Schema. Zuerst die Migrationen einspielen:\n"
        "  docker compose -f docker/docker-compose.yml exec backend alembic upgrade head\n"
        "Danach der Seed (legt Sensor-Typen und einen Beispiel-Grow an):\n"
        "  docker compose -f docker/docker-compose.yml exec backend python -m core.seed"
    )


async def _retention_loop(context: AppContext) -> None:
    """Entfernt Bilder nach Ablauf der Aufbewahrungsfrist (§26, ADR-0009).

    **Tut nichts, solange keine Frist gesetzt ist** — und das ist die Vorgabe: ein geratener
    Vorgabewert löscht Daten, die niemand freigegeben hat. `GET /health` meldet dafür den
    Platzbedarf, damit die Platte nicht *still* vollläuft.
    """
    from media.retention import apply, plan
    from media.storage import build_store

    while True:
        await asyncio.sleep(RETENTION_INTERVAL_S)
        keep_days = context.settings.image_retention_days
        if keep_days <= 0:
            continue
        try:
            now = context.clock.now()
            # Frisch aufgelöst statt einmal beim Start gebaut (WP-515): das Ziel kann sich
            # zwischen zwei Läufen ändern (Oberfläche) oder der Stick zwischenzeitlich
            # fehlen — kein stilles Löschen am falschen Ort, sondern ein übersprungener Lauf.
            store, problem = build_store(context.settings, now)
            if store is None:
                log.info(
                    "Bildaufbewahrung übersprungen: Ziel nicht erreichbar", extra={"grund": problem}
                )
                continue
            async with context.database.session_factory() as session:
                found = await plan(
                    session,
                    keep_days=keep_days,
                    now=now,
                    zone=context.settings.zone,
                )
                await apply(session, store=store, found=found)
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Bildaufbewahrung fehlgeschlagen", extra={"fehler": str(error)})


async def _effect_loop(context: AppContext) -> None:
    """Trägt die Wirkung abgelaufener Aktionen nach (Spec §51).

    Eigener Task und nicht im Automationszyklus: die Bewertung braucht Messwerte, die
    erst nach dem Bewertungsfenster vorliegen — sie hat einen anderen Takt als die
    Regelung.
    """
    from ai.digital_twin import effect_expectation, learn_after_effects
    from automation.effects import EffectEvaluator

    evaluator = EffectEvaluator(
        session_factory=context.database.session_factory,
        clock=context.clock,
        expectation_provider=effect_expectation,
        learner=learn_after_effects,
    )
    from ai.recommendations import settle

    while True:
        await asyncio.sleep(EFFECT_EVALUATION_INTERVAL_S)
        try:
            await evaluator.evaluate_pending()
            # **Direkt danach, im selben Takt:** die Bewertung einer ausgeführten Empfehlung
            # (§55) hängt an genau der Wirkungsmessung, die eben gelaufen ist. Ein eigener
            # Takt hiesse, dass ein Ergebnis bis zu zehn Minuten länger auf sich warten
            # lässt, ohne dass es dafür einen Grund gäbe.
            async with context.database.session_factory() as session:
                await settle(session, now=context.clock.now())
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Wirkungsmessung fehlgeschlagen", extra={"fehler": str(error)})


SESSION_PRUNE_INTERVAL_S = 6 * 3600.0
"""Takt des Sitzungs-Aufräumens (ADR-0013, Review P1-6).

Viermal am Tag. Es geht um Zeilen, die seit bis zu 30 Tagen abgelaufen sind — häufiger
wäre Arbeit ohne Wirkung.
"""


async def _session_prune_loop(context: AppContext) -> None:
    """Entfernt abgelaufene Sitzungen (ADR-0013).

    **`prune_sessions` gab es seit WP-031a, gerufen hat es niemand** — nur die Testreihe
    (Review P1-6). Abgelaufene Sitzungen blieben damit für immer stehen. Solange `resolve`
    jede Zeile einzeln nachrechnete, war das ein Kostenfaktor bei jeder Anfrage; seit dem
    Punkt-Zugriff ist es „nur" noch eine Tabelle, die nie kleiner wird. Beides sind Gründe,
    sie wegzuräumen, und der zweite bleibt.
    """
    from auth.service import prune_sessions

    while True:
        await asyncio.sleep(SESSION_PRUNE_INTERVAL_S)
        try:
            async with context.database.session_factory() as session:
                removed = await prune_sessions(session, now=context.clock.now())
                await session.commit()
            if removed:
                log.info("Abgelaufene Sitzungen entfernt", extra={"anzahl": removed})
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Sitzungs-Aufraeumen fehlgeschlagen", extra={"fehler": str(error)})


async def _device_health_loop(context: AppContext) -> None:
    """Prüft periodisch alle Geräte (Spec §9, §36).

    Ein Fehler beendet die Schleife nicht — sonst fällt die Ausfallerkennung still
    aus, und genau darauf soll man sich verlassen können.
    """
    waited = 0.0
    for delay in DEVICE_HEALTH_STARTUP_DELAYS_S:
        await asyncio.sleep(max(0.0, delay - waited))
        waited = delay
        try:
            await context.devices.check_all()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Geraete-Health fehlgeschlagen", extra={"error": str(error)})

    while True:
        await asyncio.sleep(DEVICE_HEALTH_INTERVAL_S)
        try:
            await context.devices.check_all()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Geraete-Health fehlgeschlagen", extra={"error": str(error)})


async def _node_watchdog(context: AppContext) -> None:
    """Setzt Nodes ohne Heartbeat auf offline (Spec §37).

    Läuft als Hintergrundtask. Ein Fehler beendet ihn nicht — sonst fällt die
    Ausfallerkennung still aus, und genau darauf soll man sich verlassen können.
    """
    while True:
        await asyncio.sleep(NODE_WATCHDOG_INTERVAL_S)
        try:
            await context.telemetry.check_stale_nodes()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            log.exception("Node-Watchdog fehlgeschlagen", extra={"error": str(error)})


def create_app(settings: Settings | None = None, *, database: Database | None = None) -> FastAPI:
    """App-Factory. Tests bauen sich damit eine Instanz mit eigenen Settings.

    `database` reicht eine schon gebaute Datenbank durch — die Testreihe teilt sich eine
    Engine (WP-142), statt je Test eine neue aufzubauen.
    """
    settings = settings or get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)

    # Der Kontext wird eingerichtet, bevor die App gebaut wird: die Middleware braucht
    # dieselbe Uhr wie die Endpunkte, und Tests können ihn ersetzen.
    context = build_context(settings, database=database)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.context = context
        await _require_schema(context)
        _warne_bei_utc(settings)
        # **Sensor-Typen aus Plugins, bevor irgendetwas läuft** (§7, WP-033c): ein Sensor mit
        # einem Typ, den es noch nicht gibt, wird sonst beim ersten Messwert abgelehnt.
        async with context.database.session_factory() as session:
            applied = await apply_sensor_types(session, context.sensor_types)
            await session.commit()
            # **Einstellungen aus der Datenbank ueber die aus der Datei legen** (WP-118).
            # Die `.env` bleibt die Vorgabe; was ein Benutzer in der Oberflaeche geaendert
            # hat, gilt darueber. Frueh genug, dass jeder Anbieter, der danach gebaut
            # wird, schon den richtigen Wert sieht.
            #
            # **Ein Fehler hier darf den Start nicht verhindern** — das ist die Lehre aus
            # WP-101, und ich habe sie beim ersten Anlauf verletzt: fehlte die Tabelle
            # (Code neuer als Schema), brach `lifespan` ab, und ein FastAPI ohne Startup
            # beantwortet **jede** Anfrage mit 500 — auch `/health`, auch die Anmeldung.
            # Die Anlage stand, und in der Oberflaeche stand nur "500".
            #
            # Diese Werte sind Komfort, keine Voraussetzung: ohne sie gilt die `.env`,
            # also genau das, was vor diesem Paket galt. Etwas Optionales darf nie den
            # Start kosten.
            try:
                context.uebernimm_einstellungen(
                    settings_store.anwenden(settings, await settings_store.lade(session))
                )
            except Exception as error:  # noqa: BLE001
                log.warning(
                    "Gespeicherte Einstellungen nicht lesbar — es gilt die .env",
                    extra={"fehler": str(error)},
                )
                await session.rollback()
        for type_id, previous, offered in applied.conflicts:
            # Kein Abbruch: der Hub läuft. Aber sichtbar — der zweite Anbieter bekommt seinen
            # Typ nicht, und wenn seine Einheit eine andere ist, misst er ab jetzt in einer
            # fremden.
            log.warning(
                "Sensor-Typ doppelt angeboten",
                extra={"typ": type_id, "vorhanden_von": previous, "angeboten_von": offered},
            )
        # **Die Broker-Dateien beim Start** (WP-213, ADR-0028) — sie sind aus der Datenbank
        # abgeleitet, und dies ist die zweite Haelfte ihrer Invalidierungsregel: nach einem
        # Restore, einem neuen Volume oder einer von Hand geaenderten Datei stimmt sie
        # danach wieder. **Vor dem Broker-Client**, damit die Bruecke nicht in eine Datei
        # laeuft, die es noch nicht gibt.
        #
        # **Ein Fehler darf den Start nicht kosten** (dieselbe Lehre wie bei den
        # gespeicherten Einstellungen, WP-101): ohne die Dateien laufen die Nodes wie vor
        # WP-213 ueber das gemeinsame Konto. Sichtbar ist es trotzdem.
        if settings.mqtt_auth_dir is not None:
            async with context.database.session_factory() as session:
                try:
                    await schreibe_broker_dateien(
                        session,
                        verzeichnis=settings.mqtt_auth_dir,
                        dienst=settings.mqtt_username,
                        dienst_passwort=settings.mqtt_password,
                    )
                except OSError as error:
                    log.error(
                        "Broker-Zugangsdaten nicht geschrieben — Nodes mit eigenem Konto "
                        "kommen nicht an den Broker",
                        extra={"fehler": str(error), "verzeichnis": str(settings.mqtt_auth_dir)},
                    )

        await context.devices.start()
        await context.scheduler.start()
        await context.camera_scheduler.start()
        await context.canopy_scheduler.start()
        await context.simulation_scheduler.start()
        await context.backups.start()
        health_task = asyncio.create_task(_device_health_loop(context), name="device-health")
        effect_task = asyncio.create_task(_effect_loop(context), name="effect-evaluation")
        alert_task = asyncio.create_task(_alert_loop(context), name="alert-evaluation")
        insight_task = asyncio.create_task(_insight_loop(context), name="insight-analysis")
        retention_task = asyncio.create_task(_retention_loop(context), name="image-retention")
        prune_task = asyncio.create_task(_session_prune_loop(context), name="session-prune")
        watchdog: asyncio.Task[None] | None = None
        if settings.mqtt_enabled:
            # Local First (Spec §2): ein nicht erreichbarer Broker darf den Start nicht
            # verhindern. Der Client verbindet im Hintergrund und meldet sich in /health.
            await context.mqtt.start()
            await context.telemetry.start()
            await context.home_assistant.start()
            watchdog = asyncio.create_task(_node_watchdog(context), name="node-watchdog")
        log.info(
            "AutoFlower gestartet",
            extra={"version": VERSION, "mode": str(settings.mode)},
        )
        try:
            yield
        finally:
            for task in (
                health_task,
                effect_task,
                alert_task,
                insight_task,
                retention_task,
                prune_task,
            ):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
            if watchdog is not None:
                watchdog.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await watchdog
            await context.aclose()
            log.info("AutoFlower beendet")

    app = FastAPI(
        title="AutoFlower",
        version=VERSION,
        description=DESCRIPTION,
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url=None,
        openapi_url="/openapi.json",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # **Reihenfolge:** die Anmeldepflicht liegt *innerhalb* von Zugriffslog und
    # Korrelations-Id, damit ein abgelehnter Aufruf im Log steht (§56: nichts still) und eine
    # Korrelations-Id hat. Starlette wickelt in umgekehrter Reihenfolge des Hinzufügens.
    app.add_middleware(
        AuthGuardMiddleware,
        idle_after=context.settings.session_idle,
        database=context.database,
        clock=context.clock,
        required=settings.require_auth,
        mcp_enabled=settings.mcp_enabled,
    )
    app.add_middleware(AccessLogMiddleware, clock=context.clock)
    app.add_middleware(CorrelationIdMiddleware)

    app.state.context = context
    app.include_router(api_router, prefix="/api/v1")
    # `/health` zusätzlich ohne Prefix: Container-Healthchecks und Reverse Proxies erwarten
    # es dort (`docker/Dockerfile.backend`, HEALTHCHECK).
    #
    # **Nur dieser eine Router, nicht `api_router`.** Bis zum Code-Review lag hier der
    # gesamte Router ein zweites Mal, ohne Prefix — jeder Endpunkt war damit unter zwei
    # Adressen erreichbar. Die Rollentabelle in `api/auth_guard.py` prüft aber Präfixe mit
    # `/api/v1`, und was dort nicht passt, fällt auf die Grobregel `operator` zurück:
    # `PUT /safety/{grow}` verlangte über den kurzen Pfad `operator` statt `admin`. Wer
    # Geräte schalten darf, konnte damit die Grenzen verschieben, innerhalb derer geschaltet
    # wird — genau das, was §34 ausschliesst. Ein zweiter Mountpunkt ist eine zweite
    # Angriffsfläche; er braucht denselben Schutz oder darf nicht existieren.
    app.include_router(health_endpoints.router, include_in_schema=False)
    # MCP (ADR-0037): kein zweiter Mountpunkt der API, sondern ein eigener Endpunkt, den
    # `AuthGuardMiddleware` ohne gültigen API-Token nie durchlässt (`MCP_PATH`).
    if settings.mcp_enabled:
        app.include_router(mcp_endpoints.router)
        app.include_router(oauth_endpoints.router)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        """Bringt `HTTPException` in dieselbe Form wie die Fehlerhierarchie (Review P2-6).

        **Es gab zwei Fehlerformate am Draht.** `core/errors.py` verspricht einen stabilen
        `code`, damit Clients auf Zeichenketten statt auf HTTP-Status reagieren können — aber
        rund 135 Stellen in `api/v1/` werfen `HTTPException`, und die antwortet mit
        `{"detail": ...}`. Ein Client konnte sich auf `code` also nicht verlassen. Die
        Oberfläche musste dafür `readDetail` bauen (`frontend/lib/api.ts`), das drei
        verschiedene Formen unterscheidet; der Kommentar dort beschreibt einen echten
        Seitenabsturz aus dieser Uneinheitlichkeit.

        **`detail` bleibt daneben stehen.** Es wegzunehmen hiesse, den Vertrag von 135
        Endpunkten in einem Zug zu ändern — das ist eine Entwurfsentscheidung und kein
        Review-Nachtrag. Wer neu schreibt, liest `code` und `message`; wer `detail` liest,
        merkt nichts. Ein Zielbild mit einem Weg dorthin statt eines Bruchs.
        """
        detail = exc.detail
        message = detail if isinstance(detail, str) else "Die Anfrage wurde abgelehnt."
        body: dict[str, object] = {
            "code": _http_code(exc.status_code),
            "message": message,
            "details": {} if isinstance(detail, str) else {"fehler": detail},
            "correlation_id": get_correlation_id(),
            # Übergangsweise, siehe oben.
            "detail": detail,
        }
        return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        """Das dritte Format: FastAPIs eigene Antwort auf eine ungültige Eingabe.

        Sie ist `{"detail": [{"type", "loc", "msg", "input", "ctx"}, …]}` — eine **Liste**,
        wo die beiden anderen Formate eine Zeichenkette haben. Die Oberfläche ist daran schon
        einmal abgestürzt: `detail` wurde ungeprüft als Text weitergereicht, React kann ein
        Objekt nicht darstellen, und aus einer zu kleinen Zahl im Formular wurde ein
        Seitenabbruch (`frontend/lib/api.ts`, WP-074).

        Die Liste bleibt in `details.felder` erhalten — sie sagt, **welches** Feld gemeint
        ist, und das braucht ein Formular. Daneben steht dieselbe Aussage als ein Satz.
        """
        felder = [
            {
                "feld": ".".join(str(teil) for teil in error.get("loc", ()) if teil != "body"),
                "meldung": str(error.get("msg", "")),
            }
            for error in exc.errors()
        ]
        satz = " · ".join(
            f"{eintrag['feld']}: {eintrag['meldung']}" if eintrag["feld"] else eintrag["meldung"]
            for eintrag in felder
        )
        return JSONResponse(
            status_code=422,
            content={
                "code": "validation_error",
                "message": satz or "Die Eingabe wurde abgelehnt.",
                "details": {"felder": felder},
                "correlation_id": get_correlation_id(),
                # Übergangsweise, wie beim HTTP-Handler: `jsonable_encoder`, weil die
                # Rohfassung Ausnahmen und Bytes enthalten kann und dann nicht serialisierbar
                # ist — genau daran scheiterte FastAPIs eigener Handler nie, weil er dasselbe
                # tut.
                "detail": jsonable_encoder(exc.errors()),
            },
        )

    @app.exception_handler(AutoFlowerError)
    async def handle_domain_error(_: Request, exc: AutoFlowerError) -> JSONResponse:
        body = exc.to_dict()
        body["correlation_id"] = get_correlation_id()
        # **`extra` darf `message` nicht enthalten.** `logging.makeRecord` wirft dann
        # `KeyError: Attempt to overwrite 'message' in LogRecord` — und weil das *im*
        # Fehlerbehandler passiert, wird aus jedem saubere Domain-Fehler ein 500 ohne Text.
        # Der Handler war damit toter Code, solange kein Endpunkt einen AutoFlowerError
        # geworfen hat; aufgefallen ist es beim ersten, der es tat (WP-023a).
        gemeldet = {
            "fehler": body["message"],
            "code": body["code"],
            "details": body["details"],
            "correlation_id": body["correlation_id"],
        }
        if exc.status_code >= 500:
            log.exception("Fehler", extra=gemeldet)
        else:
            log.warning("Fehler", extra=gemeldet)
        return JSONResponse(status_code=exc.status_code, content=body)

    return app


app = create_app()
