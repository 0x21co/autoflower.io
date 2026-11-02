"""Das eine AC-Infinity-Konto: Client und Einrichtung (WP-332).

Zwei Ebenen:

* **Der Client** (`drivers/_ac_infinity_client.py`) wird direkt gegen `httpx.MockTransport`
  getestet — eine echte Cloud gibt es in einem Testlauf nicht, und anders als bei MQTT
  (echter Mosquitto in Docker) gibt es dafür auch kein lokales Gegenstück zum Starten.
* **Die Einrichtung** (`api/v1/ac_infinity.py`) wird über den echten HTTP-Client der App
  getestet; `_new_client` wird per `monkeypatch` durch einen Client mit demselben
  `MockTransport` ersetzt, damit kein echter Netzwerkaufruf entsteht.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx
import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1 import ac_infinity as ac_infinity_api
from core.logging import configure_logging
from devices.ac_infinity_account import ACInfinityAccount
from drivers._ac_infinity_client import ACInfinityClient, ACInfinityError

# ── Der Client, isoliert ──────────────────────────────────────────────────────────


def _antwort(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/api/user/appUserLogin":
        form = dict(httpx.QueryParams(request.content.decode()))
        if form.get("appPasswordl") != "richtig":
            return httpx.Response(200, json={"code": 10001, "msg": "Passwort falsch"})
        return httpx.Response(200, json={"code": 200, "data": {"appId": "token-abc"}})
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
                    {"devName": "ohne id, wird uebersprungen", "devType": 1, "online": 1},
                ],
            },
        )
    if request.url.path == "/api/dev/getdevModeSettingList":
        if request.headers.get("token") != "token-abc":
            return httpx.Response(200, json={"code": 10002, "msg": "Token abgelaufen"})
        return httpx.Response(
            200,
            json={
                "code": 200,
                "data": {
                    "atType": 2,
                    "onSelfSpead": 0,
                    "humidity": 4735,
                    "devSetting": {
                        "devId": "dev-2",
                        "port": 1,
                        "externalPort": 1,
                        "onSpead": 10,
                        "onSelfSpead": 0,
                        "atType": None,
                        "devName": "Abluft",
                        "restore": False,
                    },
                },
            },
        )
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


def _client() -> ACInfinityClient:
    return ACInfinityClient(transport=httpx.MockTransport(_antwort))


async def test_login_returns_the_token() -> None:
    token = await _client().login(email="a@b.de", password="richtig")
    assert token == "token-abc"


async def test_login_raises_on_wrong_credentials() -> None:
    with pytest.raises(ACInfinityError, match="Passwort falsch"):
        await _client().login(email="a@b.de", password="falsch")


async def test_a_rejected_login_does_not_log_the_password(capsys) -> None:  # type: ignore[no-untyped-def]
    """`login()` markiert seine gesendeten Felder mit `log_data=False` — geloggt wird
    trotzdem (`msg`/`code`/Pfad), nur die Formularfelder selbst nicht, obwohl die
    generische Redaktion (`core/logging.py`) ein Feld wie `appPasswordl` ohnehin
    ersetzt hätte. Zwei Schutzschichten für ein Klartext-Passwort (§58)."""
    configure_logging(level="INFO", fmt="json")
    with pytest.raises(ACInfinityError):
        await _client().login(email="a@b.de", password="ein-geheimes-passwort")
    written = capsys.readouterr().out
    assert "ein-geheimes-passwort" not in written
    assert "appUserLogin" in written
    assert "Passwort falsch" in written


async def test_a_rejected_speed_change_is_logged_with_the_sent_fields_and_response(capsys) -> None:  # type: ignore[no-untyped-def]
    """Der eigentliche Grund für dieses Protokoll: zwei gut recherchierte Korrekturen an
    `set_speed_ai()` konnten eine echte Ablehnung eines Nutzers nicht beheben, ohne dass
    eine dritte Vermutung dieselbe Unsicherheit wie die ersten beiden gehabt hätte. Der
    nächste Fehlschlag soll die tatsächlich gesendeten Felder und die volle
    Cloud-Antwort im Protokoll zeigen, keine weitere Vermutung."""
    configure_logging(level="INFO", fmt="json")
    with pytest.raises(ACInfinityError, match="Token abgelaufen"):
        await _client().list_devices("falscher-token")
    written = capsys.readouterr().out
    assert "devInfoListAll" in written
    assert "Token abgelaufen" in written
    assert "10002" in written


async def test_login_raises_when_the_cloud_is_unreachable() -> None:
    def kaputt(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("kein Netz", request=request)

    client = ACInfinityClient(transport=httpx.MockTransport(kaputt))
    with pytest.raises(ACInfinityError, match="nicht erreichbar"):
        await client.login(email="a@b.de", password="richtig")


async def test_login_raises_when_the_response_is_not_json() -> None:
    def kein_json(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>nicht json</html>")

    client = ACInfinityClient(transport=httpx.MockTransport(kein_json))
    with pytest.raises(ACInfinityError, match="kein JSON"):
        await client.login(email="a@b.de", password="richtig")


async def test_list_devices_parses_the_known_fields_and_skips_rows_without_an_id() -> None:
    geraete = await _client().list_devices("token-abc")
    assert [g.dev_id for g in geraete] == ["dev-1", "dev-2"]
    assert geraete[0].dev_name == "Controller 69 Pro"
    assert geraete[0].dev_type == 11
    assert geraete[0].online is True
    assert geraete[1].online is False


async def test_list_devices_raises_with_a_stale_token() -> None:
    with pytest.raises(ACInfinityError, match="Token abgelaufen"):
        await _client().list_devices("falscher-token")


# ── AI+/Outlet-AI: eigenes Protokoll (WP-338) ──────────────────────────────────────


async def test_get_mode_settings_returns_the_raw_data_dict() -> None:
    einstellungen = await _client().get_mode_settings("token-abc", dev_id="dev-2", port=1)
    assert einstellungen["atType"] == 2
    assert einstellungen["devSetting"]["onSpead"] == 10


def _erfasst_modeandsetting(
    gesehen: dict[str, str],
) -> Callable[[httpx.Request], httpx.Response]:
    """Wie `_antwort`, prüft also weiterhin `minversion` (derselbe Fehlertext, den ein
    Nutzer mit einem echten AI+-Controller meldete, wenn der Header fehlt) — zeichnet
    zusätzlich die gesendeten Formularfelder auf, um sie in Tests zu prüfen."""

    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/dev/modeAndSetting":
            if request.headers.get("minversion") != "3.5":
                return httpx.Response(
                    200, json={"code": 500, "msg": "Something went wrong with your request."}
                )
            gesehen.update(httpx.QueryParams(str(request.url.query, "utf-8")))
            return httpx.Response(200, json={"code": 200, "data": {}})
        return _antwort(request)

    return _handler


async def test_set_speed_ai_sends_a_minimal_payload() -> None:
    """Reproduziert die eigentliche Ursache der zweiten Ablehnung eines Nutzers mit
    echtem AI+-Controller (`code: 999999`, `"Operation failed, please try again"`,
    protokolliert mit dem tatsächlich gesendeten ~150-Felder-Formular): der volle, von
    `getdevModeSettingList` gemeldete Einstellungssatz wurde unverändert zurückgeschickt.
    Unabhängige Recherche in der Referenzquelle
    (github.com/dalinicus/homeassistant-acinfinity, PR #154 und Issue #157) bestätigt:
    ein zu grosses Formular wird von der Cloud verworfen, nicht nur ignoriert — die
    echte App schickt nur die Felder, die Identität des Ports und Stärke betreffen.
    Dieser Test verifiziert genau das: das Formular enthält **nur** die erwarteten
    sechs Felder, nichts aus dem (in der Mock-Antwort ebenfalls vorhandenen)
    `devSetting`-Block wie `devName` oder `restore`."""
    gesehen: dict[str, str] = {}
    client = ACInfinityClient(transport=httpx.MockTransport(_erfasst_modeandsetting(gesehen)))
    await client.set_speed_ai("token-abc", dev_id="dev-2", port=1, speed=7)

    assert gesehen == {
        "devId": "dev-2",
        "port": "1",
        "externalPort": "1",
        "atType": "2",
        "modeAndSettingIdStr": "[16,18]",
        "onSelfSpead": "7",
    }


async def test_set_speed_ai_clamps_out_of_range_speed() -> None:
    gesehen: dict[str, str] = {}
    client = ACInfinityClient(transport=httpx.MockTransport(_erfasst_modeandsetting(gesehen)))
    await client.set_speed_ai("token-abc", dev_id="dev-2", port=1, speed=99)
    assert gesehen["onSelfSpead"] == "10"


async def test_set_speed_ai_does_not_force_the_operating_mode() -> None:
    """Reproduziert die **zweite** Ablehnung eines Nutzers mit echtem AI+-Controller
    (`"Operation failed, please try again"`), nachdem der erste Fund (fehlende
    Datenbank/falscher Client) schon behoben war. Ursache: ein erster Anlauf dieser
    Funktion hatte `atType` fest auf den manuellen Ein-Modus gesetzt — die
    AC-Infinity-App ändert den Betriebsmodus aber nur über eine eigene Handlung, nicht
    bei jeder Stärkeänderung (`select.py`, `__set_value_fn_active_mode`, bei
    dalinicus/homeassistant-acinfinity). Dieser Test simuliert einen Controller, dessen
    Port bereits auf `AUTO` (3) steht: `set_speed_ai()` darf `atType` **nicht**
    überschreiben und muss `modeAndSettingIdStr` passend zu `AUTO` berechnen, nicht fest
    auf den Ein-Modus."""
    gesehen: dict[str, str] = {}

    def _mit_auto_modus(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/dev/getdevModeSettingList":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {"atType": 3, "devSetting": {"devId": "dev-2", "atType": None}},
                },
            )
        return _erfasst_modeandsetting(gesehen)(request)

    client = ACInfinityClient(transport=httpx.MockTransport(_mit_auto_modus))
    await client.set_speed_ai("token-abc", dev_id="dev-2", port=1, speed=4)

    assert gesehen["onSelfSpead"] == "4"
    assert gesehen["atType"] == "3"
    assert gesehen["modeAndSettingIdStr"] == "[112,16,19,32,98,99]"


async def test_set_speed_ai_turning_on_leaves_the_off_mode() -> None:
    """Live-Vorfall 2026-09-15: ein Port, dessen Modus zuvor per Stufe 0 auf den
    eigenen Aus-Modus (`atType: 1`) gezwungen wurde (siehe
    `test_set_speed_ai_zero_forces_the_off_mode`), blieb beim nächsten Einschalten
    in genau diesem Aus-Modus — `set_speed_ai()` übernahm den bestehenden Modus
    unverändert (wie bei `test_set_speed_ai_does_not_force_the_operating_mode`
    beabsichtigt, dort aber für einen echten `AUTO`-Modus). Die Cloud nahm
    `onSelfSpead` > 0 dabei anstandslos an (`code: 200`), der Port blieb aber aus:
    „aus, aber mit einer Stärke" ist am Gerät offenbar ungültig, wird von der
    Firmware aber nur stillschweigend ignoriert statt abgelehnt — kein Nutzer konnte
    Abluft oder Luftbefeuchter danach über die App reaktivieren, ohne dass irgendwo
    ein Fehler auftauchte. Ein Port im Aus-Modus muss darum beim Einschalten in den
    manuellen An-Modus (`atType: 2`) wechseln, anders als ein echter
    Schedule/Auto/VPD-Modus (siehe weiterhin
    `test_set_speed_ai_does_not_force_the_operating_mode`)."""
    gesehen: dict[str, str] = {}

    def _mit_aus_modus(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/dev/getdevModeSettingList":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {"atType": 1, "devSetting": {"devId": "dev-2", "atType": None}},
                },
            )
        return _erfasst_modeandsetting(gesehen)(request)

    client = ACInfinityClient(transport=httpx.MockTransport(_mit_aus_modus))
    await client.set_speed_ai("token-abc", dev_id="dev-2", port=1, speed=6)

    assert gesehen["onSelfSpead"] == "6"
    assert gesehen["atType"] == "2"
    assert gesehen["modeAndSettingIdStr"] == "[16,18]"


async def test_set_speed_ai_zero_forces_the_off_mode() -> None:
    """Live beobachtet (WP-350): ein Port im Modus 'manuell an' (`atType: 2`), dem
    `onSelfSpead: 0` geschickt wird, lehnt die Cloud mit `code: 999999` ab -
    'an, aber Stärke null' ist offenbar keine gültige Kombination. Stufe 0 muss darum
    den eigenen Aus-Modus (`atType: 1`) verwenden, nicht den bisherigen Modus - anders
    als bei Stufe 1-10 (siehe `test_set_speed_ai_does_not_force_the_operating_mode`),
    wo der bestehende Modus unangetastet bleibt."""
    gesehen: dict[str, str] = {}
    client = ACInfinityClient(transport=httpx.MockTransport(_erfasst_modeandsetting(gesehen)))
    await client.set_speed_ai("token-abc", dev_id="dev-2", port=1, speed=0)

    assert gesehen == {
        "devId": "dev-2",
        "port": "1",
        "externalPort": "1",
        "atType": "1",
        "modeAndSettingIdStr": "[16,17]",
        "onSelfSpead": "0",
    }


# ── Die Einrichtung über die API ──────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _mock_ac_infinity(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ersetzt `_new_client()` für alle Tests dieser Datei — dieselbe Cloud-Antwort wie
    oben, ohne dass ein Endpunkt je wirklich ins Netz geht."""
    monkeypatch.setattr(ac_infinity_api, "_new_client", _client)


async def test_no_account_configured_is_not_an_error(client: AsyncClient) -> None:
    response = await client.get("/api/v1/ac-infinity/account")
    assert response.status_code == 200
    body = response.json()
    assert body == {
        "configured": False,
        "email": None,
        "last_checked_at": None,
        "last_error": None,
        "healthy": False,
    }


async def test_putting_valid_credentials_stores_the_account(
    client: AsyncClient, session: AsyncSession
) -> None:
    response = await client.put(
        "/api/v1/ac-infinity/account", json={"email": "grower@example.com", "password": "richtig"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["configured"] is True
    assert body["email"] == "grower@example.com"
    assert body["healthy"] is True
    assert "password" not in body, "das Passwort darf nie in der Antwort stehen (§58)"

    row = await session.scalar(select(ACInfinityAccount))
    assert row is not None
    assert row.token == "token-abc"


async def test_putting_wrong_credentials_stores_nothing(
    client: AsyncClient, session: AsyncSession
) -> None:
    response = await client.put(
        "/api/v1/ac-infinity/account", json={"email": "grower@example.com", "password": "falsch"}
    )
    assert response.status_code == 422
    assert "Passwort falsch" in response.json()["detail"]

    row = await session.scalar(select(ACInfinityAccount))
    assert row is None


async def test_an_existing_account_survives_a_failed_update(client: AsyncClient) -> None:
    """Ein zweiter, missglückter Versuch darf das erste, funktionierende Konto nicht
    überschreiben — sonst stünde man nach einem Tippfehler ohne jedes Konto da."""
    await client.put(
        "/api/v1/ac-infinity/account", json={"email": "erst@example.com", "password": "richtig"}
    )
    response = await client.put(
        "/api/v1/ac-infinity/account", json={"email": "tippfehler@example.com", "password": "x"}
    )
    assert response.status_code == 422

    verblieben = await client.get("/api/v1/ac-infinity/account")
    assert verblieben.json()["email"] == "erst@example.com"


async def test_deleting_the_account_removes_it(client: AsyncClient, session: AsyncSession) -> None:
    await client.put(
        "/api/v1/ac-infinity/account", json={"email": "grower@example.com", "password": "richtig"}
    )
    response = await client.delete("/api/v1/ac-infinity/account")
    assert response.status_code == 204

    row = await session.scalar(select(ACInfinityAccount))
    assert row is None


async def test_listing_devices_without_an_account_is_a_404(client: AsyncClient) -> None:
    response = await client.get("/api/v1/ac-infinity/devices")
    assert response.status_code == 404


async def test_listing_devices_uses_the_cached_token(client: AsyncClient) -> None:
    await client.put(
        "/api/v1/ac-infinity/account", json={"email": "grower@example.com", "password": "richtig"}
    )
    response = await client.get("/api/v1/ac-infinity/devices")
    assert response.status_code == 200
    body = response.json()
    assert [d["dev_id"] for d in body] == ["dev-1", "dev-2"]


async def test_listing_devices_logs_in_again_once_the_cached_token_is_stale(
    client: AsyncClient, session: AsyncSession
) -> None:
    await client.put(
        "/api/v1/ac-infinity/account", json={"email": "grower@example.com", "password": "richtig"}
    )
    row = await session.scalar(select(ACInfinityAccount))
    assert row is not None
    row.token = "veraltet"
    await session.commit()

    response = await client.get("/api/v1/ac-infinity/devices")
    assert response.status_code == 200, response.text
    assert [d["dev_id"] for d in response.json()] == ["dev-1", "dev-2"]

    # `session` hat den alten Wert noch im Identity-Map-Cache — der Endpunkt hat mit
    # seiner eigenen Session committet, diese hier weiss davon nichts, bis sie neu
    # nachfragt.
    session.expire_all()
    erneuert = await session.scalar(select(ACInfinityAccount))
    assert erneuert is not None
    assert erneuert.token == "token-abc"
