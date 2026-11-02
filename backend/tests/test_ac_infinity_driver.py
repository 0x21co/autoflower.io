"""AC-Infinity-Treiber (WP-333).

Der Treiber braucht — anders als jeder bisherige Treiber — echten Datenbankzugriff
(das eine gemeinsame Konto aus WP-332). `clean_database` statt der einfachen `session`,
weil der Treiber über seine eigene, kurzlebige Session committet, keine, die am
Testende zurückgerollt wird — ohne `clean_database` liefe eine Zeile des einen Tests
in den nächsten.
"""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import select

from core.clock import FrozenClock
from core.database import Database
from core.errors import ConfigurationError, DeviceUnavailableError
from core.models import new_id
from devices.ac_infinity_account import ACInfinityAccount
from devices.models import Device
from devices.models import DeviceState as DeviceStateRow
from devices.schemas import ControlMode, DeviceState, HealthStatus
from drivers._ac_infinity_client import ACInfinityClient
from drivers.ac_infinity import ACInfinityDriver

NOW = FrozenClock()


SPEAK: dict[str, object] = {"wert": None}
"""Was `getdevModeSettingList` als `speak` (tatsächlich laufende Stufe) meldet; `None` =
Feld fehlt (WP-540). Tests setzen es und `_ohne_aufrufliste` setzt es zurück."""

AUFGERUFENE_PFADE: list[str] = []
"""Welche Cloud-Endpunkte tatsächlich angesprochen wurden — Tests leeren die Liste vor
jedem Fall (siehe `_ohne_aufrufliste`) und prüfen danach, welcher Weg (`addDevMode` vs.
`modeAndSetting`) für ein `dev_type` genommen wurde (WP-338)."""


@pytest.fixture(autouse=True)
def _ohne_aufrufliste() -> None:
    AUFGERUFENE_PFADE.clear()
    SPEAK["wert"] = None


def _antwort(request: httpx.Request) -> httpx.Response:
    AUFGERUFENE_PFADE.append(request.url.path)
    if request.url.path == "/api/user/appUserLogin":
        return httpx.Response(200, json={"code": 200, "data": {"appId": "token-abc"}})
    if request.url.path == "/api/dev/addDevMode":
        form = dict(httpx.QueryParams(request.content.decode()))
        if request.headers.get("token") != "token-abc":
            return httpx.Response(200, json={"code": 10002, "msg": "Token abgelaufen"})
        if form.get("modeType") != "2":
            return httpx.Response(200, json={"code": 10003, "msg": "modeType fehlt"})
        return httpx.Response(200, json={"code": 200, "data": {}})
    if request.url.path == "/api/user/devInfoListAll":
        if request.headers.get("token") != "token-abc":
            return httpx.Response(200, json={"code": 10002, "msg": "Token abgelaufen"})
        return httpx.Response(
            200,
            json={
                "code": 200,
                "data": [
                    {"devId": "dev-1", "devName": "Controller 69 Pro", "devType": 11, "online": 1},
                    {"devId": "dev-2", "devName": "Controller AI+", "devType": 20, "online": 0},
                ],
            },
        )
    if request.url.path == "/api/dev/getdevModeSettingList":
        if request.headers.get("token") != "token-abc":
            return httpx.Response(200, json={"code": 10002, "msg": "Token abgelaufen"})
        daten: dict[str, object] = {"devSetting": {"devId": "dev-2", "port": 1, "onSelfSpead": 0}}
        if SPEAK["wert"] is not None:
            daten["speak"] = SPEAK["wert"]
        return httpx.Response(200, json={"code": 200, "data": daten})
    if request.url.path == "/api/dev/modeAndSetting":
        if request.method != "PUT":
            return httpx.Response(404)
        if request.headers.get("token") != "token-abc":
            return httpx.Response(200, json={"code": 10002, "msg": "Token abgelaufen"})
        if request.headers.get("minversion") != "3.5":
            return httpx.Response(
                200, json={"code": 500, "msg": "Something went wrong with your request."}
            )
        return httpx.Response(200, json={"code": 200, "data": {}})
    return httpx.Response(404)


async def _konto(database: Database, *, token: str | None = "token-abc") -> ACInfinityAccount:
    async with database.session_factory() as session:
        row = ACInfinityAccount(
            id=new_id(), email="grower@example.com", password="richtig", token=token
        )
        session.add(row)
        await session.commit()
        return row


def _driver(database: Database, **config: object) -> ACInfinityDriver:
    return ACInfinityDriver(
        device_id="abluft-1",
        config={"dev_id": "dev-1", "port": 1, **config},
        clock=NOW,
        database=database,
        ac_infinity_client=ACInfinityClient(transport=httpx.MockTransport(_antwort)),
    )


def test_it_refuses_to_build_without_a_database() -> None:
    with pytest.raises(ConfigurationError, match="Datenbankzugriff"):
        ACInfinityDriver(device_id="x", config={"dev_id": "dev-1", "port": 1}, clock=NOW)


def test_it_refuses_to_build_without_dev_id_or_port(clean_database: Database) -> None:
    with pytest.raises(ConfigurationError, match="dev_id"):
        ACInfinityDriver(device_id="x", config={}, clock=NOW, database=clean_database)


def test_the_shared_mqtt_client_from_the_factory_does_not_replace_its_own_client(
    clean_database: Database,
) -> None:
    """Reproduziert einen Fehler, der beide Symptome des Benutzers erklärt hat: der
    Treiber wurde nie über `_driver(...)` (eigene Client-Injektion), sondern über
    `api/context.py::create_driver()`/`DeviceManager` gebaut — und die dortige Fabrik
    reicht **jedem** Treiber `client=<der eine MQTT-Client>` weiter (Modulkopf dieser
    Datei, `drivers/shelly.py`). Solange der AC-Infinity-Treiber seinen eigenen
    HTTP-Client ebenfalls `client` nannte, überschrieb das fremde MQTT-Objekt ihn
    kommentarlos — jeder echte Cloud-Aufruf traf dann auf ein Objekt ohne `login()`/
    `list_devices()`. Der Konstruktor-Parameter heisst deshalb `ac_infinity_client`;
    ein fremdes `client` in `**extra` muss wirkungslos bleiben."""
    from devices.registry import DriverRegistry

    class EinFremderMqttClient:
        """Steht stellvertretend für den echten MQTT-Client, den die Fabrik jedem
        Treiber mitgibt — dieser Test braucht keine echte MQTT-Verbindung, nur dass
        das Objekt kein `ACInfinityClient` ist."""

    registry = DriverRegistry()
    registry.discover()
    driver = registry.create(
        "ac_infinity",
        device_id="abluft-1",
        config={"dev_id": "dev-1", "port": 1},
        clock=NOW,
        client=EinFremderMqttClient(),
        database=clean_database,
    )
    assert isinstance(driver, ACInfinityDriver)
    assert isinstance(driver._client, ACInfinityClient)  # noqa: SLF001 — genau das Prüfobjekt


def test_capabilities_describe_a_stepped_but_dimmable_output(clean_database: Database) -> None:
    driver = _driver(clean_database)
    capabilities = driver.capabilities()
    assert capabilities.dimming is True
    assert capabilities.output_step == 10.0
    assert capabilities.min_output == 0.0
    assert capabilities.max_output == 100.0
    assert ControlMode.PERCENT in capabilities.control_modes


async def test_get_state_starts_at_off_before_anything_was_ever_set(
    clean_database: Database,
) -> None:
    await _konto(clean_database)
    driver = _driver(clean_database)
    assert await driver.get_state() == DeviceState()


async def test_connect_restores_the_last_known_state_from_the_database(
    clean_database: Database,
) -> None:
    """Reproduziert die Nachfrage eines Nutzers: nach einem Neustart des Backends
    baut `DeviceManager` jeden Treiber neu auf (`devices/manager.py::_load()`) — ohne
    diesen Treiber-eigenen Ausgleich fiele `_state` dabei immer auf `DeviceState()`
    (aus/0 %) zurück, selbst wenn der Lüfter tatsächlich noch auf der zuletzt von
    AutoFlower gesetzten Stufe lief. `connect()` (das `_load()` vor `get_state()`
    aufruft) muss den zuletzt in `device_state` gespeicherten Wert übernehmen."""
    await _konto(clean_database)
    async with clean_database.session_factory() as session:
        session.add(Device(id="abluft-1", name="Abluft", type="exhaust", driver_type="ac_infinity"))
        session.add(DeviceStateRow(device_id="abluft-1", power=True, output=30.0))
        await session.commit()

    driver = _driver(clean_database)
    await driver.connect()
    assert await driver.get_state() == DeviceState(power=True, output=30.0)


async def test_applying_a_percentage_rounds_to_the_nearest_step(clean_database: Database) -> None:
    await _konto(clean_database)
    driver = _driver(clean_database)
    result = await driver.set_state(DeviceState(power=True, output=67.0))
    # 67 % -> Stufe 7 (naechstgelegen), zurueckgerechnet auf 70 %.
    assert result.output == 70.0
    assert result.power is True
    assert await driver.get_state() == result


async def test_switching_off_sends_step_zero(clean_database: Database) -> None:
    await _konto(clean_database)
    driver = _driver(clean_database)
    await driver.set_state(DeviceState(power=True, output=50.0))
    result = await driver.set_state(DeviceState(power=False, output=0.0))
    assert result == DeviceState(power=False, output=0.0)


async def test_a_69_pro_controller_uses_add_dev_mode(clean_database: Database) -> None:
    """`dev-1` ist in der Mock-Kontoliste ein `devType: 11` (69 Pro, nicht AI+) — der
    Treiber muss den älteren Endpunkt nehmen, nicht `modeAndSetting` (WP-338)."""
    await _konto(clean_database)
    driver = _driver(clean_database, dev_id="dev-1")
    await driver.set_state(DeviceState(power=True, output=50.0))
    assert "/api/dev/addDevMode" in AUFGERUFENE_PFADE
    assert "/api/dev/modeAndSetting" not in AUFGERUFENE_PFADE


async def test_an_ai_plus_controller_uses_mode_and_setting(clean_database: Database) -> None:
    """Reproduziert die Ablehnung, die ein Nutzer mit seinem echten AI+-Controller
    meldete ('Something went wrong with your request'): `dev-2` ist in der
    Mock-Kontoliste ein `devType: 20` (AI+) — `addDevMode` genügt dieser
    Controller-Generation nicht, der Treiber muss `modeAndSetting` nehmen (WP-338)."""
    await _konto(clean_database)
    driver = _driver(clean_database, dev_id="dev-2")
    result = await driver.set_state(DeviceState(power=True, output=70.0))
    assert result.output == 70.0
    assert "/api/dev/modeAndSetting" in AUFGERUFENE_PFADE
    assert "/api/dev/addDevMode" not in AUFGERUFENE_PFADE


async def test_it_logs_in_once_when_no_token_is_cached_yet(clean_database: Database) -> None:
    konto = await _konto(clean_database, token=None)
    driver = _driver(clean_database)
    result = await driver.set_state(DeviceState(power=True, output=100.0))
    assert result.output == 100.0

    async with clean_database.session_factory() as session:
        aktualisiert = await session.get(ACInfinityAccount, konto.id)
        assert aktualisiert is not None
        assert aktualisiert.token == "token-abc"


async def test_it_logs_in_again_once_when_the_cached_token_is_stale(
    clean_database: Database,
) -> None:
    await _konto(clean_database, token="veraltet")
    driver = _driver(clean_database)
    result = await driver.set_state(DeviceState(power=True, output=30.0))
    assert result.output == 30.0


async def test_without_any_account_it_raises_instead_of_guessing(
    clean_database: Database,
) -> None:
    driver = _driver(clean_database)
    with pytest.raises(DeviceUnavailableError, match="Kein AC-Infinity-Konto"):
        await driver.set_state(DeviceState(power=True, output=50.0))


async def test_health_check_is_ok_when_the_controller_is_online(clean_database: Database) -> None:
    await _konto(clean_database)
    driver = _driver(clean_database)
    health = await driver.health_check()
    assert health.status == HealthStatus.OK


async def test_health_check_is_ok_even_when_the_cloud_reports_offline(
    clean_database: Database,
) -> None:
    """WP-336: ein Nutzer meldete ein frisch eingerichtetes Gerät als dauerhaft
    'nicht online', obwohl der Controller in der App lief — die genaue Bedeutung des
    `online`-Felds aus `devInfoListAll` ist nicht zuverlässig bestätigt. Es darf deshalb nicht die
    Regelung sperren: steht der Controller in der Kontoliste, gilt er als erreichbar."""
    await _konto(clean_database)
    driver = _driver(clean_database, dev_id="dev-2")
    health = await driver.health_check()
    assert health.status == HealthStatus.OK
    assert health.is_usable


async def test_health_check_is_unreachable_without_an_account(clean_database: Database) -> None:
    driver = _driver(clean_database)
    health = await driver.health_check()
    assert health.status == HealthStatus.UNREACHABLE


async def test_health_check_fails_when_the_controller_is_gone_from_the_account(
    clean_database: Database,
) -> None:
    await _konto(clean_database)
    driver = _driver(clean_database, dev_id="nicht-im-konto")
    health = await driver.health_check()
    assert health.status == HealthStatus.FAILED


def test_the_real_device_manager_wiring_passes_the_database_through(
    clean_database: Database,
) -> None:
    """Reproduziert das zweite Symptom des Benutzers: ein frisch angelegtes
    AC-Infinity-Gerät zeigte sich dauerhaft als nicht erreichbar. Ursache war
    `api/context.py::_driver_factory` — die Funktion, die `DeviceManager` beim Laden
    jedes Geräts tatsächlich aufruft (`devices/manager.py::_load`) — gab `database`
    nicht weiter, nur `create_driver()` (ein separater, ungenutzter Pfad) tat es.
    Jeder AC-Infinity-Treiber scheiterte deshalb bei jedem Start/Reload an der
    `ConfigurationError` aus dem Konstruktor, was `_load()` als `HealthStatus
    .UNREACHABLE` verbucht — genau das gemeldete Bild."""
    from api.context import _driver_factory
    from devices.registry import DriverRegistry

    class EinFremderMqttClient:
        pass

    registry = DriverRegistry()
    registry.discover()
    driver = _driver_factory(
        registry,
        "ac_infinity",
        "abluft-1",
        {"dev_id": "dev-1", "port": 1},
        NOW,
        EinFremderMqttClient(),  # type: ignore[arg-type]
        clean_database,
    )
    assert isinstance(driver, ACInfinityDriver)


async def test_two_devices_of_the_same_account_do_not_relogin_independently(
    clean_database: Database,
) -> None:
    """Beide Ports lesen dasselbe Konto — ein einmal gecachter Token reicht für beide,
    kein Treiber meldet für "sein" Gerät extra an."""
    await _konto(clean_database)
    erster = _driver(clean_database)
    zweiter = _driver(clean_database, port=2)
    await erster.set_state(DeviceState(power=True, output=20.0))
    result = await zweiter.set_state(DeviceState(power=True, output=40.0))
    assert result.output == 40.0

    async with clean_database.session_factory() as session:
        row = await session.scalar(select(ACInfinityAccount))
        assert row is not None
        assert row.token == "token-abc"


# ── WP-540: tatsächlich laufende Stufe (`speak`) ─────────────────────────────────


async def test_get_state_reads_the_actual_step_from_the_controller(
    clean_database: Database,
) -> None:
    """Der Benutzer sah am Gerät Stufe 2 (AC-Infinity-KI-Modus), AutoFlower kannte nur
    den zuletzt selbst gesetzten Wert."""
    await _konto(clean_database)
    SPEAK["wert"] = 2
    driver = _driver(clean_database)
    assert await driver.get_state() == DeviceState(power=True, output=20.0)


async def test_get_state_reports_off_when_the_controller_runs_step_zero(
    clean_database: Database,
) -> None:
    await _konto(clean_database)
    SPEAK["wert"] = 0
    driver = _driver(clean_database)
    assert await driver.get_state() == DeviceState(power=False, output=0.0)


async def test_get_state_keeps_the_last_known_value_without_speak(
    clean_database: Database,
) -> None:
    await _konto(clean_database)
    driver = _driver(clean_database)
    assert await driver.get_state() == DeviceState()  # kein `speak` → nichts geraten


async def test_get_state_keeps_the_last_known_value_when_the_cloud_fails(
    clean_database: Database,
) -> None:
    await _konto(clean_database, token="abgelaufen")  # Cloud lehnt Token ab, Login klappt nicht
    driver = ACInfinityDriver(
        device_id="abluft-1",
        config={"dev_id": "dev-1", "port": 1},
        clock=NOW,
        database=clean_database,
        ac_infinity_client=ACInfinityClient(
            transport=httpx.MockTransport(lambda _r: httpx.Response(500, text="kaputt"))
        ),
    )
    assert await driver.get_state() == DeviceState()


async def test_the_reading_is_skipped_right_after_our_own_write(
    clean_database: Database,
) -> None:
    """Die Cloud meldet den neuen Wert erst verzögert — ohne Karenz spränge der Zustand
    nach dem Schreiben kurz auf die alte Stufe zurück."""
    await _konto(clean_database)
    driver = _driver(clean_database)
    await driver.set_state(DeviceState(power=True, output=50.0))
    SPEAK["wert"] = 2
    AUFGERUFENE_PFADE.clear()
    assert await driver.get_state() == DeviceState(power=True, output=50.0)
    assert "/api/dev/getdevModeSettingList" not in AUFGERUFENE_PFADE


async def test_a_step_that_differs_from_ours_shows_up_in_the_health_detail(
    clean_database: Database,
) -> None:
    await _konto(clean_database)
    uhr = FrozenClock()
    driver = ACInfinityDriver(
        device_id="abluft-1",
        config={"dev_id": "dev-1", "port": 1},
        clock=uhr,
        database=clean_database,
        ac_infinity_client=ACInfinityClient(transport=httpx.MockTransport(_antwort)),
    )
    await driver.set_state(DeviceState(power=True, output=50.0))
    uhr.advance(600)  # Karenz vorbei
    SPEAK["wert"] = 2
    assert await driver.get_state() == DeviceState(power=True, output=20.0)
    health = await driver.health_check()
    assert health.status == HealthStatus.OK
    assert health.detail is not None and "Ist-Stufe 2" in health.detail
    assert "zuletzt gesetzten Stufe 5" in health.detail
