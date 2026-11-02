"""Client für die inoffizielle AC-Infinity-Cloud-API (WP-332, WP-338).

**Es gibt keine offizielle Dokumentation.** AC Infinity veröffentlicht kein API-Schema;
alles hier stammt aus unabhängigem Reverse-Engineering mehrerer Community-Projekte für
Home Assistant, Homebridge und ein CLI-Tool für den Controller 69 Pro (Quellen: WP-332).
Drei Eigenheiten, die mehrfach bestätigt sind und die diese Datei deshalb genau so
übernimmt, nicht als Vermutung:

1. **Nur HTTP, nicht HTTPS.** `www.acinfinityserver.com` beantwortet nur unverschlüsselt.
   E-Mail und Passwort gehen damit im Klartext übers Netz — eine echte Einschränkung,
   die an keiner Stelle „behoben" werden kann, weil sie am anderen Ende liegt.
2. **`appId` ist zugleich der Auth-Token und die `userId`.** Die Anmeldung liefert ein
   Feld `data.appId`; genau dieser Wert geht danach sowohl als `userId`-Parameter als
   auch als `token`-Header in jede weitere Anfrage — die API kennt intern keine
   getrennte Nutzerkennung.
3. **Erfolg/Misserfolg stehen im JSON-Feld `code`, nicht im HTTP-Status.** Ein
   fehlgeschlagener Login antwortet trotzdem mit HTTP 200; nur `code != 200` im Rumpf
   zeigt den Fehler, `msg` trägt den Grund.

**AI+/Outlet-AI-Controller sprechen ab hier ein zweites, eigenes Protokoll (WP-338).**
`addDevMode` (oben) gilt nur für die ältere Baureihe (69 Pro/Pro+). Diese
Controller-Generation (`ControllerType` bei
[dalinicus/homeassistant-acinfinity](https://github.com/dalinicus/homeassistant-acinfinity),
derselben bereits zitierten Quelle: `UIS_89_AI_PLUS`, `UIS_OUTLET_AI`,
`UIS_OUTLET_AI_PLUS` — Geräte-Typen 20/21/22) nimmt `addDevMode` nicht an. Sie brauchen
`PUT /api/dev/modeAndSetting`, einen zusätzlichen Header `minversion: 3.5`, und das Feld
`onSelfSpead` statt `onSpead` für die manuelle Stärke.

**Das Payload muss minimal sein — ein voller Einstellungssatz wird verworfen, nicht nur
ignoriert.** Ein erster Anlauf schickte den kompletten, von `getdevModeSettingList`
gemeldeten Einstellungssatz zurück (ein weit verbreitetes Muster in
Referenzimplementierungen für **Lese-Vollständigkeit**, keine bestätigte Anforderung
für **Schreib**-Anfragen) — ein Nutzer mit echtem AI+-Controller bekam dabei konsistent
`code: 999999`, `"Operation failed, please try again"`. Unabhängige, aktuelle Recherche
in derselben Referenzquelle bestätigt das zweifach: für `modeAndSetting`
([PR #154](https://github.com/dalinicus/homeassistant-acinfinity/pull/154), gemessen an
einem AIRTAP-Lüfter) und unabhängig für `addDevMode`
([Issue #157](https://github.com/dalinicus/homeassistant-acinfinity/issues/157), an
einem 69-Pro-Controller: „Enumerating all 136 `DeviceControlKey` entries … The tested
controller discards that payload."). `set_speed_ai()` schickt seitdem nur noch die
Felder, die Identität des Ports und Stärke betreffen. Siehe `set_speed_ai()`.

**Reines Cloud-Protokoll, kein Schaltweg.** Diese Datei ruft nur die HTTP-Endpunkte auf
— sie entscheidet nichts und schaltet nichts von sich aus. `set_speed()`/`set_speed_ai()`
werden ausschliesslich von `drivers/ac_infinity.py` aufgerufen, und zwar nur aus dessen
`_apply()`, die wiederum nur über `automation.gateway.ActuationGateway` erreichbar ist
(ADR-0004) — genau ein Schaltweg, diese Datei ist nur das Transportmittel darin.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from core.logging import get_logger

log = get_logger(__name__)

DEFAULT_BASE_URL = "http://www.acinfinityserver.com"
"""Unverschlüsselt, siehe Modul-Docstring — es gibt keine bestätigte HTTPS-Alternative."""

_HEADERS = {"User-Agent": "okhttp/4.12.0"}
"""Der User-Agent der offiziellen App — mehrere Reverse-Engineering-Projekte berichten,
dass die Cloud ohne ihn Anfragen ablehnt oder anders beantwortet."""

_PASSWORT_MAX_LAENGE = 25
"""Die AC-Infinity-App kürzt Passwörter serverseitig auf 25 Zeichen — ein längeres wird
sonst beim Login stillschweigend anders geprüft als beim ursprünglichen Setzen."""


class ACInfinityError(Exception):
    """Anmeldung oder Anfrage bei der AC-Infinity-Cloud abgelehnt oder nicht auswertbar.

    Deckt sowohl Netzwerkfehler (Cloud nicht erreichbar) als auch inhaltliche Ablehnung
    (falsches Passwort, Anfrage im JSON `code` verweigert) ab — für den Aufrufer ist
    „Konto funktioniert gerade nicht" in beiden Fällen dieselbe Handlung: dem Menschen
    den Grund zeigen, nichts automatisch wiederholen."""


@dataclass(frozen=True, slots=True)
class ACInfinityDevice:
    """Ein Controller, wie ihn `devInfoListAll` meldet — roh, ungeprüft gegen unser
    eigenes `Device`-Modell. Die Zuordnung zu einem `devices.models.Device` ist Sache
    des Treibers/der Einrichtung (WP-333/334), nicht dieses Clients."""

    dev_id: str
    dev_name: str
    dev_type: int
    online: bool


AI_CONTROLLER_TYPES = frozenset({20, 21, 22})
"""`devType`-Werte der AI+/Outlet-AI-Baureihe (`ControllerType.UIS_89_AI_PLUS`,
`UIS_OUTLET_AI`, `UIS_OUTLET_AI_PLUS` bei dalinicus/homeassistant-acinfinity, siehe
Modulkopf). Diese Controller brauchen `set_speed_ai()` statt `set_speed()` — der Treiber
entscheidet anhand dieser Menge, welcher Weg zu einem `dev_type` aus `list_devices()`
gehört."""


class ACInfinityClient:
    """Dünner, zustandsloser Client — hält kein Token zwischen Aufrufen fest.

    Wer den Token über mehrere Aufrufe hinweg braucht (die Anmeldung selbst ist nicht
    billig und soll nicht vor jeder Anfrage neu passieren), hält ihn selbst — das ist
    hier bewusst nicht Aufgabe des Clients, siehe `devices/ac_infinity_account.py`.
    """

    def __init__(
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_s = timeout_s
        self._transport = transport

    async def login(self, *, email: str, password: str) -> str:
        """Meldet an und liefert den Token — der zugleich die `userId` ist (siehe oben)."""
        payload = await self._post(
            "/api/user/appUserLogin",
            {"appEmail": email, "appPasswordl": password[:_PASSWORT_MAX_LAENGE]},
            log_data=False,  # Klartext-Passwort — landet nicht im Protokoll (§58).
        )
        data: dict[str, Any] = payload.get("data") or {}
        token = data.get("appId")
        if not token:
            raise ACInfinityError(
                "Keine Anmeldedaten in der Antwort — E-Mail oder Passwort vermutlich falsch."
            )
        return str(token)

    async def list_devices(self, token: str) -> list[ACInfinityDevice]:
        """Alle Controller des Kontos — Rohliste, keine Filterung nach Typ/Status."""
        payload = await self._post("/api/user/devInfoListAll", {"userId": token}, token=token)
        rows: list[dict[str, Any]] = payload.get("data") or []
        return [
            ACInfinityDevice(
                dev_id=str(row["devId"]),
                dev_name=str(row.get("devName") or row["devId"]),
                dev_type=int(row.get("devType") or 0),
                online=bool(row.get("online")),
            )
            for row in rows
            if "devId" in row
        ]

    async def set_speed(self, token: str, *, dev_id: str, port: int, speed: int) -> None:
        """Setzt die Stufe (0–10) eines Ports — für den Treiber (WP-333).

        **`modeType=2` ist Pflicht.** Ohne ihn nimmt die Cloud den Aufruf mit HTTP 200
        entgegen, ohne die Stufe zu übernehmen — mehrfach von unabhängigen
        Reverse-Engineering-Projekten bestätigt.
        `modeSetid` wird bewusst **nicht** mitgeschickt — bei älteren Controllern löst
        das Feld einen 403 aus.
        """
        stufe = max(0, min(10, speed))
        await self._post(
            "/api/dev/addDevMode",
            {
                "devId": dev_id,
                "externalPort": str(port),
                "modeType": "2",
                "onSpead": str(stufe),
            },
            token=token,
        )

    async def get_mode_settings(self, token: str, *, dev_id: str, port: int) -> dict[str, Any]:
        """Der vollständige Einstellungssatz eines Ports — Grundlage für `set_speed_ai()`.

        Die AI+-Cloud verlangt beim Schreiben (`modeAndSetting`) den **gesamten**
        Einstellungssatz zurück, nicht nur das geänderte Feld — ohne diesen Aufruf gäbe
        es nichts, das sich unverändert zurückschicken liesse.
        """
        payload = await self._post(
            "/api/dev/getdevModeSettingList", {"devId": dev_id, "port": str(port)}, token=token
        )
        data = payload.get("data")
        return data if isinstance(data, dict) else {}

    async def get_port_speed(self, token: str, *, dev_id: str, port: int) -> int | None:
        """Die **tatsächlich laufende** Stufe (0–10) eines Ports — `speak` (WP-540).

        `atType`/`onSelfSpead` aus `getdevModeSettingList` sind bei aktivem AC-Infinity-
        KI-Modus (oder anderem Programm) **nicht** der Ist-Zustand: dort meldet der Port
        „Aus“ mit einer gemerkten Stufe, während er läuft. `speak` deckt sich dagegen mit
        der Anzeige am Gerät (2026-10-03: Abluft Port 1 = 2, Ventilator Port 3 = 7).
        `None`, wenn die Cloud kein `speak` liefert — dann gilt weiter der zuletzt
        gesetzte Wert, nicht ein geratener.
        """
        daten = await self.get_mode_settings(token, dev_id=dev_id, port=port)
        wert = daten.get("speak")
        if isinstance(wert, bool) or not isinstance(wert, int | float):
            return None
        return max(0, min(10, int(wert)))

    async def set_speed_ai(self, token: str, *, dev_id: str, port: int, speed: int) -> None:
        """Setzt die Stufe (0–10) eines Ports an einem AI+/Outlet-AI-Controller.

        WP-338, zweite Nachbesserung (siehe unten) — **minimales Payload**, kein
        vollständiger Einstellungssatz mehr.

        **`onSelfSpead` ist bei dieser Controller-Generation das Feld für die manuelle
        Stärke** (nicht `onSpead`). `atType`/`modeAndSettingIdStr` werden aus dem
        **bestehenden** Modus übernommen, nicht erzwungen — Betriebsmodus ist ein
        eigenes Feld, das die App nur bei einer eigenen Handlung ändert (siehe erste
        Nachbesserung unten), nicht bei jeder Stärkeänderung.

        **Der vollständige Einstellungssatz zurückschicken war der eigentliche Fehler,
        nicht `atType`.** Ein Nutzer mit echtem AI+-Controller protokollierte nach der
        ersten Nachbesserung dieselbe Ablehnung (`code: 999999`, `"Operation failed,
        please try again"`) mit dem tatsächlich gesendeten, ~150 Felder grossen
        Formular. Unabhängige, aktuelle Recherche in derselben Referenzquelle bestätigt
        das Muster zweifach: [PR #154](https://github.com/dalinicus/homeassistant-acinfinity/pull/154)
        maß für einen AIRTAP-Lüfter denselben `code: 999999` beim vollen
        `modeAndSetting`-Aufruf und fand die funktionierende, minimale Anfrage der
        echten App (`atType`, `devId`, `port`, `modeAndSettingIdStr`, die Stärke — sonst
        nichts); [Issue #157](https://github.com/dalinicus/homeassistant-acinfinity/issues/157)
        bestätigt dasselbe unabhängig für den Nicht-AI-Pfad (`addDevMode`): „Enumerating
        all 136 `DeviceControlKey` entries … The tested controller discards that
        payload." Diese Funktion schickt jetzt nur noch die Felder, die die Stärke und
        die Identität des Ports betreffen — dieselbe Lehre wie beim Nicht-AI-Pfad
        (`set_speed()` oben), nur bei diesem zweiten Protokoll erst jetzt erkannt.

        **Stufe 0 ist ein eigener Modus, keine Stärke im An-Modus (WP-350).** Live
        beobachtet: ein Port im Modus "manuell an" (`atType: 2`), dem `onSelfSpead: 0`
        geschickt wird, lehnt die Cloud mit `code: 999999` ab - "an, aber mit Stärke
        null" ist offenbar keine gültige Kombination. Bei Stufe 0 wird darum `atType`
        auf den eigenen Aus-Modus (1) erzwungen, mit dessen `modeAndSettingIdStr`. Für
        Stufe 1-10 bleibt es beim bestehenden Verhalten (Modus aus den aktuellen
        Einstellungen übernehmen, siehe oben) - dafür gibt es bislang keinen
        gemeldeten Fehler, und Modus erzwingen hiesse, einen Schedule/Auto-Modus bei
        jeder Stärkeänderung zu überschreiben.

        **Ausnahme: der eigene Aus-Modus wird beim Einschalten verlassen (Live-Vorfall
        2026-09-15).** Genau der Aus-Modus, den diese Funktion bei Stufe 0 selbst setzt
        (siehe oben), blieb beim nächsten Einschalten unangetastet, weil „bestehenden
        Modus übernehmen" ihn wortgetreu wieder mitschickte — die Cloud nahm
        `onSelfSpead` > 0 dabei klaglos an (`code: 200`), der Port blieb aber
        tatsächlich aus: „aus, aber mit einer Stärke" ist am Gerät offenbar dieselbe
        ungültige Kombination wie umgekehrt „an mit Stärke 0" (WP-350), nur nicht von
        der Cloud abgelehnt, sondern von der Firmware stillschweigend ignoriert. Ein
        Nutzer konnte danach weder den Abluft- noch den Luftbefeuchter-Port über die
        App reaktivieren, ohne dass irgendwo ein Fehler auftauchte. Steht der
        ausgelesene Modus auf Aus, wird er beim Einschalten jetzt auf den manuellen
        An-Modus (2) gesetzt — dieselbe Fallback-Annahme, die `_aufgeloester_modus()`
        ohnehin für einen unbekannten/fehlenden Modus trifft. Ein echter
        Schedule/Auto/VPD-Modus bleibt weiterhin unangetastet, nur der Aus-Modus nicht.
        """
        stufe = max(0, min(10, speed))
        if stufe == 0:
            modus = _AT_TYPE_AUS
        else:
            rohdaten = await self.get_mode_settings(token, dev_id=dev_id, port=port)
            vorhandene_einstellungen: dict[str, Any] = dict(rohdaten.get("devSetting") or {})
            vorhandene_einstellungen.update(
                {k: v for k, v in rohdaten.items() if k != "devSetting"}
            )
            modus = _aufgeloester_modus(vorhandene_einstellungen.get("atType"))
            if modus == _AT_TYPE_AUS:
                modus = _AT_TYPE_MANUELL_AN
        form = {
            key: _als_formularwert(value)
            for key, value in {
                "devId": dev_id,
                "port": port,
                "externalPort": port,
                "atType": modus,
                "modeAndSettingIdStr": _MODE_AND_SETTING_ID_STR_JE_MODUS.get(modus, "[16,18]"),
                "onSelfSpead": stufe,
            }.items()
        }
        await self._put(
            "/api/dev/modeAndSetting", form, token=token, zusatz_header={"minversion": "3.5"}
        )

    async def _post(
        self,
        path: str,
        data: dict[str, str],
        *,
        token: str | None = None,
        log_data: bool = True,
    ) -> dict[str, Any]:
        headers = dict(_HEADERS)
        if token is not None:
            headers["token"] = token
        async with httpx.AsyncClient(timeout=self._timeout_s, transport=self._transport) as client:
            try:
                response = await client.post(f"{self._base_url}{path}", data=data, headers=headers)
            except httpx.HTTPError as fehler:
                raise ACInfinityError(f"AC Infinity ist nicht erreichbar: {fehler}") from fehler
        return self._ausgewertet(response, path=path, gesendet=data if log_data else None)

    async def _put(
        self,
        path: str,
        form: dict[str, str],
        *,
        token: str | None = None,
        zusatz_header: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """`PUT` mit den Werten in der Query, ohne Rumpf — so ruft die Referenzquelle
        `modeAndSetting` auf, und andere Formen wurden nicht bestätigt."""
        headers = dict(_HEADERS)
        if token is not None:
            headers["token"] = token
        if zusatz_header is not None:
            headers.update(zusatz_header)
        url = f"{self._base_url}{path}?{urlencode(form)}"
        async with httpx.AsyncClient(timeout=self._timeout_s, transport=self._transport) as client:
            try:
                response = await client.put(url, headers=headers)
            except httpx.HTTPError as fehler:
                raise ACInfinityError(f"AC Infinity ist nicht erreichbar: {fehler}") from fehler
        return self._ausgewertet(response, path=path, gesendet=form)

    def _ausgewertet(
        self, response: httpx.Response, *, path: str, gesendet: dict[str, str] | None
    ) -> dict[str, Any]:
        """Wertet die Antwort aus — und protokolliert bei einer Ablehnung **alles**, was
        zur Diagnose nötig ist: die gesendeten Felder (ausser bei `login`, das ein
        Klartext-Passwort trägt) und den vollen Antwortrumpf.

        **Warum das erst jetzt dazukam:** zwei aufeinanderfolgende, gut recherchierte
        Korrekturen an `set_speed_ai()` (WP-338 und dessen Nachbesserung) haben eine
        echte Ablehnung eines Nutzers mit AI+-Controller nicht beheben können, ohne dass
        eine dritte Vermutung mit derselben Unsicherheit wie die ersten beiden vertretbar
        gewesen wäre. Diese Datei hatte bis dahin **keine einzige** Protokollzeile — jede
        Diagnose war reines Rätselraten aus der (immer gleich generischen) Fehlermeldung.
        Der nächste Fehlschlag liefert jetzt die tatsächliche Anfrage und Antwort im
        Protokoll, keine weitere Vermutung.
        """
        try:
            payload = response.json()
        except ValueError as fehler:
            raise ACInfinityError("Antwort der AC-Infinity-Cloud war kein JSON.") from fehler
        if not isinstance(payload, dict):
            raise ACInfinityError("Antwort der AC-Infinity-Cloud hatte eine unerwartete Form.")
        code = payload.get("code")
        if code != 200:
            grund = payload.get("msg") or f"Code {code}"
            log.warning(
                "AC Infinity hat eine Anfrage abgelehnt",
                extra={
                    "path": path,
                    "http_status": response.status_code,
                    "code": code,
                    "msg": grund,
                    "gesendet": gesendet if gesendet is not None else "*** (Anmeldung)",
                    "antwort": payload,
                },
            )
            raise ACInfinityError(f"AC Infinity hat die Anfrage abgelehnt: {grund}")
        return payload


_AT_TYPE_AUS = 1
"""`AtType.OFF` (WP-350) — eigener Modus, nicht "manuell an mit Stärke 0"."""

_AT_TYPE_MANUELL_AN = 2
"""`AtType.ON` (manuell) — Ziel-Modus beim Einschalten aus dem Aus-Modus heraus, siehe
`set_speed_ai()`. Derselbe Wert, den `_aufgeloester_modus()` schon als Fallback für
einen unbekannten/fehlenden Modus annimmt."""


_MODE_AND_SETTING_ID_STR_JE_MODUS: dict[int, str] = {
    1: "[16,17]",  # AtType.OFF
    2: "[16,18]",  # AtType.ON (manuell)
    3: "[112,16,19,32,98,99]",  # AtType.AUTO
    4: "[16,20,21]",  # AtType.TIMER_TO_ON
    5: "[16,20,21]",  # AtType.TIMER_TO_OFF
    6: "[16,22,23,40]",  # AtType.CYCLE
    7: "[16,22,23,40]",  # AtType.SCHEDULE
    8: "[16,81,32,98,99]",  # AtType.VPD
}
"""Wörtlich aus der Referenzquelle übernommen (`automation/synthesis.py`-artige Tabelle,
dort für Regel-Trigger; hier für `atType` -> `modeAndSettingIdStr`, denselben Zweck wie
`custom_components/ac_infinity/client.py::update_ai_device_control_and_settings` bei
dalinicus/homeassistant-acinfinity). Ohne bestätigten `atType` (kein bisheriger Wert
gemeldet, oder ein unbekannter) wird der manuelle Ein-Modus angenommen — derselbe
Normalfall wie beim Nicht-AI-Pfad."""


def _aufgeloester_modus(at_type: Any) -> int:
    """Der bestehende `atType` als Zahl — ohne bestätigten Wert gilt der manuelle
    Ein-Modus als Normalfall, derselbe wie beim Nicht-AI-Pfad."""
    try:
        return int(at_type)
    except (TypeError, ValueError):
        return _AT_TYPE_MANUELL_AN


def _als_formularwert(value: Any) -> str:
    """Dieselbe Typumwandlung wie `__transfer_values` in der Referenzquelle: `None`
    wird zu `0` (die Cloud kennt kein `null`), verschachtelte Werte werden zu JSON-Text,
    `bool` zu `"true"`/`"false"` in Kleinschreibung — alles andere zu seiner Textform."""
    if value is None:
        return "0"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, dict | list):
        return json.dumps(value)
    return str(value)
