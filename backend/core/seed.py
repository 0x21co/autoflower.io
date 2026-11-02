"""Seed-Daten.

Legt die mitgelieferten Sensor-Typen und einen Beispiel-Grow an. Idempotent: ein
zweiter Aufruf ändert nichts.

    docker compose -f docker/docker-compose.yml exec backend python -m core.seed

Die Sensor-Typen sind bewusst **Daten**, nicht Code (Spec §7). Diese Liste ist eine
Startausstattung, keine Grenze — weitere Typen kommen per Plugin oder per API dazu.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime
from typing import Any, Final

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import core.registry  # noqa: F401 — muss vor dem ersten Query importiert sein
from auth.models import Role
from auth.service import count_users, create_user
from core.config import get_settings
from core.database import Database
from core.logging import configure_logging, get_logger
from core.settings_store import AppSetting
from devices.models import ControlMode, Device, DeviceRole, DeviceState, Node, NodeStatus
from grow.models import Grow, GrowPhase, GrowStatus, PhaseTemplate, Zone
from grow.phase_templates import load_bundled
from sensors.models import Sensor, SensorType

log = get_logger(__name__)

# `core.registry` importiert alle ORM-Modelle. Ohne diesen Import scheitert die erste
# Abfrage, die eine Relationship über Paketgrenzen benutzt (etwa `Grow.seed_identity`
# aus `seed_knowledge.models`, WP-256), mit "failed to locate a name" — und zwar nur
# hier: dieses Modul läuft (anders als `api/main.py`) als **eigenständiger** Prozess
# (`python -m core.seed`, von `scripts/install.sh` aufgerufen), ohne den übrigen
# Import-Graphen der Anwendung. In der Testsuite fiel das lange nicht auf, weil
# `tests/conftest.py` `core.registry` für andere Fixtures ohnehin schon importiert,
# bevor ein Seed-Test läuft — abgesichert deshalb mit einem eigenen Testprozess
# (tests/test_seed.py::test_seed_module_configures_mappers_in_isolation).

# (id, name, unit, category, intervall_s, min, max, precision)
SENSOR_TYPES: tuple[tuple[str, str, str, str, int, float | None, float | None, int], ...] = (
    # Kernsensoren (Spec §7)
    ("temperature", "Lufttemperatur", "celsius", "environment", 10, -20.0, 80.0, 1),
    ("humidity", "Relative Luftfeuchtigkeit", "percent", "environment", 10, 0.0, 100.0, 1),
    ("co2", "CO2", "ppm", "environment", 30, 0.0, 10000.0, 0),
    ("light", "Lichtintensitaet", "lux", "environment", 30, 0.0, 200000.0, 0),
    ("ppfd", "Photonenflussdichte", "umol_m2s", "environment", 30, 0.0, 3000.0, 0),
    ("substrate_moisture", "Substratfeuchtigkeit", "percent", "root", 60, 0.0, 100.0, 1),
    ("leaf_temperature", "Blatttemperatur", "celsius", "plant", 30, -20.0, 80.0, 1),
    ("water_temperature", "Wassertemperatur", "celsius", "water", 60, 0.0, 60.0, 1),
    ("tank_level", "Tankfuellstand", "percent", "water", 60, 0.0, 100.0, 1),
    ("energy", "Energieverbrauch", "kwh", "power", 5, 0.0, None, 3),
    ("power", "Leistungsaufnahme", "watt", "power", 5, 0.0, None, 1),
    # Optionale Sensoren (Spec §7)
    ("pressure", "Luftdruck", "hpa", "environment", 60, 800.0, 1200.0, 1),
    ("voc", "VOC", "ppb", "environment", 60, 0.0, None, 0),
    ("air_velocity", "Luftgeschwindigkeit", "m_s", "environment", 30, 0.0, 30.0, 2),
    ("weight", "Gewicht", "kg", "plant", 60, 0.0, None, 3),
    ("flow", "Durchfluss", "l_min", "water", 10, 0.0, None, 2),
    ("ph", "pH", "ph", "water", 60, 0.0, 14.0, 2),
    ("ec", "Elektrische Leitfaehigkeit", "ms_cm", "water", 60, 0.0, 10.0, 2),
    ("water_usage", "Wasserverbrauch", "liter", "water", 60, 0.0, None, 2),
    ("leak", "Leckage", "boolean", "safety", 10, 0.0, 1.0, 0),
    ("door", "Tuerkontakt", "boolean", "safety", 10, 0.0, 1.0, 0),
)

ZONES: tuple[tuple[str, str], ...] = (
    ("canopy", "Canopy"),
    ("root_zone", "Root Zone"),
    ("intake", "Intake"),
    ("exhaust", "Exhaust"),
    ("room", "Room"),
    ("water_tank", "Water Tank"),
)

# Phasen mit Zielbereichen. Werte aus Spec §12; sie leben als Daten, nie im Code.
PHASES: tuple[tuple[str, int, int, dict[str, dict[str, float]], dict[str, object]], ...] = (
    (
        "seedling",
        0,
        14,
        {
            "temperature": {"min": 22.0, "target": 24.0, "max": 27.0},
            "humidity": {"min": 60.0, "target": 70.0, "max": 80.0},
        },
        {"on": "06:00", "off": "00:00", "ramp_min": 15},
    ),
    (
        "vegetative",
        1,
        28,
        {
            "temperature": {"min": 22.0, "target": 25.0, "max": 28.0},
            "humidity": {"min": 55.0, "target": 65.0, "max": 72.0},
        },
        {"on": "06:00", "off": "00:00", "ramp_min": 15},
    ),
    (
        "flowering",
        2,
        56,
        {
            # Genau die Werte aus dem Beispiel in Spec §12.
            "temperature": {"min": 22.0, "target": 25.0, "max": 28.0},
            "humidity": {"min": 45.0, "target": 55.0, "max": 62.0},
        },
        {"on": "07:00", "off": "19:00", "ramp_min": 20},
    ),
    (
        "late_flower",
        3,
        14,
        {
            "temperature": {"min": 20.0, "target": 23.0, "max": 26.0},
            "humidity": {"min": 40.0, "target": 48.0, "max": 55.0},
        },
        {"on": "07:00", "off": "19:00", "ramp_min": 20},
    ),
    (
        "drying",
        4,
        14,
        {
            "temperature": {"min": 16.0, "target": 18.0, "max": 21.0},
            "humidity": {"min": 55.0, "target": 60.0, "max": 65.0},
        },
        {"on": "off", "off": "off", "ramp_min": 0},
    ),
)


async def seed_sensor_types(session: AsyncSession) -> int:
    existing = set((await session.scalars(select(SensorType.id))).all())
    created = 0
    for type_id, name, unit, category, interval, low, high, precision in SENSOR_TYPES:
        if type_id in existing:
            continue
        session.add(
            SensorType(
                id=type_id,
                name=name,
                unit=unit,
                category=category,
                default_interval_s=interval,
                min_value=low,
                max_value=high,
                precision=precision,
                is_builtin=True,
            )
        )
        created += 1
    return created


async def seed_phase_templates(session: AsyncSession) -> int:
    """Legt die mitgelieferten Phasen-Templates an (WP-082, Spec §12).

    **Idempotent über `key` und `version`.** Ein vorhandenes Template wird nicht
    überschrieben — auch nicht mit denselben Zahlen. Ein Grow, der davon Phasen gezogen
    hat, soll nachvollziehbar bleiben, und eine neue Fassung bekommt eine neue Version.

    **Eine kaputte Datei bricht den Seed ab.** Sie ist die Startausstattung: still zu
    überspringen hiesse, dass jemand einen Grow anlegt, kein Template findet und rät.
    """
    created = 0
    for header, data, problems in load_bundled():
        key, version = str(header["key"]), int(header.get("version", 1))
        if problems:
            raise ValueError(f"mitgeliefertes Template '{key}' ist fehlerhaft: {problems}")

        existing = await session.scalar(
            select(PhaseTemplate.id).where(
                PhaseTemplate.key == key, PhaseTemplate.version == version
            )
        )
        if existing is not None:
            continue

        session.add(
            PhaseTemplate(
                key=key,
                version=version,
                name=str(header["name"]),
                description=header.get("description"),
                medium=header.get("medium"),
                cultivar_type=header.get("cultivar_type"),
                is_system=True,
                source=header.get("source"),
                data=data,
            )
        )
        created += 1
    await session.flush()
    return created


BEISPIEL_NODES: tuple[str, ...] = ("node-01", "node-02")
"""Die Nodes des Beispiel-Grows.

Sie **überleben eine vollständige Löschung**: `POST /grows/{id}/purge` behält Hardware
absichtlich, damit sie für den nächsten Grow taugt (UX-021). Genau daran ist der Seed auf
der Produktivanlage gescheitert (WP-167).
"""

BEISPIEL_MARKE: Final = "seed_beispiel_grow"
"""Der Vermerk „dieser Beispiel-Grow wurde einmal angelegt" (WP-168).

**Eine Spur, die niemand aufräumen kann, ist keine.** WP-167 hat sich auf die
Beispiel-Nodes verlassen — und einen Tag später gab es einen Weg, Nodes zu entfernen
(`DELETE /nodes/{id}`). Wer aufräumt, hätte damit den Beispiel-Grow beim nächsten Update
zurückbekommen: gelöschter Grow, gelöschte Nodes, keine Spur, also „frische
Installation".

Der Vermerk steht deshalb in `app_setting` — an einer Stelle, die kein Aufräumen einer
Node-Liste berührt. Er wird auch in den Überspring-Fällen gesetzt: eine bestehende
Anlage bekommt ihn beim ersten Lauf nach diesem Update, ohne dass jemand etwas tut.
"""


async def seed_example_grow(session: AsyncSession) -> str | None:
    """Beispiel-Grow mit zwei bestückten Zonen und einem Gerät aus Spec §10.

    **Nur beim ersten Mal**, und „das erste Mal" ist mehr als „es gibt keinen Grow
    Nummer 1". Wer den Beispiel-Grow gelöscht hat, hat ihn gelöscht — ihn beim nächsten
    Update wieder hinzustellen, wäre das Gegenteil der Zusage aus UX-021.

    **Der Fehler, der das sichtbar gemacht hat** (WP-167): auf der Produktivanlage war der
    Beispiel-Grow gelöscht, seine Nodes standen als wiederverwendbare Hardware noch da.
    Der Seed legte ihn erneut an und scheiterte an `pk_node` — und riss dabei alles mit,
    was vor ihm lief. So sind die Substratfeuchte-Bänder aus WP-162 nie angekommen: nicht
    weil der Seed sie übersprang, sondern weil der Lauf danach zurückgerollt wurde.
    """
    if await session.get(AppSetting, BEISPIEL_MARKE) is not None:
        return None
    if await session.scalar(select(Grow).where(Grow.number == 1)):
        await _marke_setzen(session, "Grow Nummer 1 existiert")
        return None
    vorhandene = await session.scalar(select(Node.id).where(Node.id.in_(BEISPIEL_NODES)))
    if vorhandene is not None:
        await _marke_setzen(session, f"Node '{vorhandene}' existiert")
        log.info(
            "Beispiel-Grow wird nicht neu angelegt — er war schon einmal da",
            extra={"spur": vorhandene},
        )
        return None

    grow = Grow(
        number=1,
        name="Grow #001",
        status=GrowStatus.ACTIVE,
        started_at=date(2026, 8, 1),
        plant_count=4,
        medium="soil",
        container_size_l=11.0,
        notes="Beispiel-Grow aus dem Seed. Gefahrlos loeschbar.",
        electricity_price_per_kwh=0.33,
        autonomy_level=0,
    )
    session.add(grow)
    await session.flush()

    zones = {key: Zone(grow_id=grow.id, key=key, name=name) for key, name in ZONES}
    session.add_all(zones.values())

    for name, ordinal, days, targets, light_schedule in PHASES:
        session.add(
            GrowPhase(
                grow_id=grow.id,
                name=name,
                ordinal=ordinal,
                planned_days=days,
                targets=targets,
                light_schedule=light_schedule,
                started_at=datetime.now(UTC) if name == "flowering" else None,
            )
        )

    # Zwei Nodes wie im Beispiel in Spec §6.
    canopy_node = Node(
        id="node-01",
        name="Grow Node #1",
        location="Canopy",
        status=NodeStatus.OFFLINE,
        firmware_version="0.1.0",
        fallback_profile={"exhaust": 50, "circulation": 50, "irrigation": "disabled"},
    )
    root_node = Node(
        id="node-02",
        name="Grow Node #2",
        location="Root Zone",
        status=NodeStatus.OFFLINE,
        firmware_version="0.1.0",
        fallback_profile={"irrigation": "disabled"},
    )
    session.add_all([canopy_node, root_node])
    await session.flush()

    canopy_sensors = ("temperature", "humidity", "light", "co2", "leaf_temperature")
    root_sensors = ("temperature", "substrate_moisture", "water_temperature", "ec", "ph")
    for type_id in canopy_sensors:
        session.add(
            Sensor(
                grow_id=grow.id,
                zone_id=zones["canopy"].id,
                node_id=canopy_node.id,
                sensor_type_id=type_id,
                name=f"Canopy {type_id}",
                external_key=type_id,
            )
        )
    for type_id in root_sensors:
        session.add(
            Sensor(
                grow_id=grow.id,
                zone_id=zones["root_zone"].id,
                node_id=root_node.id,
                sensor_type_id=type_id,
                name=f"Root zone {type_id}",
                external_key=type_id,
            )
        )

    # Genau das Gerät aus dem Beispiel in Spec §10.
    exhaust = Device(
        id="exhaust-main",
        grow_id=grow.id,
        zone_id=zones["canopy"].id,
        node_id=canopy_node.id,
        name="Main Exhaust",
        role=DeviceRole.EXHAUST,
        type="exhaust",
        driver_type="simulation",
        driver_config={"node": "node-01", "channel": 2},
        control_mode=ControlMode.PERCENT,
        capabilities={"power": True, "dimming": True, "telemetry": True},
        min_output=20.0,
        max_output=100.0,
        rated_power_w=85.0,
    )
    light = Device(
        id="light-main",
        grow_id=grow.id,
        zone_id=zones["canopy"].id,
        node_id=canopy_node.id,
        name="Main Light",
        role=DeviceRole.LIGHT,
        type="light",
        driver_type="simulation",
        driver_config={"node": "node-01", "channel": 1},
        control_mode=ControlMode.PERCENT,
        capabilities={"power": True, "dimming": True, "powerMeasurement": True},
        min_output=0.0,
        max_output=100.0,
        rated_power_w=200.0,
    )
    circulation = Device(
        id="circulation-main",
        grow_id=grow.id,
        zone_id=zones["canopy"].id,
        name="Circulation Fan",
        role=DeviceRole.CIRCULATION,
        type="circulation",
        driver_type="simulation",
        driver_config={"node": "node-01", "channel": 3},
        control_mode=ControlMode.PERCENT,
        min_output=0.0,
        max_output=100.0,
        rated_power_w=25.0,
    )
    humidifier = Device(
        id="humidifier-main",
        grow_id=grow.id,
        zone_id=zones["canopy"].id,
        name="Humidifier",
        role=DeviceRole.HUMIDIFIER,
        type="humidifier",
        driver_type="simulation",
        driver_config={"node": "node-01", "channel": 4},
        control_mode=ControlMode.ON_OFF,
        min_output=0.0,
        max_output=100.0,
        min_switch_interval_s=120,
        rated_power_w=45.0,
    )
    devices = [exhaust, light, circulation, humidifier]
    session.add_all(devices)
    await session.flush()
    session.add_all(DeviceState(device_id=device.id) for device in devices)

    await _marke_setzen(session, "angelegt")
    return grow.id


async def _marke_setzen(session: AsyncSession, grund: str) -> None:
    """Hält fest, dass der Beispiel-Grow einmal da war — einmal und für immer."""
    session.add(AppSetting(key=BEISPIEL_MARKE, value=grund))
    await session.flush()


async def seed_initial_owner(session: AsyncSession) -> str | None:
    """Legt den Zugang an, den `scripts/install.sh` in die `.env` geschrieben hat (WP-124).

    **Nur wenn es noch gar keinen Benutzer gibt.** Der Sinn ist ein erster Weg hinein, nicht
    ein Konto, das bei jedem Seed-Lauf wieder auftaucht — `python -m core.seed` ist
    idempotent und wird auch auf einer laufenden Anlage ausgeführt.

    Ohne `MOTHERPLANT_INITIAL_PASSWORD` passiert nichts. Das ist der Zustand einer
    Entwicklungsumgebung und der einer Anlage im Heimnetz, die ohne Anmeldepflicht läuft:
    dort ist die offene Erstanlage über die Oberfläche der bequemere und ungefährliche Weg.

    Der Zugang trägt `must_change_password`. Das Passwort steht im Klartext in der `.env`
    und im Installationsprotokoll — solange es gilt, ist es ein Einmalschlüssel.
    """
    settings = get_settings()
    if not settings.initial_owner_password:
        return None
    if await count_users(session) > 0:
        return None

    user = await create_user(
        session,
        name=settings.initial_owner_name,
        password=settings.initial_owner_password,
        role=Role.OWNER,
        now=datetime.now(UTC),
        must_change_password=True,
    )
    return user.name


async def run() -> None:
    """Der Seed als vier **einzeln abgeschlossene** Schritte (WP-167).

    **Vorher lief alles in einer Transaktion**, und das war der Fehler: der
    Beispiel-Grow scheiterte an einer Node-Id, die eine Löschung überlebt hatte, und riss
    Sensortypen und Phasenvorlagen mit zurück. Ein Update konnte damit keine neue Vorlage
    ausliefern — und niemandem fiel es auf, weil die Vorlage im Repository richtig war.

    Ein Schritt, der scheitert, beendet den Lauf weiterhin mit einem Fehler: eine kaputte
    Startausstattung ist ein Befund. Aber was vor ihm fertig wurde, bleibt.
    """
    settings = get_settings()
    configure_logging(level=settings.log_level, fmt=settings.log_format)
    database = Database(settings)
    ergebnis: dict[str, object] = {}
    schritte: tuple[tuple[str, Any], ...] = (
        ("sensor_types_created", seed_sensor_types),
        ("phase_templates_created", seed_phase_templates),
        ("grow_created", seed_example_grow),
        ("owner_created", seed_initial_owner),
    )
    try:
        for name, schritt in schritte:
            try:
                async for session in database.session():
                    ergebnis[name] = await schritt(session)
            except Exception:
                log.exception("Seed-Schritt gescheitert", extra={"schritt": name} | ergebnis)
                raise
        log.info("Seed abgeschlossen", extra=ergebnis)
    finally:
        await database.close()


if __name__ == "__main__":
    asyncio.run(run())
