"""Ein ESP32 am USB-Kabel des Hubs (WP-166b2, ADR-0024).

Der Gegenpart zu `drivers/esp32_simulation.py`: dieselbe Schnittstelle, nur mit echter
Hardware dahinter. Am 2026-09-05 mit zwei Boards gemessen (WP-166-Spike) — einem ESP32
NodeMCU (CH340, Treiber `ch341`) und einem M5Stack Atom Lite (FTDI FT2232, Treiber
`ftdi_sio`). **Beide landen auf `ttyUSB`, Major 188, Gruppe `dialout`**, eine Zugriffsregel
genuegt fuer beide (`docker/docker-compose.yml`).

**Seit WP-207 kommt ein drittes Board dazu, und das landet anders.** Der M5Stack AtomS3
Lite (ESP32-S3) hat kein externes USB-Seriell-IC — er meldet sich ueber natives USB als
CDC-ACM-Geraet, also `ttyACM`, Major 166. Die zweite `device_cgroup_rules`-Zeile dafuer
stand schon seit WP-166b2 bereit ("166 steht daneben, weil ESP32-S2/S3 ... dort
erscheinen"), nur ungenutzt — mit diesem Board wird sie es. `_ports()` unten sucht darum
von Anfang an in beiden Praefixen; das war keine vorzeitige Verallgemeinerung, sondern der
Grund fuer die Zeile, die jetzt greift.

**Gefunden wird über `/sys/class/tty`, nicht über `/dev`** — dieselbe Entscheidung wie beim
Kameratreiber (`drivers/camera_v4l2.py`), aus demselben Grund: `/dev/ttyUSB0` ist keine
Eigenschaft des Boards, sondern eine Reihenfolge. Nach aussen gibt dieser Treiber nie einen
Pfad heraus, sondern die USB-Kennung.

**esptool wird als Programm aufgerufen, nicht als Bibliothek** — dieselbe Entscheidung wie
bei `v4l2-ctl`. Seine Python-API ist zwischen zwei Hauptversionen mehrfach umgezogen; die
Kommandozeile nicht. Aufgerufen wird `python -m esptool`, damit der Name des Skripts
(`esptool.py` bis 4.x, `esptool` ab 5.x) keine Rolle spielt.
"""

from __future__ import annotations

import asyncio
import os
import re
import stat
import sys
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.errors import DriverError
from core.logging import get_logger
from devices.provisioning import AttachedBoard, BoardConsole, FlashProgress, ProgressCallback

DRIVER_TYPE = "esp32-serial"

log = get_logger(__name__)

SYSFS = Path("/sys/class/tty")

BAUD_CONSOLE = 115200
"""`monitor_speed` aus `firmware/esp32/platformio.ini`. Wer das eine ändert, ändert das
andere mit — sonst liest der Hub Buchstabensalat und meldet „das Board antwortet nicht"."""

BAUD_FLASH = 460800
"""Der erste Versuch. Schnell, und beim CH340 des NodeMCU zuverlässig.

**Aber nicht bei jedem Adapter.** Am 2026-09-05 scheiterte der M5Stack Atom Lite (FTDI,
ESP32-PICO-D4) reproduzierbar genau hier: `Changing baud rate to 460800 / Changed.` und
danach `Unable to verify flash chip connection (No serial data received.)`. Der Wechsel
gelingt, die Gegenstelle antwortet nur nicht mehr. Das sieht aus wie ein defektes Board und
ist keins — deshalb der Rückfall unten statt einer Fehlermeldung."""

BAUD_FLASH_FALLBACK = 115200
"""Der zweite Versuch, wenn der erste an der Baudrate gescheitert ist. Rund viermal langsamer
(gemessen: 78 s statt 20 s für ein Factory-Image), aber er kommt durch.

**Warum nicht gleich langsam?** Weil 20 s gegenüber 78 s der Unterschied zwischen „läuft
gerade" und „hängt" ist, wenn jemand vor dem Balken sitzt. Der Rückfall kostet den ersten
Versuch — das ist der Preis dafür, dass der Normalfall schnell bleibt."""

# Bekannte USB-Seriell-Wandler. **Die Liste entscheidet nichts** — sie macht die Anzeige
# lesbar. Ein unbekannter Wandler wird trotzdem angeboten; ob ein ESP32 dahinterhängt, sagt
# ohnehin erst `esptool`.
_ADAPTER_NAMES = {
    ("1a86", "7523"): "CH340",
    ("1a86", "55d4"): "CH9102",
    ("0403", "6001"): "FTDI FT232/FT2232",
    ("10c4", "ea60"): "CP2102",
    ("303a", "1001"): "ESP32 (USB nativ)",
}

# Aus dem Chipnamen auf das Build-Ziel. **Absichtlich unvollständig.** Ein ESP32-PICO-D4
# steckt im Atom Lite, ein ESP32-D0WD im üblichen DevKit — aber ein PICO-D4 kann auch auf
# einem anderen Board sitzen. Deshalb ist das ein Vorschlag und keine Festlegung: wo es
# nicht sicher ist, steht `None`, und der Benutzer wählt. Ein geratenes Ziel hiesse, ein
# unpassendes Image auf ein Board zu schreiben.
#
# **"ESP32-S3" ist die Ausnahme davon, seit WP-207 — absichtlich eindeutig.** Anders als
# beim PICO-D4 gibt es in diesem Katalog nur ein einziges S3-Ziel (`m5stack-atoms3`); esptool
# meldet den Chip als Familie ("ESP32-S3"), nicht als Modulvariante, und jede S3-Variante
# an diesem Hub ist bis auf Weiteres der AtomS3 Lite. Sobald ein zweites S3-Board dazukommt,
# gilt hier dieselbe Vorsicht wie beim PICO-D4: auf `None` zurueckfallen.
_CHIP_TO_TARGET = {
    "ESP32-PICO-D4": "m5stack-atom",
    "ESP32-D0WD-V3": "esp32dev",
    "ESP32-D0WDQ6": "esp32dev",
    "ESP32-D0WD": "esp32dev",
    "ESP32-S3": "m5stack-atoms3",
}

_CHIP_LINE = re.compile(r"Chip is (?P<chip>[\w\-]+)(?: \(revision (?P<rev>[^)]+)\))?")
_MAC_LINE = re.compile(r"MAC:\s*(?P<mac>(?:[0-9a-f]{2}:){5}[0-9a-f]{2})", re.IGNORECASE)
_PROGRESS = re.compile(r"\((?P<percent>\d+)\s*%\)")


@dataclass(frozen=True, slots=True)
class _Port:
    node: str
    """`ttyUSB0` — nur intern. Nach aussen geht `key`."""

    major: int
    minor: int
    key: str
    adapter: str

    @property
    def path(self) -> str:
        return f"/dev/{self.node}"


def _read(path: Path) -> str | None:
    with suppress(OSError):
        return path.read_text().strip()
    return None


def _usb_device(start: Path) -> Path:
    """Von der `tty`-Gerätedatei hinauf zum USB-Gerät mit den Kennungen.

    **Die Zahl der Ebenen ist nicht konstant, und darum wird sie nicht gezählt.** Ein
    ch341 haengt als `…/1-2/1-2:1.0/ttyUSB0` — zwei Schritte hinauf. Ein CDC-ACM-Board
    (ESP32-S2/S3 mit nativem USB) haengt als `…/1-2/1-2:1.0/tty/ttyACM0` und ein
    ftdi_sio anders als beides. Wer eine feste Zahl einsetzt, landet bei einer Bauart auf
    dem USB-**Interface**: dort gibt es kein `idVendor`, der Adaptername wird zu `":"` und
    die Seriennummer verschwindet — ohne Fehler, nur mit einer leeren Beschriftung.
    Deshalb wird gesucht, bis `idVendor` dasteht.
    """
    stelle = start
    # `/sys/devices/…` ist tief, aber nicht beliebig tief; die Schranke verhindert nur,
    # dass ein unerwarteter Aufbau bis `/` laeuft.
    for _ in range(8):
        if (stelle / "idVendor").is_file():
            return stelle
        if stelle.parent == stelle:
            break
        stelle = stelle.parent
    return start.parent


def _ports() -> list[_Port]:
    """Alle seriellen USB-Adapter, gelesen aus `/sys/class/tty`.

    In jedem Container sichtbar, ohne dass etwas eingehängt werden muss. Ein `tty` ohne
    `device/`-Verweis ist eine virtuelle Konsole und keine Hardware — die fallen hier weg.
    """
    gefunden: list[_Port] = []
    if not SYSFS.is_dir():
        return gefunden
    for eintrag in sorted(SYSFS.iterdir()):
        if not eintrag.name.startswith(("ttyUSB", "ttyACM")):
            continue
        dev = _read(eintrag / "dev")
        if dev is None or ":" not in dev:
            continue
        major, _, minor = dev.partition(":")
        usb = _usb_device((eintrag / "device").resolve())
        vendor = _read(usb / "idVendor") or ""
        product = _read(usb / "idProduct") or ""
        serial = _read(usb / "serial")
        # **Der Schlüssel ist der USB-Pfad, nicht die Seriennummer.** Die CH340-Wandler
        # tragen alle dieselbe (oder gar keine); zwei gleiche Boards wären damit ein Board.
        # Der Pfad unterscheidet sie, solange sie stecken — und länger muss er nicht halten.
        kennung = serial or usb.name
        gefunden.append(
            _Port(
                node=eintrag.name,
                major=int(major),
                minor=int(minor),
                key=f"usb-{kennung}",
                adapter=_ADAPTER_NAMES.get((vendor, product), f"{vendor}:{product}"),
            )
        )
    return gefunden


def _ensure_node(port: _Port) -> bool:
    """Legt die Gerätedatei an, falls sie im Container fehlt — wie beim Kameratreiber.

    Mit der Zugriffsregel `c 188:* rmw` (siehe `docker-compose.yml`) darf der Hub jedes
    serielle Gerät öffnen; die Datei dazu legt er sich selbst an. `False`, wenn das nicht
    geht — dann fehlt die Berechtigung, und der Aufrufer sagt das, statt es zu verschweigen.
    """
    ziel = Path(port.path)
    if ziel.exists():
        return True
    try:
        os.mknod(ziel, 0o660 | stat.S_IFCHR, os.makedev(port.major, port.minor))
    except OSError:
        return False
    return True


def _resolve(key: str) -> _Port | None:
    """Der jetzige Port zu einer Kennung. Bei **jedem** Zugriff neu — genau darin liegt der
    Unterschied zu einem gespeicherten Pfad."""
    for port in _ports():
        if port.key == key:
            return port if _ensure_node(port) else None
    return None


def _require(key: str) -> _Port:
    port = _resolve(key)
    if port is None:
        raise DriverError(
            f"Das Board '{key}' haengt nicht mehr am Hub, oder dem Hub fehlt der Zugriff auf "
            "serielle Geraete (Gruppe 'dialout', siehe docker/Dockerfile.backend)."
        )
    return port


# Woran ein Baudratenproblem zu erkennen ist. **Absichtlich eng.** Ein Rückfall auf eine
# langsamere Rate hilft nur hier; bei einem gezogenen Kabel oder einem Board im falschen
# Zustand wäre er ein zweiter, ebenso vergeblicher Versuch — und die doppelte Wartezeit vor
# derselben Fehlermeldung.
_BAUDRATE_SPUREN = (
    "unable to verify flash chip connection",
    "no serial data received",
    "invalid head of packet",
    "timed out waiting for packet header",
)


def _sieht_nach_baudrate_aus(text: str) -> bool:
    klein = text.lower()
    # Nur wenn der Wechsel ueberhaupt stattgefunden hat: davor liegt es nie an der Rate.
    if "changing baud rate" not in klein:
        return False
    return any(spur in klein for spur in _BAUDRATE_SPUREN)


async def _esptool(*args: str, timeout_s: float = 120.0) -> str:
    """Ruft esptool auf und gibt die gesammelte Ausgabe zurück.

    Wirft `DriverError` statt einer Ausnahme des Betriebssystems — auch bei Zeitablauf. **Ein
    hängendes esptool darf den Hub nicht mitnehmen**: ein Board im falschen Zustand kann
    beliebig lange schweigen, und ein Aufruf ohne Frist wäre ein Backend, das ab da nichts
    mehr tut.
    """
    prozess = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "esptool",
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        stdout, _ = await asyncio.wait_for(prozess.communicate(), timeout=timeout_s)
    except TimeoutError as error:
        prozess.kill()
        await prozess.wait()
        raise DriverError(
            f"esptool antwortet seit {timeout_s:.0f} s nicht. Kabel noch dran? "
            "Manche Boards ohne Auto-Reset brauchen BOOT gedrueckt beim Anstecken."
        ) from error
    ausgabe = stdout.decode(errors="replace")
    if prozess.returncode != 0:
        raise DriverError(f"esptool ist fehlgeschlagen:\n{ausgabe.strip()[-1500:]}")
    return ausgabe


class SerialConsole:
    """Die serielle Verbindung zu einem Board.

    pyserial blockiert; jeder Zugriff läuft darum in einem Thread. Das ist billiger als es
    klingt — ein Einrichtungsvorgang schickt ein paar Dutzend Zeilen, keine Datenströme.
    """

    def __init__(self, serial_port: Any, key: str) -> None:
        self._port = serial_port
        self._key = key

    async def read_line(self, timeout_s: float) -> str | None:
        def lesen() -> str | None:
            self._port.timeout = timeout_s
            roh: bytes = self._port.readline()
            if not roh:
                return None
            return roh.decode("utf-8", errors="replace").rstrip("\r\n")

        try:
            return await asyncio.to_thread(lesen)
        except OSError as error:
            # **Ein gezogenes Kabel ist ein Fehler dieses Vorgangs, nicht des Hubs**
            # (WP-166-Spike). Genau hier wäre er sonst nach oben durchgeschlagen.
            raise DriverError(f"Verbindung zum Board '{self._key}' verloren: {error}") from error

    async def write_line(self, line: str) -> None:
        def schreiben() -> None:
            self._port.write((line + "\n").encode())
            self._port.flush()

        try:
            await asyncio.to_thread(schreiben)
        except OSError as error:
            raise DriverError(f"Verbindung zum Board '{self._key}' verloren: {error}") from error

    async def reset(self) -> None:
        """Der Neustart über die Steuerleitungen — **kein Knopfdruck nötig**.

        Dieselbe Schaltung, über die esptool das Board in den Bootmodus versetzt
        („Hard resetting via RTS pin", WP-166-Spike): RTS zieht EN auf Masse. DTR bleibt
        dabei auf `False`, sonst zöge es zugleich GPIO0 und das Board bliebe im Bootmodus
        stehen, statt zu starten.
        """

        def zuruecksetzen() -> None:
            self._port.dtr = False
            self._port.rts = True
            self._port.rts = False

        with suppress(OSError):
            await asyncio.to_thread(zuruecksetzen)


class Esp32SerialAccess:
    """Der Treiber für echte Boards."""

    driver_type = DRIVER_TYPE

    async def discover(self) -> list[AttachedBoard]:
        gefunden: list[AttachedBoard] = []
        for port in _ports():
            if not _ensure_node(port):
                gefunden.append(
                    AttachedBoard(
                        key=port.key,
                        label=f"{port.adapter} (kein Zugriff)",
                        usable=False,
                        note=(
                            "Dem Hub fehlt der Zugriff auf serielle Geraete. Erwartet wird "
                            "die Regel 'c 188:* rmw' und die Gruppe 'dialout' "
                            "(docker/docker-compose.yml, docker/Dockerfile.backend)."
                        ),
                    )
                )
                continue
            try:
                ausgabe = await _esptool(
                    "--port", port.path, "--baud", str(BAUD_CONSOLE), "read_mac", timeout_s=30.0
                )
            except DriverError as error:
                # **Genannt, nicht verschwiegen.** „Ist da, antwortet aber nicht" ist eine
                # Auskunft — vielleicht hängt dort ein anderes Gerät am selben Adaptertyp.
                gefunden.append(
                    AttachedBoard(
                        key=port.key,
                        label=f"{port.adapter} (kein ESP32 erkannt)",
                        usable=False,
                        note=str(error)[:400],
                    )
                )
                continue
            chip_treffer = _CHIP_LINE.search(ausgabe)
            mac_treffer = _MAC_LINE.search(ausgabe)
            chip = chip_treffer.group("chip") if chip_treffer else None
            mac = mac_treffer.group("mac").lower() if mac_treffer else None
            gefunden.append(
                AttachedBoard(
                    key=port.key,
                    label=" · ".join(teil for teil in (chip, mac, port.adapter) if teil),
                    chip=chip,
                    mac=mac,
                    target=_CHIP_TO_TARGET.get(chip or ""),
                    usable=mac is not None,
                    note=None if mac is not None else "Keine MAC gelesen",
                )
            )
        return gefunden

    async def write_factory_image(
        self, key: str, image: bytes, on_progress: ProgressCallback | None = None
    ) -> None:
        port = _require(key)
        # esptool liest aus einer Datei, nicht aus stdin. Die Datei liegt im Container und
        # verschwindet mit dem Vorgang — ein Image dauerhaft abzulegen hiesse, eine zweite
        # Wahrheit neben dem Katalog zu haben.
        with tempfile.NamedTemporaryFile(suffix=".bin") as datei:
            datei.write(image)
            datei.flush()
            try:
                await self._write_flash(port, datei.name, len(image), on_progress, BAUD_FLASH)
            except DriverError as fehler:
                if not _sieht_nach_baudrate_aus(str(fehler)):
                    raise
                log.info(
                    "Flash-Baudrate zu hoch — zweiter Versuch langsamer",
                    extra={"board": key, "baud": BAUD_FLASH_FALLBACK},
                )
                if on_progress is not None:
                    on_progress(
                        FlashProgress(
                            0,
                            len(image),
                            note=(
                                f"Der Adapter kommt mit {BAUD_FLASH} Baud nicht zurecht. "
                                f"Zweiter Versuch mit {BAUD_FLASH_FALLBACK} — das dauert "
                                "etwa viermal so lange."
                            ),
                        )
                    )
                await self._write_flash(
                    port, datei.name, len(image), on_progress, BAUD_FLASH_FALLBACK
                )
        log.info(
            "Board beschrieben", extra={"board": key, "chip_port": port.node, "groesse": len(image)}
        )

    async def _write_flash(
        self,
        port: _Port,
        pfad: str,
        groesse: int,
        on_progress: ProgressCallback | None,
        baud: int,
    ) -> None:
        prozess = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "esptool",
            "--port",
            port.path,
            "--baud",
            str(baud),
            "write_flash",
            "0x0",
            pfad,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        assert prozess.stdout is not None
        gesammelt: list[str] = []
        try:
            async with asyncio.timeout(300):
                while True:
                    # Zeilenweise geht nicht: esptool schreibt den Fortschritt mit `\r` in
                    # dieselbe Zeile. Ohne das hier stünde der Balken erst am Ende auf 100 %.
                    stueck = await prozess.stdout.read(256)
                    if not stueck:
                        break
                    text = stueck.decode(errors="replace")
                    gesammelt.append(text)
                    if on_progress is not None and (treffer := _PROGRESS.findall(text)):
                        prozent = int(treffer[-1])
                        on_progress(FlashProgress(groesse * prozent // 100, groesse))
                await prozess.wait()
        except TimeoutError as error:
            prozess.kill()
            await prozess.wait()
            raise DriverError(
                "Das Schreiben dauert laenger als fuenf Minuten und wurde abgebrochen. "
                "Das Board ist danach moeglicherweise nur halb beschrieben — den Vorgang "
                "wiederholen, bevor es in Betrieb geht."
            ) from error
        if prozess.returncode != 0:
            raise DriverError(f"Schreiben fehlgeschlagen:\n{''.join(gesammelt)[-1500:]}")
        if on_progress is not None:
            on_progress(FlashProgress(groesse, groesse, note="fertig"))

    @asynccontextmanager
    async def console(self, key: str) -> AsyncIterator[BoardConsole]:
        port = _require(key)
        try:
            import serial
        except ImportError as error:  # pragma: no cover - nur ohne esptool im Image
            raise DriverError(
                "pyserial fehlt im Image. Es kommt mit esptool (backend/requirements.txt)."
            ) from error

        def oeffnen() -> Any:
            return serial.Serial(port.path, BAUD_CONSOLE, timeout=1.0)

        try:
            verbindung = await asyncio.to_thread(oeffnen)
        except Exception as error:  # pyserial wirft eigene Fehlerarten
            raise DriverError(
                f"Serielle Verbindung zu '{key}' nicht moeglich: {error}. Laeuft noch ein "
                "anderer Vorgang auf diesem Port?"
            ) from error
        try:
            yield SerialConsole(verbindung, key)
        finally:
            # **Immer schliessen, auch nach einem Fehler.** Ein belegter Port sieht beim
            # naechsten Versuch aus wie ein Board, das nicht antwortet.
            with suppress(Exception):
                await asyncio.to_thread(verbindung.close)


def diagnose() -> str | None:
    """Warum nichts gefunden wurde — in Klartext, für die Oberfläche.

    Dieselbe Rolle wie `diagnose()` im Kameratreiber: „nichts gefunden" ist die häufigste
    Antwort und die nutzloseste. Die drei Ursachen sind fast immer dieselben.
    """
    if not SYSFS.is_dir():
        return (
            "Der Hub sieht /sys/class/tty nicht. Laeuft er ueberhaupt auf dem Rechner, an "
            "dem das Kabel steckt?"
        )
    ports = _ports()
    if not ports:
        return (
            "Kein serieller USB-Adapter gefunden. Fast immer eines von dreien: ein reines "
            "Ladekabel ohne Datenadern, ein nicht eingestecktes Board, oder ein Adapter, "
            "dessen Treiber auf dem Host fehlt (ch341, ftdi_sio, cp210x)."
        )
    if not any(_ensure_node(port) for port in ports):
        return (
            f"{len(ports)} Adapter gefunden, aber kein Zugriff darauf. Es fehlt die Regel "
            "'c 188:* rmw' oder die Gruppe 'dialout' — beides in docker/."
        )
    return None


BOARD_ACCESS = Esp32SerialAccess()
"""**Nicht `PLUGIN`.** Unter diesem Namen suchen das Geraete- und das Kamera-Register ihre
Treiber; ein Board-Zugriff ist weder das eine noch das andere, und mit `PLUGIN` meldeten sie
ihn als kaputten Gerätetreiber (`core/plugins.py`, KNOWN_ATTRIBUTES)."""
