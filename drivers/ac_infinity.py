"""AC-Infinity-Treiber: ein Controller-Port als steuerbares Gerät (WP-333, WP-338).

Ein Port eines AC-Infinity-Controllers (Abluft, Umluft oder Luftbefeuchter — für AC
Infinity technisch ununterschieden, `addDevMode`/`modeAndSetting` kennen nur Port +
Stärke) über die inoffizielle Cloud-API (`drivers/_ac_infinity_client.py`, WP-332).
Welche Rolle ein Port in dieser Anlage spielt, sagt wie bei jedem anderen Treiber
`Device.role` (WP-083/266) — nicht dieser Treiber.

**Zwei Controller-Generationen, zwei Cloud-Protokolle (WP-338).** Die ältere Baureihe
(69 Pro/Pro+) versteht `addDevMode`; die neuere AI+/Outlet-AI-Baureihe lehnt das ab und
braucht `modeAndSetting` (`ACInfinityClient.set_speed_ai()`, siehe dessen Modulkopf für
die Quelle). Welcher Weg gilt, steht nicht in der `driver_config` — er wird bei jedem
`_apply()` anhand des von der Cloud gemeldeten `dev_type` entschieden, ein zusätzlicher
Aufruf von `list_devices()`. Das kostet eine Anfrage mehr pro Schaltvorgang, spart aber
eine Migration/Konfigurationsänderung für ein Feld, das sich nie ändert, solange der
Controller derselbe bleibt.

**Nutzt das eine gemeinsame Konto (WP-332), nicht eigene Zugangsdaten je Gerät.** Dafür
braucht dieser Treiber Datenbankzugriff — `api/context.py::create_driver()` gibt ihn
wie den MQTT-Client immer mit (`database=self.database`), Treiber, die ihn nicht
brauchen, ignorieren ihn genau wie beim MQTT-Client.

**Stufen statt Prozent.** AC Infinity kennt nur `onSpead`/`onSelfSpead` 0–10, kein
Prozentband. Ein Prozentwert wird beim Schreiben auf die nächste Stufe gerundet
(10-Prozent-Schritte). **`get_state()` liest die tatsächlich laufende Stufe (WP-540):**
`getdevModeSettingList` liefert pro Port `speak` — die Ist-Stufe, die mit der Anzeige am
Gerät übereinstimmt (Abluft 2, Ventilator 7 am 2026-10-03). Die früher hier stehende
Annahme „kein Weg, die aktive Stufe zu lesen“ war überholt. `atType`/`onSelfSpead` aus
derselben Antwort sind bei aktivem AC-Infinity-KI-Modus dagegen **nicht** der Ist-Zustand
und werden nicht ausgewertet. Eine Änderung in der AC-Infinity-App oder durch den
KI-Modus wird so beim nächsten Abfrage-Takt (`check_all`, 30 s) sichtbar. Fällt die Cloud
aus oder fehlt `speak`, bleibt der zuletzt bekannte Wert stehen — nie ein geratener.
Nach einem eigenen Schreibvorgang wird `speak` `_SCHREIB_KARENZ_S` lang nicht abgefragt,
weil die Cloud den neuen Wert erst verzögert meldet; sonst würde der Zustand kurz auf den
alten Wert zurückspringen. Weicht die Ist-Stufe danach von der zuletzt gesetzten ab,
steht das im Detailtext von `health_check()` („Controller regelt selbst“).

**Der letzte selbst gesetzte Wert übersteht einen Neustart (Nachbesserung).** Ohne das
würde `_open()` (siehe unten) `_state` immer auf `DeviceState()` (aus/0 %) zurücksetzen
— ein Nutzer meldete das nach einem Neustart des Backends: der Schieberegler zeigte
„0 %", obwohl der Lüfter tatsächlich weiterlief. `_open()` liest jetzt den zuletzt in
`device_state` gespeicherten Wert und übernimmt ihn als Startzustand, bevor der erste
eigene Schaltvorgang stattfindet — dieselbe Datenbank, die `DeviceManager` ohnehin für
jedes Gerät führt, hier nur zusätzlich vom Treiber selbst gelesen, weil dieser Treiber
(anders als die meisten) keine andere Quelle der Wahrheit hat.

**Kein zweiter Schaltweg.** `_apply()` ist die einzige Stelle, die `set_speed()` ruft,
und sie wird selbst nur über `BaseDriver.set_state()` erreicht — das wiederum darf laut
`devices/driver.py` nur das Actuation Gateway aufrufen (ADR-0004).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.clock import Clock
from core.database import Database
from core.errors import ConfigurationError, DeviceUnavailableError
from devices.ac_infinity_account import ACInfinityAccount
from devices.driver import BaseDriver
from devices.models import DeviceState as DeviceStateRow
from devices.registry import DriverPlugin
from devices.schemas import (
    ControlMode,
    DeviceCapabilities,
    DeviceHealth,
    DeviceState,
    HealthStatus,
)
from drivers._ac_infinity_client import AI_CONTROLLER_TYPES, ACInfinityClient, ACInfinityError

DRIVER_TYPE = "ac_infinity"
_STUFEN = 10
"""AC Infinity kennt die Stufen 0 bis 10 — elf mögliche Werte, kein Prozentband."""
_SCHREIB_KARENZ_S = 90.0
"""So lange nach einem eigenen Schreibvorgang wird `speak` nicht abgefragt (WP-540)."""


class ACInfinityDriver(BaseDriver):
    """Ein Port eines AC-Infinity-Controllers.

    Konfiguration (`driver_config`):

    | Feld | Pflicht | Bedeutung |
    |------|---------|-----------|
    | `dev_id` | ja | Controller-ID aus `GET /api/v1/ac-infinity/devices` |
    | `port` | ja | Portnummer am Controller (`externalPort`, meist 1–8) |
    """

    driver_type = DRIVER_TYPE

    def __init__(
        self,
        device_id: str,
        config: dict[str, Any],
        clock: Clock,
        database: Database | None = None,
        ac_infinity_client: ACInfinityClient | None = None,
        **extra: object,
    ) -> None:
        # **Nicht `client`.** `api/context.py::create_driver()` gibt jedem Treiber
        # `client=<der eine MQTT-Client>` mit (siehe Modulkopf) — ein Parameter namens
        # `client` hier würde den echten AC-Infinity-Client also durch den MQTT-Client
        # ersetzen, statt bei fehlender Angabe einen eigenen zu bauen. Genau das geschah
        # unbemerkt: `**extra` schluckt das fremde `client` jetzt wortlos, wie es jeder
        # Treiber tut, der das MQTT-Argument nicht braucht.
        super().__init__(device_id, config, clock, **extra)
        if database is None:
            raise ConfigurationError(
                "ACInfinityDriver braucht Datenbankzugriff für das gemeinsame Konto",
                device_id=device_id,
            )
        if "dev_id" not in config or "port" not in config:
            raise ConfigurationError(
                "ACInfinityDriver braucht 'dev_id' und 'port' in der driver_config",
                device_id=device_id,
            )
        self._database = database
        self._dev_id = str(config["dev_id"])
        self._port = int(config["port"])
        self._client = ac_infinity_client if ac_infinity_client is not None else ACInfinityClient()
        """Über den Konstruktor austauschbar — Tests spritzen hier einen Client mit
        `httpx.MockTransport` ein."""
        self._state = DeviceState()
        self._zuletzt_gesetzt_stufe: int | None = None
        self._zuletzt_geschrieben_um: datetime | None = None
        self._abweichung: str | None = None
        """Gesetzt, wenn die Ist-Stufe (`speak`) von der zuletzt selbst gesetzten abweicht."""

    # ── Fähigkeiten und Zustand ────────────────────────────────────────────────

    def capabilities(self) -> DeviceCapabilities:
        return DeviceCapabilities(
            power=True,
            dimming=True,
            output_step=100.0 / _STUFEN,
            min_output=0.0,
            max_output=100.0,
            telemetry=False,
            power_measurement=False,
            control_modes=(ControlMode.ON_OFF, ControlMode.PERCENT),
        )

    async def get_state(self) -> DeviceState:
        """Die tatsächlich laufende Stufe des Ports (WP-540), sonst der letzte bekannte Wert."""
        jetzt = self._clock.now()
        if (
            self._zuletzt_geschrieben_um is not None
            and (jetzt - self._zuletzt_geschrieben_um).total_seconds() < _SCHREIB_KARENZ_S
        ):
            return self._state
        try:
            token = await self._ensure_token()
            try:
                ist = await self._client.get_port_speed(token, dev_id=self._dev_id, port=self._port)
            except ACInfinityError:
                token = await self._relogin()
                ist = await self._client.get_port_speed(token, dev_id=self._dev_id, port=self._port)
        except (ACInfinityError, DeviceUnavailableError):
            return self._state
        if ist is None:
            return self._state
        self._state = DeviceState(power=ist > 0, output=ist * (100.0 / _STUFEN))
        gesetzt = self._zuletzt_gesetzt_stufe
        if gesetzt is not None and gesetzt != ist:
            self._abweichung = (
                f"Ist-Stufe {ist} weicht von der zuletzt gesetzten Stufe {gesetzt} ab — "
                "der Controller regelt vermutlich selbst (z. B. AC-Infinity-KI-Modus)"
            )
        else:
            self._abweichung = None
        return self._state

    async def _open(self) -> None:
        """Übernimmt den zuletzt gespeicherten Zustand als Startwert (siehe Modulkopf).

        Läuft **einmal** beim Verbindungsaufbau, vor dem ersten `get_state()` durch
        `DeviceManager._load()`. Existiert noch keine Zeile (ein gerade erst
        eingerichtetes Gerät), bleibt `_state` beim Konstruktor-Wert (aus/0 %) — dieselbe
        Annahme wie überall sonst: ein unbekannter Zustand gilt als aus, nie als an
        (`devices/manager.py::_state_from_row`)."""
        async with self._database.session_factory() as session:
            zeile = await session.get(DeviceStateRow, self.device_id)
        if zeile is not None:
            self._state = DeviceState(power=zeile.power, output=zeile.output)

    async def _apply(self, state: DeviceState) -> DeviceState:
        stufe = round(state.output / 100.0 * _STUFEN) if state.power else 0
        stufe = max(0, min(_STUFEN, stufe))

        token = await self._ensure_token()
        try:
            await self._set_speed(token, stufe)
        except ACInfinityError:
            # Ein Token kann zwischen Aufrufen ungültig geworden sein (nicht nur beim
            # ersten Zugriff) — genau wie beim Endpunkt aus WP-332 wird **einmal** neu
            # angemeldet, bevor der Fehler an den Aufrufer geht.
            token = await self._relogin()
            try:
                await self._set_speed(token, stufe)
            except ACInfinityError as fehler:
                raise DeviceUnavailableError(str(fehler), device_id=self.device_id) from fehler

        erreichter_prozent = stufe * (100.0 / _STUFEN)
        self._state = DeviceState(power=stufe > 0, output=erreichter_prozent)
        self._zuletzt_gesetzt_stufe = stufe
        self._zuletzt_geschrieben_um = self._clock.now()
        self._abweichung = None
        return self._state

    async def _set_speed(self, token: str, stufe: int) -> None:
        """Wählt den Cloud-Weg passend zur Controller-Generation (WP-338, Modulkopf).

        Der Weg hängt vom `dev_type` ab, den nur die Cloud selbst kennt — anders als
        `dev_id`/`port` steht er nicht in der `driver_config`. Ein Controller, der
        zwischen `list_devices()` und dem Setzen der Stufe aus dem Konto verschwindet,
        ist derselbe Fehlerfall wie bisher: `set_speed()` (Nicht-AI-Pfad, als Rückfall)
        meldet dann die Ablehnung der Cloud, kein geratener zweiter Fehler."""
        geraete = await self._client.list_devices(token)
        gefunden = next((g for g in geraete if g.dev_id == self._dev_id), None)
        if gefunden is not None and gefunden.dev_type in AI_CONTROLLER_TYPES:
            await self._client.set_speed_ai(
                token, dev_id=self._dev_id, port=self._port, speed=stufe
            )
        else:
            await self._client.set_speed(token, dev_id=self._dev_id, port=self._port, speed=stufe)

    async def health_check(self) -> DeviceHealth:
        try:
            token = await self._ensure_token()
            geraete = await self._client.list_devices(token)
        except (ACInfinityError, DeviceUnavailableError) as fehler:
            # `DeviceUnavailableError` kommt von `_konto()` (kein Konto eingerichtet) —
            # `health_check()` meldet laut Vertrag (`devices/driver.py`), statt zu
            # werfen, genau wie ein `ACInfinityError` aus der Cloud selbst.
            return DeviceHealth(
                status=HealthStatus.UNREACHABLE, detail=str(fehler), checked_at=self._clock.now()
            )
        gefunden = next((g for g in geraete if g.dev_id == self._dev_id), None)
        if gefunden is None:
            return DeviceHealth(
                status=HealthStatus.FAILED,
                detail=f"Controller '{self._dev_id}' nicht im AC-Infinity-Konto gefunden",
                checked_at=self._clock.now(),
            )
        # **Das `online`-Feld aus `devInfoListAll` blockiert bewusst nichts mehr
        # (WP-336).** Ein Nutzer meldete ein frisch eingerichtetes Gerät als dauerhaft
        # "nicht online", obwohl der Controller in der App lief. Bei genauerer
        # Nachrecherche: unabhängige Reverse-Engineering-Projekte ordnen ein Feld
        # namens `online` unterschiedlichen Ebenen zu (Controller **und** einzelner
        # Port, je nach Projekt) — welche Ebene `devInfoListAll` tatsächlich liefert
        # und was der Wert dort genau bedeutet, ist nicht zuverlässig bestätigt. Ein
        # Feld, dessen Bedeutung wir nicht sicher kennen, darf nicht die Regelung
        # sperren (`DeviceHealth.is_usable` schliesst `UNREACHABLE`/`FAILED` aus) —
        # das wäre eine Behauptung, keine Prüfung. Steht der Controller in der
        # Kontoliste, gilt er als erreichbar; der gemeldete Wert steht nur noch zur
        # Information im Detailtext.
        detail = f"AC Infinity meldet online={gefunden.online} für diesen Controller"
        if self._abweichung is not None:
            detail = f"{detail}; {self._abweichung}"
        return DeviceHealth(
            status=HealthStatus.OK,
            detail=detail,
            checked_at=self._clock.now(),
            last_seen_at=self._clock.now(),
        )

    # ── Das gemeinsame Konto (WP-332) ─────────────────────────────────────────

    async def _ensure_token(self) -> str:
        """Meldet nur an, wenn noch kein Token gecacht ist — dieselbe Zurückhaltung wie
        `api/v1/ac_infinity.py::_ensure_token`."""
        async with self._database.session_factory() as session:
            konto = await self._konto(session)
            if konto.token is not None:
                return konto.token
            return await self._anmelden_und_speichern(session, konto)

    async def _relogin(self) -> str:
        async with self._database.session_factory() as session:
            konto = await self._konto(session)
            return await self._anmelden_und_speichern(session, konto)

    async def _konto(self, session: AsyncSession) -> ACInfinityAccount:
        konto = await session.scalar(select(ACInfinityAccount).limit(1))
        if konto is None:
            raise DeviceUnavailableError(
                "Kein AC-Infinity-Konto eingerichtet (siehe /ac-infinity/account)",
                device_id=self.device_id,
            )
        return konto

    async def _anmelden_und_speichern(self, session: AsyncSession, konto: ACInfinityAccount) -> str:
        try:
            token = await self._client.login(email=konto.email, password=konto.password)
        except ACInfinityError as fehler:
            konto.last_error = str(fehler)
            await session.commit()
            raise DeviceUnavailableError(str(fehler), device_id=self.device_id) from fehler
        konto.token = token
        konto.token_fetched_at = self._clock.now()
        konto.last_error = None
        await session.commit()
        return token


PLUGIN = DriverPlugin(
    driver_type=DRIVER_TYPE,
    factory=ACInfinityDriver,
    version="0.1.0",
    description="AC-Infinity-Controller-Port (Lüfterstärke) über die inoffizielle Cloud-API",
    config_schema={
        "dev_id": {"type": "string", "required": True, "example": "aabbccddeeff"},
        "port": {"type": "integer", "required": True, "example": 1},
    },
)
