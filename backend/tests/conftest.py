"""Gemeinsame Fixtures.

Datenbank-Tests laufen gegen eine eigene Datenbank `motherplant_test`, die pro
Testlauf neu aufgebaut wird — inklusive Alembic-Migration, damit auch die
Hypertables und Policies getestet sind und nicht nur das ORM-Metadata.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from api.main import create_app
from core.clock import FrozenClock
from core.config import Mode, Settings
from core.database import Database, create_engine
from core.events import EventBus

TEST_DATABASE = "motherplant_test"


def _test_database_name() -> str:
    """Der Name der Testdatenbank — **je paralleler Testreihe eine eigene** (WP-141).

    `pytest-xdist` startet mehrere Prozesse, und jeder baut seine Datenbank mit
    `DROP DATABASE ... WITH (FORCE)` neu auf. Auf **einer** Datenbank zoege dabei ein
    Prozess dem anderen den Boden weg, und die Fehler saehen aus wie Fehler im Code.
    `PYTEST_XDIST_WORKER` ist `gw0`, `gw1`, … — ohne xdist ist die Variable nicht gesetzt
    und es bleibt beim einen Namen.
    """
    worker = os.environ.get("PYTEST_XDIST_WORKER")
    return TEST_DATABASE if worker is None else f"{TEST_DATABASE}_{worker}"


def _base_database_url() -> str:
    """URL der Entwicklungsdatenbank aus der Umgebung, sonst der Compose-Default."""
    return os.environ.get(
        "MOTHERPLANT_DATABASE_URL",
        "postgresql+asyncpg://motherplant:motherplant@db:5432/motherplant",
    )


def _with_database(url: str, name: str) -> str:
    parts = urlsplit(url)
    return urlunsplit(parts._replace(path=f"/{name}"))


def _write_test_signing_key(tmp_path: Path) -> Path:
    """Ein echter P-256-Schlüssel fürs Signieren von Firmware-Releases in Tests — dieselbe
    Pflicht wie im Betrieb (`core/firmware_signing.py`, WP-039b), kein Freifahrtschein für
    Testfälle."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat

    key = ec.generate_private_key(ec.SECP256R1())
    path = tmp_path / "firmware-signing.key"
    path.write_bytes(key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    return path


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """Settings für Tests: Simulationsmodus, lesbares Logging, kein Zeitraffer.

    **Verhaltensrelevante Schalter stehen hier ausdrücklich drin, auch wenn sie dem
    Standardwert entsprechen.** `_env_file=None` schaltet nur die `.env`-Datei ab —
    Umgebungsvariablen gelten weiter. Der Compose-Stack setzt `MOTHERPLANT_TIMEZONE` und
    `MOTHERPLANT_REQUIRE_NODE_TOKEN`, und ohne diese Festlegung verhält sich die ganze
    Testreihe anders, je nachdem wie der Container gestartet wurde. Genau das ist
    passiert: mit `MOTHERPLANT_REQUIRE_NODE_TOKEN=true` in der Umgebung fielen fünf
    Tests um, die mit Tokens nichts zu tun hatten.

    `media_root` zeigt auf ein Wegwerf-Verzeichnis. Ohne diese Zeile schreibt jeder
    Bildtest in das echte Medien-Volume — und fällt nicht auf, weil er trotzdem grün
    ist. Dass die Ablage eine Konfiguration **übergeben** bekommt und sich keine holt,
    ist genau dafür gebaut (ADR-0009, `media/storage.py`).
    """
    return Settings(
        _env_file=None,
        mode=Mode.SIMULATION,
        log_format="text",
        log_level="WARNING",
        simulation_speed=1.0,
        timezone="UTC",
        require_node_token=False,
        # **Dieselbe Falle, zweiter Durchgang** (WP-124). `require_node_token` steht seit
        # damals hier, `require_auth` nicht — und solange Compose die `.env` gar nicht las
        # (WP-123), fiel das nicht auf. Seit sie gelesen wird, erbt der Testcontainer die
        # Einstellungen des Betreibers: auf einer ordentlich abgesicherten Anlage liefen
        # 443 Tests in ein 401, an Code, den niemand angefasst hatte.
        #
        # Die Lehre ist die Umkehrung der ueblichen: **je sicherer die Anlage eingerichtet
        # ist, desto roter wurde der Testlauf.** Was das Verhalten aendert, gehoert
        # festgelegt — nicht geerbt.
        require_auth=False,
        session_cookie_secure=False,
        # Sonst legt der Seed den Owner aus der `.env` an, und Tests, die Benutzer zaehlen,
        # finden einen, den sie nicht angelegt haben.
        initial_owner_password="",
        media_root=tmp_path / "media",
        firmware_signing_key=_write_test_signing_key(tmp_path),
        # Kein MQTT im Standardfall: sonst hängt an jedem Test ein Hintergrundtask,
        # der einen Broker sucht. Die MQTT-Tests schalten es selbst ein.
        mqtt_enabled=False,
        # Auch hier ausdruecklich, obwohl MQTT aus ist (WP-136): wer diese Fixture einmal
        # mit `mqtt_enabled=True` kopiert, soll nicht versehentlich in die Produktivanlage
        # senden. Die Vorgabe `grow` ist dieselbe, die eine laufende Anlage abonniert.
        mqtt_base_topic="grow-test",
        # **Dieselbe Datenbank, die `migrated_database` aufgebaut hat** — unter xdist ist
        # das die des eigenen Prozesses (WP-141). Stand hier `TEST_DATABASE` fest, schrieb
        # die App in `motherplant_test`, waehrend der Test seine Zeilen in
        # `motherplant_test_gw0` erwartete: „Unbekannter Grow" direkt nach dem Anlegen.
        database_url=_with_database(_base_database_url(), _test_database_name()),
    )


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture
def events() -> EventBus:
    return EventBus()


@pytest.fixture
def app(settings: Settings) -> Iterator[object]:
    yield create_app(settings)


@pytest.fixture
async def client(settings: Settings, clean_database: Database) -> AsyncIterator[AsyncClient]:
    """HTTP-Client gegen die App.

    Hängt an `clean_database`: ein Test, der über die API Daten anlegt, committet sie.
    Ohne das Aufräumen sieht der nächste Test die Geräte des vorherigen.
    """
    # **Dieselbe Engine wie der Test** (WP-142): baut die App sich daneben eine zweite,
    # sucht sie die Zeilen des Tests in einer anderen Verbindung — und findet sie nicht.
    application = create_app(settings, database=Database(settings, engine=clean_database.engine))
    transport = ASGITransport(app=application)
    # Lifespan manuell fahren, damit app.state.context gesetzt ist.
    async with (
        AsyncClient(transport=transport, base_url="http://test") as http_client,
        application.router.lifespan_context(application),
    ):
        yield http_client


# ── Datenbank ───────────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def migrated_database() -> Iterator[str]:
    """Baut `motherplant_test` neu auf und migriert es auf `head`.

    Session-Scope: der Aufbau kostet Sekunden, das Schema ändert sich im Testlauf
    nicht. Einzelne Tests räumen ihre Zeilen selbst auf.

    Unter `pytest-xdist` hat jede Testreihe ihre eigene Datenbank (`_test_database_name`);
    „Session" heisst dort **je Prozess**, und der Aufbau passiert entsprechend mehrfach.
    """
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import create_async_engine

    base_url = _base_database_url()
    name = _test_database_name()
    test_url = _with_database(base_url, name)

    async def recreate() -> None:
        # AUTOCOMMIT: CREATE/DROP DATABASE läuft nicht in einer Transaktion.
        admin = create_async_engine(base_url, isolation_level="AUTOCOMMIT")
        try:
            async with admin.connect() as connection:
                await connection.execute(text(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)"))
                await connection.execute(text(f"CREATE DATABASE {name}"))
        finally:
            await admin.dispose()

    asyncio.run(recreate())

    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", test_url)
    command.upgrade(config, "head")
    yield test_url


@pytest.fixture(scope="session")
def shared_engine(migrated_database: str) -> Iterator[AsyncEngine]:
    """**Eine Engine fuer den ganzen Testlauf** statt einer je Test (WP-142).

    Vorher baute jeder der rund 1950 Tests seine eigene Engine samt Verbindungspool auf und
    warf sie wieder weg — und die App im `client`-Fixture gleich noch eine zweite. Das war
    der groesste Einzelposten in der Testzeit und zugleich die Quelle des Speicherwachstums,
    an dem der OOM-Killer den Lauf mehrfach beendet hat (WP-141).

    **`NullPool` ist hier keine Bremse, sondern die Bedingung.** Jeder Test laeuft in
    seinem eigenen Event-Loop; eine im Pool gehaltene Verbindung gehoert dem Loop, der sie
    geoeffnet hat, und waere im naechsten Test eine Leiche. Ohne Pool wird je Verwendung
    verbunden und danach geschlossen — es bleibt nichts stehen, was einen Loop ueberdauern
    koennte. Wiederverwendet wird das, was teuer und loop-unabhaengig ist: Dialekt,
    Typ-Kompilate und der Cache uebersetzter Anweisungen.

    Sync-Fixture mit Absicht: `create_async_engine` braucht keinen laufenden Loop, und ein
    session-weites **async** Fixture haenge an einem Loop, der nach dem ersten Test zu ist.
    """
    from sqlalchemy.pool import NullPool

    engine = create_engine(
        Settings(_env_file=None, database_url=migrated_database), poolclass=NullPool
    )
    try:
        yield engine
    finally:
        # `NullPool` haelt keine Verbindung; das Aufraeumen ist eine Formalitaet und
        # braucht deshalb keinen laufenden Loop.
        asyncio.run(engine.dispose())


@pytest.fixture
def database(shared_engine: AsyncEngine, settings: Settings) -> Database:
    """Die geteilte Engine, verpackt als `Database`.

    Nicht geschlossen: sie gehoert dem Testlauf, nicht dem einzelnen Test.
    """
    return Database(settings, engine=shared_engine)


@pytest.fixture
async def session(database: Database) -> AsyncIterator[AsyncSession]:
    """Session, die am Testende zurückgerollt wird — Tests beeinflussen sich nicht."""
    async with database.session_factory() as db_session:
        try:
            yield db_session
        finally:
            await db_session.rollback()


@pytest.fixture
async def autocommit_connection(migrated_database: str) -> AsyncIterator[object]:
    """Verbindung ausserhalb einer Transaktion.

    Timescale erlaubt `refresh_continuous_aggregate` nicht innerhalb einer
    Transaktion. Tests, die ein Aggregat prüfen, brauchen deshalb diese Verbindung.
    """
    from sqlalchemy.ext.asyncio import create_async_engine

    engine = create_async_engine(migrated_database, isolation_level="AUTOCOMMIT")
    try:
        async with engine.connect() as connection:
            yield connection
    finally:
        await engine.dispose()


# Kanonische Sensor-Typen für Tests.
#
# Warum zentral: `sensor_type` wird zwischen Tests **nicht** geleert (Stammdaten), und
# mehrere Testdateien haben sich ihre Typen vorher selbst angelegt — mal mit, mal ohne
# Plausibilitätsgrenzen. Wer zürst lief, bestimmte das Verhalten aller anderen. Ein
# Test, der einen Typ braucht, benutzt jetzt `ensure_sensor_types`.
SENSOR_TYPES: tuple[tuple[str, str, str, str, float | None, float | None], ...] = (
    ("temperature", "Lufttemperatur", "celsius", "environment", -20.0, 80.0),
    ("humidity", "Relative Luftfeuchtigkeit", "percent", "environment", 0.0, 100.0),
    ("co2", "CO2", "ppm", "environment", 0.0, 10000.0),
    ("vpd", "VPD", "kpa", "derived", 0.0, 10.0),
    ("leaf_temperature", "Blatttemperatur", "celsius", "environment", -20.0, 80.0),
    ("substrate_moisture", "Substratfeuchtigkeit", "percent", "substrate", 0.0, 100.0),
    ("water_temperature", "Wassertemperatur", "celsius", "water", 0.0, 60.0),
    ("light", "Lichtintensitaet", "lux", "light", 0.0, 200000.0),
    ("ppfd", "Photonenflussdichte", "umol_m2s", "light", 0.0, 3000.0),
    ("power", "Leistungsaufnahme", "watt", "power", 0.0, 10000.0),
)

# Tabellen, die eine committende Session am Ende leert. `sensor_type` bleibt stehen:
# Sensor-Typen sind Stammdaten, kein Testinhalt.
KEPT_TABLES: frozenset[str] = frozenset({"sensor_type", "alembic_version"})
"""Tabellen, die beim Aufräumen **stehen bleiben**.

`sensor_type` ist Stammdaten (die kanonischen Messgrößen aus §7), `alembic_version` der
Stand der Migrationen. Beide je Test neu anzulegen wäre Arbeit ohne Nutzen.
"""


def truncated_tables() -> tuple[str, ...]:
    """Alles ausser den Stammdaten — **hergeleitet, nicht aufgeschrieben**.

    Die Liste stand hier von Hand, und sie ist genau so gealtert, wie eine handgeschriebene
    Liste altert: `recommendation`, `app_user` und `app_session` fehlten,
    nachdem sie dazugekommen waren. Der Fehler ist unauffällig — Daten aus einem Test stehen
    im nächsten, und der fällt entweder gar nicht um oder an einer Stelle, die mit der
    Ursache nichts zu tun hat (hier: „es gibt schon einen Benutzer namens gast").

    `core/backup.py` hat dieselbe Lehre schon im Docstring: eine Tabellenliste gehört aus
    `Base.metadata` und nicht aus dem Gedächtnis.
    """
    import core.registry  # noqa: F401 — registriert alle ORM-Modelle
    from core.database import Base

    return tuple(
        table.name for table in Base.metadata.sorted_tables if table.name not in KEPT_TABLES
    )


@pytest.fixture
async def clean_database(database: Database) -> AsyncIterator[Database]:
    """Leert am Ende die Domänentabellen.

    Für Tests, deren Daten committed sein müssen — weil die App oder ein
    Hintergrundtask sie über eine **eigene** Verbindung liest und
    zurückgerollte Daten dort nicht sichtbar sind.
    """
    from sqlalchemy import text

    try:
        yield database
    finally:
        async with database.session_factory() as cleanup:
            await cleanup.execute(text(f"TRUNCATE {', '.join(truncated_tables())} CASCADE"))
            await cleanup.commit()


@pytest.fixture
async def committed_session(clean_database: Database) -> AsyncIterator[AsyncSession]:
    """Session, die tatsächlich committet.

    Die App liest über eine eigene Verbindung; zurückgerollte Daten sieht sie nicht.
    Das Aufräumen übernimmt `clean_database`.
    """
    async with clean_database.session_factory() as db_session:
        try:
            yield db_session
            await db_session.commit()
        finally:
            await db_session.rollback()


async def ensure_sensor_types(session: AsyncSession) -> None:
    """Legt die kanonischen Sensor-Typen an, falls sie fehlen.

    Idempotent. Jeder Test, der einen Sensor braucht, ruft das auf, statt sich einen
    Typ selbst zu bauen — sonst hängt das Verhalten davon ab, welcher Test zürst lief.
    """
    from sensors.models import SensorType

    for type_id, name, unit, category, low, high in SENSOR_TYPES:
        if await session.get(SensorType, type_id) is None:
            session.add(
                SensorType(
                    id=type_id,
                    name=name,
                    unit=unit,
                    category=category,
                    min_value=low,
                    max_value=high,
                )
            )
    await session.flush()


@pytest.fixture
async def sensor_types(session: AsyncSession) -> None:
    """Kanonische Sensor-Typen für Tests mit der zurückrollenden Session."""
    await ensure_sensor_types(session)
