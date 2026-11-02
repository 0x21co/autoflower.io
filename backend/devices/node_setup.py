"""Der Gegenpart zum Einrichtungsprotokoll der Firmware (WP-166a.3 / WP-166b2).

Die Firmware antwortet seit WP-166a auf der seriellen Leitung mit Zeilen, die alle mit
`cfg> ` beginnen (`firmware/esp32/core/config_protocol.cpp`). Hier steht die andere Seite:
Zeilen erkennen, eine Konfiguration setzen, prüfen, speichern, neu starten.

**Das Präfix ist der ganze Unterschied zwischen „parsebar" und „meistens richtig".** Auf
derselben Leitung laufen die Log-Ausgaben des Nodes mit — Messwerte, WLAN-Meldungen, der
Rohwert des Feuchtesensors. Ohne die Kennzeichnung müsste dieser Code raten, was Antwort ist
und was Geplauder, und ein Node, der beim Einrichten gerade eine Messung ausgibt, hätte den
Vorgang verdorben.

**Das Parsen steht getrennt vom Sprechen** und ist ohne Hardware und ohne Simulation prüfbar:
`parse_reply_line` sieht nur einen String. Was darüber liegt, braucht eine `BoardConsole` —
und die gibt es zweimal, echt und simuliert (§49).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from core.errors import DriverError
from core.logging import get_logger
from devices.node_protocol import (
    DRAIN_TIMEOUT_S,
    FIRST_REPLY_TIMEOUT_S,
    MARKER_COMMENT,
    MARKER_ERR,
    MARKER_MISSING,
    MARKER_OK,
    MARKER_PROBLEM,
    MAX_STRAGGLERS,
    REPLY_TIMEOUT_S,
    RESPONSE_PREFIX,
    VALUE_SEPARATOR,
    expected_ack_verb,
)
from devices.provisioning import BoardConsole

log = get_logger(__name__)

CONFIG_PREFIX = RESPONSE_PREFIX
"""Beibehalten als Name, damit Aufrufer nicht umbenennen muessen. **Die Wahrheit steht in
`devices/node_protocol.py`** — dort auch die Begruendung und das Gate gegen die
Firmware-Kopfdatei (WP-186b)."""


_BANNER_MAC = re.compile(r"^MAC\s*:\s*([0-9A-Fa-f:]{17})\s*$")
_MISSING = re.compile(rf"^{re.escape(MARKER_MISSING)}\s*(.+)$")
_PROBLEM = re.compile(rf"^{re.escape(MARKER_PROBLEM)}\s*(.+)$")


@dataclass(frozen=True, slots=True)
class Reply:
    """Eine Antwortzeile der Firmware, schon ohne Präfix."""

    kind: str
    """`ok`, `err`, `value`, `missing`, `problem` oder `comment`."""

    text: str
    key: str | None = None
    value: str | None = None


def parse_reply_line(line: str) -> Reply | None:
    """Eine Zeile der seriellen Ausgabe — oder `None`, wenn sie nicht zum Protokoll gehört.

    `None` ist der Normalfall und kein Fehler: Messwerte und Log-Zeilen laufen auf derselben
    Leitung mit und sollen den Vorgang nicht stören.
    """
    if not line.startswith(CONFIG_PREFIX):
        return None
    rest = line[len(CONFIG_PREFIX) :].strip()
    if not rest:
        return None
    if rest.startswith(MARKER_OK):
        return Reply(kind="ok", text=rest[len(MARKER_OK) :].strip())
    if rest.startswith(MARKER_ERR):
        return Reply(kind="err", text=rest[len(MARKER_ERR) :].strip())
    if rest.startswith(MARKER_COMMENT):
        return Reply(kind="comment", text=rest[len(MARKER_COMMENT) :].strip())
    if (treffer := _MISSING.match(rest)) is not None:
        return Reply(kind="missing", text=treffer.group(1))
    if (treffer := _PROBLEM.match(rest)) is not None:
        return Reply(kind="problem", text=treffer.group(1))
    if VALUE_SEPARATOR in rest:
        key, _, value = rest.partition(VALUE_SEPARATOR)
        return Reply(kind="value", text=rest, key=key.strip(), value=value.strip())
    return Reply(kind="comment", text=rest)


def parse_mac_from_banner(line: str) -> str | None:
    """Die MAC aus dem Startbanner der Firmware (`MAC    : 8c:94:df:12:b3:d4`).

    **Der zweite Weg zur MAC, und er ist der wichtigere.** Vor dem Flashen liest `esptool`
    sie aus dem Chip; danach nennt sie der Node selbst. Dass beide dieselbe ergeben, ist der
    Beleg, dass das Board, das gerade gestartet ist, dasselbe ist, das eben beschrieben
    wurde — bei mehreren angesteckten Boards ist das keine Selbstverständlichkeit.
    """
    treffer = _BANNER_MAC.match(line.strip())
    return treffer.group(1).lower() if treffer is not None else None


@dataclass(slots=True)
class SetupReport:
    """Was beim Einrichten herauskam — vollständig, auch wenn etwas schiefging."""

    applied: dict[str, str] = field(default_factory=dict)
    """Schlüssel, die der Node zurückgelesen hat. **Nicht das, was geschickt wurde**: dass
    ein Wert angekommen ist, sagt der Node, nicht der Absender."""

    errors: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    saved: bool = False
    log_lines: list[str] = field(default_factory=list)
    """Alles, was über die Leitung kam — auch die Zeilen ohne Präfix. Wer hinterher fragt
    „was ist passiert?", soll es nachlesen können, statt es zu rekonstruieren."""

    @property
    def ok(self) -> bool:
        return self.saved and not self.errors


class NodeSetup:
    """Führt einen Einrichtungsvorgang über eine offene Konsole.

    **Ein Vorgang, kein Dialog.** Werte setzen, prüfen, speichern, neu starten — in dieser
    Reihenfolge und ohne Zwischenfragen. Ein Einrichten, das auf eine Antwort des Benutzers
    wartet, während das Kabel hängt, ist ein Vorgang, der abbricht, sobald jemand das
    Fenster schliesst.
    """

    def __init__(
        self,
        console: BoardConsole,
        *,
        timeout_s: float = REPLY_TIMEOUT_S,
        boot_timeout_s: float = FIRST_REPLY_TIMEOUT_S,
    ) -> None:
        self._console = console
        self._timeout_s = timeout_s
        # **Die erste Antwort darf lange auf sich warten lassen — die folgenden nicht.**
        # Das Oeffnen der seriellen Leitung setzt das Board zurueck (DTR/RTS), und danach
        # haengt die Firmware in `setup()` bis zu 20 s im WLAN-Verbindungsversuch
        # (`kWifiConnectTimeoutMs`, firmware/esp32/src/main.cpp). In dieser Zeit liest sie
        # nichts: `PollSerialConfig()` steht in `loop()`, und `loop()` laeuft noch nicht.
        #
        # Der Befehl geht dabei nicht verloren — der UART-Ringpuffer haelt ihn, und der Node
        # beantwortet ihn, sobald er dazu kommt. Am 2026-09-05 auf einem NodeMCU gemessen:
        # `LIST` sofort nach dem Oeffnen geschickt, Antwort nach 21,9 s.
        #
        # **Mit den vorherigen 3 s scheiterte darum jeder Einrichtungsvorgang an echter
        # Hardware** — mit „Das Board antwortet nicht", also einem Verdacht gegen die
        # Firmware, die in Wahrheit nur beschaeftigt war.
        self._boot_timeout_s = boot_timeout_s
        self._erste_antwort_steht_aus = True

    async def command(self, line: str, report: SetupReport | None = None) -> list[Reply]:
        """Schickt eine Zeile und sammelt die Antwort bis zum abschliessenden OK/ERR.

        Wirft `DriverError`, wenn gar keine Antwort kommt: ein Node, der auf `LIST` schweigt,
        hat entweder keine Firmware oder keine Verbindung, und beides muss der Aufrufer
        erfahren, statt eine leere Liste als „nichts konfiguriert" zu lesen.
        """
        # **Erst aufräumen, dann fragen.** Was noch auf der Leitung liegt, gehört zum
        # vorigen Befehl — und ohne diesen Schritt wandert es als Antwort auf *diesen*.
        # Ein einziger unerwarteter Nachzügler verschiebt danach jede weitere Antwort um
        # eins: am 2026-09-05 las `SAVE` dadurch das `OK check` des vorherigen Befehls und
        # meldete `saved=True`, ohne dass die Antwort auf `SAVE` je gelesen wurde. Eine
        # Erfolgsmeldung ohne Deckung ist schlimmer als ein Fehler (vgl. WP-173).
        await self._drain(report)
        await self._console.write_line(line)
        erwartet = expected_ack_verb(line)
        antworten: list[Reply] = []
        while True:
            if self._erste_antwort_steht_aus:
                geduld, hinweis = (
                    self._boot_timeout_s,
                    (
                        f" Gewartet wurde {self._boot_timeout_s:.0f} s — lange genug, dass ein "
                        "Node den Start und seinen WLAN-Versuch hinter sich hat."
                    ),
                )
            else:
                geduld, hinweis = self._timeout_s, ""
            roh = await self._console.read_line(geduld)
            if roh is None:
                raise DriverError(
                    f"Das Board antwortet nicht auf '{line.split(' ')[0]}'. Laeuft eine "
                    f"Firmware mit Einrichtungsprotokoll darauf (WP-166a)?{hinweis}"
                )
            if report is not None:
                report.log_lines.append(roh)
            antwort = parse_reply_line(roh)
            if antwort is None:
                # **Eine Zeile ist noch keine Antwort.** Nach dem Zuruecksetzen schickt der
                # ESP32 sofort seinen Bootloader-Schwall („ets Jul 29 2019", `rst:0x1`, …)
                # und danach den Banner. Wer die Geduld schon bei der ersten *Zeile*
                # zuruecknimmt, wartet auf die eigentliche Antwort wieder nur `timeout_s`
                # — und scheitert an genau demselben WLAN-Fenster wie zuvor.
                continue
            self._erste_antwort_steht_aus = False
            if antwort.kind == "ok" and antwort.text.split(" ")[0] != erwartet:
                # Eine Quittung, die zu einem anderen Befehl gehört. Die Firmware schreibt
                # das Verb mit (`OK set node.id`, `OK check`, `OK save`) — genau dafür.
                continue
            antworten.append(antwort)
            if antwort.kind in {"ok", "err"}:
                return antworten

    async def _drain(self, report: SetupReport | None) -> None:
        """Liest weg, was noch aussteht. Begrenzt, damit ein schwatzender Node nicht hängt."""
        for _ in range(MAX_STRAGGLERS):
            roh = await self._console.read_line(DRAIN_TIMEOUT_S)
            if roh is None:
                return
            if report is not None:
                report.log_lines.append(roh)

    async def apply(self, values: dict[str, str], *, save: bool = True) -> SetupReport:
        """Setzt alle Werte, prüft, speichert und startet neu.

        **Ein abgelehnter Wert bricht den Vorgang nicht ab.** Er wird vermerkt, und der Rest
        läuft weiter: sonst hinge das Ergebnis davon ab, in welcher Reihenfolge ein
        Wörterbuch durchlaufen wird, und ein einzelner Tippfehler liesse einen Node halb
        eingerichtet zurück, ohne dass jemand sieht, was noch fehlt.
        """
        report = SetupReport()
        for key, value in values.items():
            for antwort in await self.command(f"SET {key} {value}", report):
                if antwort.kind == "err":
                    report.errors.append(antwort.text)
                elif antwort.kind == "value" and antwort.key is not None:
                    report.applied[antwort.key] = antwort.value or ""

        for antwort in await self.command("CHECK", report):
            if antwort.kind == "missing":
                report.missing.append(antwort.text)
            elif antwort.kind == "problem":
                report.problems.append(antwort.text)

        if not save:
            return report
        if report.problems:
            # **Nicht speichern, was der Node selbst für widersprüchlich hält.** Er würde es
            # ohnehin ablehnen (`SAVE` prüft, WP-166a); das hier vorwegzunehmen spart eine
            # Fehlermeldung, die wie ein Fehler des Hubs aussähe.
            report.errors.append(
                "nicht gespeichert — der Node meldet Widersprueche: " + "; ".join(report.problems)
            )
            return report
        for antwort in await self.command("SAVE", report):
            if antwort.kind == "ok":
                report.saved = True
            elif antwort.kind == "err":
                report.errors.append(antwort.text)
        return report

    async def read_all(self) -> dict[str, str]:
        """Die vollständige Konfiguration des Nodes (`LIST`). Geheimnisse kommen dabei als
        `<gesetzt>`/`<leer>` zurück — die Firmware gibt sie nicht heraus (Spec §58)."""
        werte: dict[str, str] = {}
        for antwort in await self.command("LIST"):
            if antwort.kind == "value" and antwort.key is not None:
                werte[antwort.key] = antwort.value or ""
        return werte

    async def reboot_and_read_mac(self, *, timeout_s: float = 15.0) -> str | None:
        """Startet den Node neu und liest die MAC aus seinem Banner.

        **Der Beleg, dass die Einrichtung wirklich auf diesem Board gelandet ist.** Ein
        `OK gespeichert` sagt nur, dass der Node den Befehl verstanden hat; erst der Banner
        nach dem Neustart zeigt, was er tatsächlich mitgenommen hat.
        """
        await self._console.write_line("REBOOT")
        # **Gezaehlt werden Sekunden, keine Zeilen.** Ein Abzug je Schleifendurchlauf sieht
        # aus wie eine Zeitschranke, ist aber eine Zeilenschranke: ein Node, der schnell
        # redet, verbraucht das ganze Zeitbudget in Sekundenbruchteilen. Genau das passiert
        # nach `REBOOT` — der ESP32 schickt erst `cfg> OK reboot`, dann den
        # Bootloader-Schwall, und die MAC steht dahinter. Am 2026-09-05 auf einem NodeMCU
        # gemessen: 15 Zeilen in 1,2 s verbraucht, danach gab die Schleife auf und meldete
        # `None` — die Probe, die belegen soll, dass die Konfiguration auf **diesem** Board
        # gelandet ist, fiel damit still aus.
        ende = time.monotonic() + timeout_s
        while (rest := ende - time.monotonic()) > 0:
            roh = await self._console.read_line(min(1.0, rest))
            if roh is None:
                continue
            if (mac := parse_mac_from_banner(roh)) is not None:
                return mac
        return None
