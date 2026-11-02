"""Der Gegenpart zum Einrichtungsprotokoll der Firmware (WP-166a.3 / WP-166b2).

Zwei Ebenen: das Erkennen einzelner Zeilen (reine Funktionen, ohne alles) und ein
vollständiger Einrichtungsvorgang gegen den Simulation Driver (§49). Echte Hardware kommt
hier nicht vor — sie käme nur einmal vor, nämlich auf einem Tisch, und dann nie wieder im
Gate.
"""

from __future__ import annotations

import pytest

from core.errors import DriverError
from devices.node_setup import NodeSetup, parse_mac_from_banner, parse_reply_line
from devices.provisioning import BoardConsole
from drivers.esp32_simulation import BOARD_ACCESS as SIMULATION
from drivers.esp32_simulation import reset_all


@pytest.fixture(autouse=True)
def _frische_boards() -> None:
    # Der Zustand der simulierten Boards liegt im Modul. Ein Test, der ihn stehen lässt,
    # macht den nächsten von der Reihenfolge abhängig — und das ist genau die Art Fehler,
    # die erst in CI auftritt.
    reset_all()


# ── Zeilen erkennen ──────────────────────────────────────────────────────────────────────


def test_a_line_without_the_prefix_is_not_a_reply() -> None:
    # **Der Normalfall, und kein Fehler.** Auf derselben Leitung laufen Messwerte und
    # Log-Zeilen mit; ohne diese Unterscheidung hätte ein Node, der beim Einrichten gerade
    # eine Messung ausgibt, den Vorgang verdorben.
    assert parse_reply_line("Substratfeuchte: Rohwert 2013") is None
    assert parse_reply_line("WLAN: verbunden, IP 192.168.1.77") is None
    assert parse_reply_line("") is None


def test_ok_and_err_are_told_apart() -> None:
    assert parse_reply_line("cfg> OK set node.id").kind == "ok"  # type: ignore[union-attr]
    assert parse_reply_line("cfg> ERR unbekannter Schluessel 'x'").kind == "err"  # type: ignore[union-attr]


def test_a_value_line_is_split_into_key_and_value() -> None:
    antwort = parse_reply_line("cfg> node.id=node-zelt-a")
    assert antwort is not None
    assert (antwort.kind, antwort.key, antwort.value) == ("value", "node.id", "node-zelt-a")


def test_a_value_may_contain_an_equals_sign() -> None:
    # Ein Base64-Rest oder ein Passwort mit '=' darf den Schlüssel nicht verschieben.
    antwort = parse_reply_line("cfg> mqtt.ca=abc==")
    assert antwort is not None
    assert (antwort.key, antwort.value) == ("mqtt.ca", "abc==")


def test_missing_and_problem_lines_are_told_apart() -> None:
    # `?` ist eine Auskunft („das fehlt noch"), `!` ein Widerspruch. Beides in einen Topf zu
    # werfen hiesse, einen unfertigen Node wie einen falsch konfigurierten zu behandeln.
    assert parse_reply_line("cfg> ? wifi.ssid — der Node bleibt ohne Netz").kind == "missing"  # type: ignore[union-attr]
    assert parse_reply_line("cfg> ! GPIO16 ist doppelt belegt").kind == "problem"  # type: ignore[union-attr]


def test_the_mac_is_read_from_the_banner() -> None:
    assert parse_mac_from_banner("MAC    : 8C:94:DF:12:B3:D4") == "8c:94:df:12:b3:d4"
    assert parse_mac_from_banner("Node   : node-zelt-a (Grow 001)") is None
    assert parse_mac_from_banner("MAC    : nicht gesetzt") is None


# ── Ein Vorgang gegen den Simulation Driver ──────────────────────────────────────────────


async def test_the_simulated_board_answers_the_protocol() -> None:
    async with SIMULATION.console("sim-1-1") as konsole:
        werte = await NodeSetup(konsole).read_all()
    assert "node.id" in werte
    assert werte["mqtt.port"] == "1883"


async def test_setting_values_reads_them_back() -> None:
    async with SIMULATION.console("sim-1-1") as konsole:
        report = await NodeSetup(konsole).apply(
            {
                "node.id": "node-zelt-a",
                "node.grow": "001",
                "node.source": "canopy",
                "wifi.ssid": "grow-2g",
                "mqtt.host": "192.168.1.50",
                "sensor.dht.enabled": "1",
                "ota.public_key": "04" + "a" * 128,
            }
        )
    # **Zurückgelesen, nicht bestätigt**: dass ein Wert angekommen ist, sagt der Node.
    assert report.applied["node.id"] == "node-zelt-a"
    assert report.errors == []
    assert report.missing == []
    assert report.saved is True
    assert report.ok is True


async def test_a_secret_does_not_come_back() -> None:
    async with SIMULATION.console("sim-1-1") as konsole:
        report = await NodeSetup(konsole).apply(
            {"wifi.password": "ein langes passwort"}, save=False
        )
    assert report.applied["wifi.password"] == "<gesetzt>"


async def test_a_rejected_value_does_not_stop_the_rest() -> None:
    # Sonst hinge das Ergebnis davon ab, in welcher Reihenfolge ein Wörterbuch durchlaufen
    # wird, und ein einzelner Tippfehler liesse einen Node halb eingerichtet zurück.
    async with SIMULATION.console("sim-1-2") as konsole:
        report = await NodeSetup(konsole).apply(
            {"sensor.soil.pin": "26", "node.id": "node-atom", "node.grow": "001"}, save=False
        )
    assert any("ADC2" in fehler for fehler in report.errors)
    assert report.applied["node.id"] == "node-atom"


async def test_the_simulation_refuses_adc2_like_the_firmware_does() -> None:
    # Liefe das hier durch, ginge im Simulationsmodus etwas durch, das an echter Hardware am
    # Schreibtisch funktioniert und im Betrieb schweigt — die Simulation wäre schlimmer als
    # keine.
    async with SIMULATION.console("sim-1-2") as konsole:
        report = await NodeSetup(konsole).apply({"sensor.soil.pin": "26"}, save=False)
    assert report.errors
    async with SIMULATION.console("sim-1-2") as konsole:
        report = await NodeSetup(konsole).apply({"sensor.soil.pin": "32"}, save=False)
    assert report.errors == []


async def test_check_reports_what_is_missing() -> None:
    async with SIMULATION.console("sim-1-1") as konsole:
        report = await NodeSetup(konsole).apply({}, save=False)
    assert any("ota.public_key" in eintrag for eintrag in report.missing)
    assert any("wifi.ssid" in eintrag for eintrag in report.missing)


async def test_a_saved_configuration_survives_a_reboot() -> None:
    async with SIMULATION.console("sim-1-1") as konsole:
        setup = NodeSetup(konsole)
        await setup.apply({"node.id": "node-zelt-a", "mqtt.host": "192.168.1.50"})
        mac = await setup.reboot_and_read_mac()
        assert mac == "02:00:00:00:00:01"
        assert (await setup.read_all())["node.id"] == "node-zelt-a"


async def test_an_unsaved_change_does_not_survive_a_reboot() -> None:
    # Gespeichert wird erst auf SAVE — ein halb eingegebener Zustand soll keinen Neustart
    # überleben.
    async with SIMULATION.console("sim-1-1") as konsole:
        setup = NodeSetup(konsole)
        await setup.apply({"node.id": "node-fluechtig"}, save=False)
        await setup.reboot_and_read_mac()
        assert (await setup.read_all())["node.id"] == ""


async def test_flashing_clears_the_saved_configuration() -> None:
    # Ein frisch beschriebenes Board hat einen leeren NVS — genau wie ein echtes.
    async with SIMULATION.console("sim-1-1") as konsole:
        await NodeSetup(konsole).apply({"node.id": "node-alt", "mqtt.host": "192.168.1.50"})
    await SIMULATION.write_factory_image("sim-1-1", b"\x00" * 4096)
    async with SIMULATION.console("sim-1-1") as konsole:
        assert (await NodeSetup(konsole).read_all())["node.id"] == ""


class _StummeKonsole:
    """Ein Board, das schweigt — ein Kabel ohne Firmware, oder gar keins mehr."""

    async def read_line(self, timeout_s: float) -> str | None:
        del timeout_s
        return None

    async def write_line(self, line: str) -> None:
        del line

    async def reset(self) -> None:
        return None


async def test_a_silent_board_is_an_error_not_an_empty_result() -> None:
    # Sonst läse der Aufrufer „nichts konfiguriert", wo in Wahrheit gar keine Firmware läuft.
    konsole: BoardConsole = _StummeKonsole()
    with pytest.raises(DriverError, match="antwortet nicht"):
        await NodeSetup(konsole).read_all()


async def test_the_progress_callback_reaches_a_hundred_percent() -> None:
    schritte: list[float] = []
    await SIMULATION.write_factory_image(
        "sim-1-1", b"\x00" * 1024, on_progress=lambda p: schritte.append(p.percent)
    )
    assert schritte[-1] == 100.0
    assert schritte == sorted(schritte)


# ── Was erst echte Hardware gezeigt hat (2026-09-05, NodeMCU am Hub) ─────────────────────


class _LangsamAnlaufendeKonsole:
    """Ein Board, das nach dem Zuruecksetzen erst redet und dann eine Weile taub ist.

    Genau der Ablauf eines echten ESP32: das Oeffnen der Leitung setzt ihn zurueck (DTR/RTS),
    der Bootloader-Schwall kommt sofort, und danach haengt `setup()` bis zu 20 s im
    WLAN-Verbindungsversuch, ohne die serielle Leitung zu lesen.
    """

    def __init__(self, taub_fuer_s: float = 20.0, laerm_zeilen: int = 3) -> None:
        self._laerm = ["ets Jul 29 2019 12:21:46", *(["load:0x40078000"] * laerm_zeilen)]
        self._taub_fuer_s = taub_fuer_s
        self._antwort: list[str] = []
        self._wach = False

    async def read_line(self, timeout_s: float) -> str | None:
        if self._laerm:
            return self._laerm.pop(0)
        if not self._antwort:
            return None
        # Taub ist der Node nur bis zur ersten Antwort. Danach kommt der Rest sofort — sonst
        # pruefte der Test eine Geduld, die es an echter Hardware gar nicht braucht.
        if self._wach or timeout_s >= self._taub_fuer_s:
            self._wach = True
            return self._antwort.pop(0)
        return None

    async def write_line(self, line: str) -> None:
        if line == "LIST":
            self._antwort = ["cfg> node.id=node-zelt-a", "cfg> OK list"]

    async def reset(self) -> None:
        return None


async def test_the_first_reply_may_take_longer_than_a_running_node_needs() -> None:
    # **Ohne das scheitert jeder Einrichtungsvorgang an echter Hardware.** Mit 3 s Geduld
    # lief `LIST` in das WLAN-Fenster der Firmware und meldete „Das Board antwortet nicht" —
    # ein Verdacht gegen eine Firmware, die nur beschaeftigt war.
    konsole: BoardConsole = _LangsamAnlaufendeKonsole()
    assert (await NodeSetup(konsole).read_all())["node.id"] == "node-zelt-a"


async def test_boot_noise_does_not_use_up_the_patience_for_the_first_reply() -> None:
    # Der Schwall kommt vor der Antwort. Wer die Geduld schon bei der ersten *Zeile*
    # zuruecknimmt, wartet auf die eigentliche Antwort wieder nur `timeout_s`.
    konsole: BoardConsole = _LangsamAnlaufendeKonsole(laerm_zeilen=40)
    assert (await NodeSetup(konsole).read_all())["node.id"] == "node-zelt-a"


class _GeschwaetzigeKonsole:
    """Ein Board, das nach `REBOOT` viele Zeilen schnell schickt — die MAC steht dahinter."""

    def __init__(self, zeilen_davor: int) -> None:
        self._zeilen_davor = zeilen_davor
        self._rest: list[str] = []

    async def read_line(self, timeout_s: float) -> str | None:
        del timeout_s
        return self._rest.pop(0) if self._rest else None

    async def write_line(self, line: str) -> None:
        if line == "REBOOT":
            self._rest = ["cfg> OK reboot", *(["load:0x40078000"] * self._zeilen_davor)]
            self._rest.append("MAC    : 20:50:0D:D3:37:94")

    async def reset(self) -> None:
        return None


async def test_the_mac_is_found_behind_a_long_burst_of_boot_lines() -> None:
    # **Sekunden, keine Zeilen.** Ein Abzug je Schleifendurchlauf sieht aus wie eine
    # Zeitschranke, ist aber eine Zeilenschranke: am 2026-09-05 waren die 15 s nach 1,2 s
    # aufgebraucht, und die Probe, die belegen soll, dass die Konfiguration auf *diesem*
    # Board gelandet ist, fiel still aus.
    konsole: BoardConsole = _GeschwaetzigeKonsole(zeilen_davor=40)
    assert await NodeSetup(konsole).reboot_and_read_mac() == "20:50:0d:d3:37:94"


class _NachzueglerKonsole:
    """Ein Node, der auf einen Befehl **zwei** Quittungen schickt.

    Genau so verhielt sich das Board am 2026-09-05: eine zu lange Zeile zerfiel unterwegs,
    beide Bruchstuecke wurden als unbekannte Befehle abgelehnt, und ab da war jede Antwort
    um eins verschoben.
    """

    def __init__(self) -> None:
        self._rest: list[str] = []
        self.gesehen: list[str] = []

    async def read_line(self, timeout_s: float) -> str | None:
        del timeout_s
        return self._rest.pop(0) if self._rest else None

    async def write_line(self, line: str) -> None:
        self.gesehen.append(line)
        if line.startswith("SET kaputt"):
            self._rest = ["cfg> ERR unbekannter Befehl 'AAA'", "cfg> ERR unbekannter Befehl 'BBB'"]
        elif line == "CHECK":
            self._rest = ["cfg> OK check — vollstaendig"]
        elif line == "SAVE":
            self._rest = ["cfg> OK save", "cfg> OK gespeichert — REBOOT uebernimmt sie"]
        else:
            _, schluessel, wert = line.split(" ", 2)
            self._rest = [f"cfg> {schluessel}={wert}", f"cfg> OK set {schluessel}"]

    async def reset(self) -> None:
        return None


async def test_a_stray_reply_does_not_shift_every_following_answer() -> None:
    # **Sonst quittiert der vorige Befehl den naechsten.** Am 2026-09-05 las `SAVE` auf
    # diesem Weg das `OK check` des Vorgaengers und meldete `saved=True`, ohne dass die
    # Antwort auf `SAVE` je gelesen wurde — eine Erfolgsmeldung ohne Deckung.
    konsole = _NachzueglerKonsole()
    report = await NodeSetup(konsole).apply({"kaputt": "wert", "node.id": "node-zelt-a"})
    assert report.saved is True
    assert konsole.gesehen[-1] == "SAVE"
    # Der abgelehnte Wert steht als Fehler da und nicht als „angewendet".
    assert report.errors
    assert report.applied == {"node.id": "node-zelt-a"}


async def test_an_ok_for_another_command_is_not_taken_as_this_ones() -> None:
    # Die Firmware schreibt das Verb mit (`OK set node.id`, `OK check`, `OK save`) — genau
    # dafuer. Ohne die Pruefung reicht ein einziger Nachzuegler.
    konsole = _NachzueglerKonsole()
    setup = NodeSetup(konsole)
    await setup.command("SET kaputt wert")
    antworten = await setup.command("CHECK")
    assert [a.text for a in antworten if a.kind == "ok"] == ["check — vollstaendig"]
