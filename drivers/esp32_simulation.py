"""Ein ESP32, den es nicht gibt (Spec §49, CLAUDE.md §3a, WP-166b2).

**Ohne diesen Treiber ist die Node-Einrichtung nur mit einem Board auf dem Tisch prüfbar** —
und damit im Gate gar nicht. Er verhält sich wie ein angestecktes Board: er lässt sich
finden, nennt Chip und MAC, nimmt ein Factory-Image entgegen und spricht danach das
Einrichtungsprotokoll aus WP-166a.

**Er ist ein Stellvertreter, keine zweite Wahrheit.** Verbindlich ist, was
`firmware/esp32/core/config_protocol.cpp` und `core/node_config.cpp` tun; hier steht nur so
viel davon, wie der Hub voraussetzt. Wo die Firmware mehr prüft, prüft dieser Treiber
weniger — was er aber prüft, prüft er **gleich**: ein Analogsensor an ADC2 wird auch hier
abgewiesen, sonst liefe im Simulationsmodus etwas durch, das an echter Hardware scheitert,
und die Simulation wäre schlimmer als keine.

Was er ausdrücklich **nicht** nachbildet: den Bootmodus, die Zeit, die ein echtes Flashen
braucht, und einen abgezogenen Stecker. Das erste ist unsichtbar (esptool erledigt es über
RTS/DTR, WP-166-Spike), das zweite wäre Wartezeit ohne Erkenntnis, und das dritte lässt sich
nur an echter Hardware ehrlich prüfen.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from core.errors import DriverError
from core.logging import get_logger
from devices.provisioning import AttachedBoard, BoardConsole, FlashProgress, ProgressCallback

DRIVER_TYPE = "esp32-simulation"

log = get_logger(__name__)

# Zwei Boards, damit „mehrere angesteckt" ein geprüfter Fall ist und nicht ein gedachter.
# Die MACs sind erfunden, aber im lokal verwalteten Bereich (zweites Bit des ersten Bytes
# gesetzt) — so kann keine davon je einer echten Espressif-MAC in die Quere kommen.
_BOARDS: dict[str, dict[str, str]] = {
    "sim-1-1": {"chip": "ESP32-D0WD-V3", "mac": "02:00:00:00:00:01", "target": "esp32dev"},
    "sim-1-2": {"chip": "ESP32-PICO-D4", "mac": "02:00:00:00:00:02", "target": "m5stack-atom"},
}

# Die Schlüssel der Firmware (`firmware/esp32/core/node_config.cpp`, Feldtabelle) mit ihren
# Vorgaben. Nur die flachen — die Aktorkanäle sind indiziert und werden unten gesondert
# behandelt.
_DEFAULTS: dict[str, str] = {
    "node.id": "",
    "node.grow": "",
    "node.source": "",
    "wifi.ssid": "",
    "wifi.password": "",
    "mqtt.host": "",
    "mqtt.port": "1883",
    "mqtt.tls": "0",
    "mqtt.user": "",
    "mqtt.password": "",
    "mqtt.ca": "",
    "interval.measurement_ms": "10000",
    "interval.status_ms": "30000",
    "failsafe.timeout_s": "60",
    "fallback.light_on_s": "21600",
    "fallback.light_off_s": "79200",
    "time.utc_offset_s": "0",
    "sensor.soil.pin": "34",
    "sensor.soil.enabled": "0",
    "sensor.soil.raw_dry": "0",
    "sensor.soil.raw_wet": "0",
    "sensor.soil.samples": "16",
    "sensor.dht.enabled": "0",
    "sensor.dht.pin": "4",
    # SHT3x am I2C-Bus (WP-220). Die Vorgaben sind die Grove-Pins des M5Stack Atom Lite.
    "sensor.sht.enabled": "0",
    "sensor.sht.sda": "26",
    "sensor.sht.scl": "32",
    "sensor.weight.dout": "32",
    "sensor.weight.sck": "26",
    "sensor.weight.enabled": "0",
    "sensor.weight.raw_zero": "0",
    "sensor.weight.raw_known": "0",
    "sensor.weight.known_kg": "0",
    "sensor.weight.samples": "5",
    "ota.public_key": "",
    "actuator.count": "0",
}

_SECRETS = frozenset({"wifi.password", "mqtt.password"})

_BASE64 = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")

_PREFIX = "cfg> "


class SimulatedBoard:
    """Der Zustand eines simulierten Boards — er überlebt einen `REBOOT`, wie ein NVS."""

    def __init__(self, key: str) -> None:
        self.key = key
        self.info = _BOARDS[key]
        self.flashed: bytes | None = None
        self.saved: dict[str, str] = {}
        self.live: dict[str, str] = dict(_DEFAULTS)

    def reset(self) -> None:
        self.live = dict(_DEFAULTS) | self.saved


_STATE: dict[str, SimulatedBoard] = {}


def _board(key: str) -> SimulatedBoard:
    if key not in _BOARDS:
        raise DriverError(f"Kein simuliertes Board '{key}'")
    return _STATE.setdefault(key, SimulatedBoard(key))


def reset_all() -> None:
    """Setzt alle simulierten Boards zurück. Für Tests — ein Zustand, der zwischen zwei
    Tests hängen bleibt, macht den zweiten von der Reihenfolge abhängig."""
    _STATE.clear()


def _mask(key: str, value: str) -> str:
    if key in _SECRETS:
        return "<gesetzt>" if value else "<leer>"
    return value


def _set(board: SimulatedBoard, key: str, value: str) -> str | None:
    """Setzt einen Wert. Rückgabe: die Fehlermeldung, oder `None` bei Erfolg.

    Geprüft wird nur, was der Hub voraussetzt — siehe Modul-Kopf.
    """
    if key.startswith("actuator.") and key.count(".") == 2:
        board.live[key] = value
        index = key.split(".")[1]
        if index.isdigit():
            board.live["actuator.count"] = str(
                max(int(board.live.get("actuator.count", "0")), int(index) + 1)
            )
        return None
    if key not in _DEFAULTS:
        return f"unbekannter Schluessel '{key}'"
    # **Dieselbe Ablehnung wie in der Firmware** (WP-166a.1a). Liefe sie hier nicht, ginge im
    # Simulationsmodus durch, was an echter Hardware am Schreibtisch funktioniert und im
    # Betrieb schweigt.
    if key == "sensor.soil.pin" and (not value.isdigit() or not 32 <= int(value) <= 39):
        return (
            f"sensor.soil.pin: GPIO{value} liegt auf ADC2 und ist unbenutzbar, solange "
            "WLAN laeuft. Analogsensoren gehoeren an GPIO32-39 (ADC1)."
        )
    if key == "sensor.soil.enabled" and value == "1":
        pin = board.live.get("sensor.soil.pin", "34")
        if not pin.isdigit() or not 32 <= int(pin) <= 39:
            return f"sensor.soil.enabled: GPIO{pin} liegt nicht auf ADC1 (GPIO32-39)"
    # **Dieselben Ablehnungen wie in der Firmware** (WP-175): SCK muss ausgeben koennen, und
    # zwei Pins muessen zwei sein. Liefe das hier durch, ginge im Simulationsmodus ein
    # Aufbau durch, der an echter Hardware dauerhaft einen Anschlagwert liefert.
    if key == "sensor.weight.sck" and (
        not value.isdigit() or not (0 <= int(value) <= 33 and not 6 <= int(value) <= 11)
    ):
        return (
            f"sensor.weight.sck: GPIO{value} kann nicht ausgeben (GPIO34-39 sind reine "
            "Eingaenge). Der Takt kaeme nie am HX711 an."
        )
    if (
        key == "sensor.weight.enabled"
        and value == "1"
        and board.live.get("sensor.weight.dout") == board.live.get("sensor.weight.sck")
    ):
        return (
            "sensor.weight.enabled: DOUT und SCK liegen beide auf GPIO"
            f"{board.live.get('sensor.weight.dout')} — der HX711 braucht zwei Pins"
        )
    # **I2C ist ein Open-Drain-Bus** (WP-220): beide Leitungen muessen ausgeben koennen,
    # und zwei Leitungen muessen zwei sein. Dieselben Pruefungen wie in
    # `firmware/esp32/core/node_config.cpp` — der Simulationsweg soll dieselben Eingaben
    # ablehnen wie ein Board, sonst richtet der Assistent im Test etwas ein, was an
    # echter Hardware nicht laeuft.
    if key in ("sensor.sht.sda", "sensor.sht.scl") and (
        not value.isdigit() or not (0 <= int(value) <= 33 and not 6 <= int(value) <= 11)
    ):
        return (
            f"{key}: GPIO{value} kann nicht ausgeben. I2C ist ein Open-Drain-Bus; "
            "GPIO34-39 sind reine Eingaenge und taugen dafuer nicht."
        )
    if key == "sensor.sht.sda" and value == board.live.get("sensor.sht.scl"):
        return f"sensor.sht.sda: SDA und SCL liegen dann beide auf GPIO{value}"
    if key == "sensor.sht.scl" and value == board.live.get("sensor.sht.sda"):
        return f"sensor.sht.scl: SDA und SCL liegen dann beide auf GPIO{value}"
    if key == "sensor.sht.enabled" and value == "1" and board.live.get("sensor.dht.enabled") == "1":
        return (
            "sensor.sht.enabled: DHT22 ist schon an. Beide melden temperature und "
            "humidity — in der Anlage gewinnt still einer von beiden."
        )
    # **Ein halbes Zertifikat ist keines** (WP-223). Dieselbe Pruefung wie in
    # `firmware/esp32/core/node_config.cpp`: ein abgeschnittenes PEM hat die BEGIN-Zeile,
    # ueberlebt im NVS jedes Flashen und laesst mbedTLS Wochen spaeter mit einem
    # Base64-Fehler scheitern, waehrend der Node „Broker nicht erreichbar" meldet.
    if key == "mqtt.ca" and value:
        pem = value.replace("\\n", "\n").replace("\\r", "\r")
        if "-----BEGIN CERTIFICATE-----" not in pem:
            return "mqtt.ca: PEM erwartet (-----BEGIN CERTIFICATE-----)"
        if "-----END CERTIFICATE-----" not in pem:
            return (
                "mqtt.ca: das Zertifikat ist unvollstaendig — die Zeile "
                "-----END CERTIFICATE----- fehlt."
            )
        rumpf = pem.split("-----BEGIN CERTIFICATE-----", 1)[1].split(
            "-----END CERTIFICATE-----", 1
        )[0]
        rumpf = "".join(rumpf.split())
        if not rumpf:
            return "mqtt.ca: zwischen den beiden Marken steht kein Zertifikat"
        if any(c not in _BASE64 for c in rumpf):
            return "mqtt.ca: kein Base64 im Zertifikatsrumpf — der Wert ist beschaedigt"
        if len(rumpf) % 4 != 0:
            return (
                f"mqtt.ca: der Zertifikatsrumpf hat {len(rumpf)} Zeichen — Base64 kommt in "
                "Vierergruppen, es fehlt also etwas"
            )
    if key == "ota.public_key" and value and (len(value) != 130 or not value.startswith("04")):
        return "ota.public_key: 130 Hex-Zeichen erwartet, beginnend mit 04"
    board.live[key] = value
    return None


def _missing(board: SimulatedBoard) -> list[str]:
    fehlt = []
    if not board.live.get("node.id"):
        fehlt.append("node.id — ohne Kennung kein Topic")
    if not board.live.get("node.grow"):
        fehlt.append("node.grow — die dreistellige Grow-Nummer")
    if not board.live.get("node.source"):
        fehlt.append("node.source — die Quelle der Messwerte")
    if not board.live.get("wifi.ssid"):
        fehlt.append("wifi.ssid — der Node bleibt ohne Netz")
    if not board.live.get("mqtt.host"):
        fehlt.append("mqtt.host — der Node findet keinen Hub")
    if not board.live.get("ota.public_key"):
        fehlt.append("ota.public_key — ohne Signierschluessel kein OTA-Update")
    if all(
        board.live.get(schluessel) != "1"
        for schluessel in (
            "sensor.dht.enabled",
            "sensor.sht.enabled",
            "sensor.soil.enabled",
            "sensor.weight.enabled",
        )
    ):
        fehlt.append("kein Sensor aktiviert")
    if board.live.get("sensor.weight.enabled") == "1" and (
        board.live.get("sensor.weight.raw_zero") == board.live.get("sensor.weight.raw_known")
        or float(board.live.get("sensor.weight.known_kg") or 0) <= 0
    ):
        fehlt.append(
            "sensor.weight.raw_zero/raw_known/known_kg — die Waage ist nicht tariert und hat "
            "kein bekanntes Gewicht gesehen"
        )
    return fehlt


class SimulatedConsole:
    """Die serielle Seite eines simulierten Boards.

    Zeilen werden nicht über einen Puffer gereicht, sondern sofort erzeugt: die Antwort
    steht fest, sobald der Befehl da ist. Ein echtes Board braucht dafür Millisekunden, und
    die nachzubilden hiesse, Tests langsamer zu machen, ohne etwas zu prüfen.
    """

    def __init__(self, board: SimulatedBoard) -> None:
        self._board = board
        self._out: list[str] = []
        self._messung = 0
        self._banner()

    def _banner(self) -> None:
        b = self._board
        self._out.extend(
            [
                "",
                "── motherplant Grow Node ──────────────────────────────",
                f"MAC    : {b.info['mac']}",
                f"Node   : {b.live.get('node.id') or '<nicht gesetzt>'} "
                f"(Grow {b.live.get('node.grow') or '-'})",
                "Konfig : " + ("aus dem NVS" if b.saved else "Werkszustand"),
            ]
        )
        self._out.extend(f"fehlt  : {eintrag}" for eintrag in _missing(b))
        self._out.append("Einrichten: HELP eingeben (115200 Baud, Zeilenende senden).")
        self._out.append("──────────────────────────────────────────────────────")

    async def read_line(self, timeout_s: float) -> str | None:
        del timeout_s  # Ein simuliertes Board wartet nie.
        if self._out:
            return self._out.pop(0)
        # **Der Rohwert des Feuchtesensors laeuft mit**, wie an echter Hardware. Ohne ihn
        # waere der Abgleich in der Oberflaeche (WP-166c: „an die Luft", „ins Wasser") nur
        # mit einem Sensor am Tisch pruefbar — und damit im Gate gar nicht.
        if self._board.live.get("sensor.soil.enabled") == "1":
            self._messung += 1
            # Um einen Mittelwert schwankend, wie der rauschende ESP32-Wandler. Fest
            # ausgerechnet statt zufaellig: ein Test, der von einer Zufallszahl abhaengt,
            # schlaegt irgendwann ohne Aenderung fehl.
            rohwert = 2000 + (self._messung % 7) - 3
            return f"Substratfeuchte: Rohwert {rohwert}"
        if self._board.live.get("sensor.weight.enabled") == "1":
            self._messung += 1
            # In der Groessenordnung, die ein HX711 bei Verstaerkung 128 an einer
            # Vollbruecke aus vier 50-kg-Halbbruecken liefert — leere Waage.
            rohwert = 120000 + (self._messung % 11) * 20 - 100
            return f"Waage: Rohwert {rohwert}"
        return None

    async def write_line(self, line: str) -> None:
        befehl, _, rest = line.strip().partition(" ")
        befehl = befehl.upper()
        rest = rest.strip()
        board = self._board
        if not befehl:
            return
        if befehl == "LIST":
            self._out.extend(
                f"{_PREFIX}{key}={_mask(key, value)}" for key, value in board.live.items()
            )
            self._out.append(f"{_PREFIX}OK list")
        elif befehl == "GET":
            if rest not in board.live:
                self._out.append(f"{_PREFIX}ERR unbekannter Schluessel '{rest}'")
            else:
                self._out.append(f"{_PREFIX}{rest}={_mask(rest, board.live[rest])}")
                self._out.append(f"{_PREFIX}OK get {rest}")
        elif befehl in {"SET", "UNSET"}:
            key, _, value = rest.partition(" ")
            value = "" if befehl == "UNSET" else value.strip()
            if not key:
                self._out.append(f"{_PREFIX}ERR {befehl} braucht einen Schluessel")
            elif (fehler := _set(board, key, value)) is not None:
                self._out.append(f"{_PREFIX}ERR {fehler}")
            else:
                self._out.append(f"{_PREFIX}{key}={_mask(key, board.live[key])}")
                self._out.append(f"{_PREFIX}OK set {key}")
        elif befehl == "CHECK":
            fehlt = _missing(board)
            self._out.extend(f"{_PREFIX}? {eintrag}" for eintrag in fehlt)
            self._out.append(
                f"{_PREFIX}OK check — vollstaendig"
                if not fehlt
                else f"{_PREFIX}OK check — 0 Widersprueche, {len(fehlt)} fehlend"
            )
        elif befehl == "SAVE":
            board.saved = dict(board.live)
            self._out.append(f"{_PREFIX}OK save")
            self._out.append(f"{_PREFIX}OK gespeichert — REBOOT uebernimmt sie")
        elif befehl == "ERASE":
            board.saved = {}
            self._out.append(f"{_PREFIX}OK erase")
        elif befehl == "REBOOT":
            self._out.append(f"{_PREFIX}OK reboot")
            board.reset()
            self._banner()
        elif befehl in {"HELP", "?"}:
            self._out.append(f"{_PREFIX}# LIST GET SET UNSET CHECK SAVE ERASE REBOOT")
            self._out.append(f"{_PREFIX}OK help")
        else:
            self._out.append(f"{_PREFIX}ERR unbekannter Befehl '{befehl}'")

    async def reset(self) -> None:
        self._board.reset()
        self._banner()


class Esp32SimulationAccess:
    """Der Treiber. Dieselbe Schnittstelle wie `drivers/esp32_serial.py`."""

    driver_type = DRIVER_TYPE

    async def discover(self) -> list[AttachedBoard]:
        return [
            AttachedBoard(
                key=key,
                label=f"{info['chip']} · {info['mac']} (simuliert)",
                chip=info["chip"],
                mac=info["mac"],
                target=info["target"],
                usable=True,
                note="Simulationsmodus — kein echtes Board",
            )
            for key, info in _BOARDS.items()
        ]

    async def write_factory_image(
        self, key: str, image: bytes, on_progress: ProgressCallback | None = None
    ) -> None:
        board = _board(key)
        if not image:
            raise DriverError("Leeres Image")
        # In vier Schritten, damit ein Fortschrittsbalken etwas zu zeigen hat und der
        # Aufrufer merkt, wenn er den Rückruf falsch verdrahtet hat.
        for schritt in range(1, 5):
            if on_progress is not None:
                on_progress(FlashProgress(len(image) * schritt // 4, len(image)))
            await asyncio.sleep(0)
        board.flashed = image
        # Ein frisch geflashtes Board hat einen leeren NVS — genau wie ein echtes.
        board.saved = {}
        board.reset()
        log.info("Simuliertes Board beschrieben", extra={"board": key, "groesse": len(image)})

    @asynccontextmanager
    async def console(self, key: str) -> AsyncIterator[BoardConsole]:
        yield SimulatedConsole(_board(key))


BOARD_ACCESS = Esp32SimulationAccess()
"""Siehe `drivers/esp32_serial.py`: **nicht** `PLUGIN` — das ist der Name der Gerätetreiber."""
