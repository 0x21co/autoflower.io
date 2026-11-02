"""Ein Board am Kabel: finden, beschreiben, beschreiben lassen (WP-166b2, ADR-0024).

**Der Hub flasht, nicht der Browser.** Ein ESP32 kommt per USB an den Hub, die Oberfläche
stösst den Vorgang an. Was hier steht, ist der Vertrag dafür — was ein Treiber können muss,
damit die Oberfläche ihn bedienen kann, und nichts darüber hinaus.

**Nach aussen gibt es keinen Gerätepfad.** Ein Board wird über einen `key` angesprochen, und
der ist die USB-Kennung, nicht `/dev/ttyUSB0`. Der Grund ist derselbe wie bei den Kameras
(`drivers/camera_v4l2.py`): `/dev/ttyUSB0` ist keine Eigenschaft des Boards, sondern eine
Reihenfolge — dasselbe Board an einem anderen Port heisst `/dev/ttyUSB1`, und eine
gespeicherte Zeile zeigt ins Leere. Wer den Pfad nie zu sehen bekommt, kann ihn auch nicht
aufschreiben.

**Ein Treiber, zwei Umsetzungen** (§49, CLAUDE.md §3a): `drivers/esp32_serial.py` spricht mit
echter Hardware, `drivers/esp32_simulation.py` mit einem Pseudo-Terminal, das sich wie ein
ESP32 verhält. Ohne die zweite wäre der ganze Vorgang nur mit einem Gerät auf dem Tisch
prüfbar — und damit im Gate gar nicht.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True, slots=True)
class AttachedBoard:
    """Ein Board, das gerade am Hub hängt.

    Was hier steht, ist das, was in der Oberfläche zur Auswahl steht — und es ist bewusst
    das, was **am Board** abzulesen ist, nicht was das Betriebssystem daraus gemacht hat.
    """

    key: str
    """Stabile Kennung (USB-Bus und Pfad). Überlebt einen Portwechsel nicht — aber der
    Vorgang, für den sie gilt, dauert Minuten und nicht Wochen. **Kein `/dev`-Pfad.**"""

    label: str
    """Was der Benutzer liest, z. B. „ESP32-PICO-D4 · 8c:94:df:12:b3:d4"."""

    chip: str | None = None
    mac: str | None = None
    """Die MAC. **Sie ist die Kennung, mit der ein Node vorab angelegt wird**: sie steht vor
    dem Flashen fest und ohne Zutun des Benutzers (WP-166-Spike)."""

    target: str | None = None
    """Das vermutete Build-Ziel (`esp32dev`, `m5stack-atom`) — aus dem Chip abgeleitet.
    `None` heisst „nicht sicher"; dann muss der Benutzer wählen, statt dass geraten wird und
    ein unpassendes Image auf das Board geht."""

    usable: bool = True
    note: str | None = None
    """Warum es nicht geht, wenn `usable` falsch ist. **„Ist da, aber nicht ansprechbar" ist
    eine Auskunft, „ist nicht da" wäre eine falsche** — dieselbe Haltung wie bei der
    Kamerasuche."""


@dataclass(frozen=True, slots=True)
class FlashProgress:
    written_bytes: int
    total_bytes: int
    note: str | None = None

    @property
    def percent(self) -> float:
        if self.total_bytes <= 0:
            return 0.0
        return min(100.0, 100.0 * self.written_bytes / self.total_bytes)


ProgressCallback = Callable[[FlashProgress], None]


@runtime_checkable
class BoardConsole(Protocol):
    """Eine offene serielle Verbindung zu einem Board.

    Absichtlich klein: Zeile lesen, Zeile schreiben, neu starten. Das Einrichtungsprotokoll
    aus WP-166a kennt nichts anderes, und ein Treiber, der mehr anbietet, lädt dazu ein, die
    Logik in ihn hineinzuziehen.
    """

    async def read_line(self, timeout_s: float) -> str | None:
        """Die nächste Zeile ohne Zeilenende, oder `None` bei Zeitablauf.

        **Zeitablauf ist kein Fehler.** Ein Node, der gerade nichts zu sagen hat, schweigt;
        das von einem abgezogenen Kabel zu unterscheiden ist Sache des Aufrufers, der weiss,
        worauf er wartet.
        """
        ...

    async def write_line(self, line: str) -> None: ...

    async def reset(self) -> None:
        """Setzt das Board zurück (DTR/RTS). Damit wird eine gespeicherte Konfiguration
        übernommen, ohne dass jemand den Stecker zieht."""
        ...


@runtime_checkable
class BoardAccess(Protocol):
    """Was ein Treiber können muss, damit die Oberfläche einen Node einrichten kann."""

    driver_type: str

    async def discover(self) -> list[AttachedBoard]:
        """Alle Boards am Hub. Ein Board, das sich nicht ansprechen lässt, wird **genannt**
        und als `usable=False` markiert, nicht weggelassen."""
        ...

    async def write_factory_image(
        self, key: str, image: bytes, on_progress: ProgressCallback | None = None
    ) -> None:
        """Schreibt ein Factory-Image ab Offset 0.

        Wirft `DriverError`, wenn es nicht geht — **und nimmt nichts mit**: wird während des
        Schreibens das Kabel gezogen, bekommt der schreibende Prozess einen Fehler, und der
        muss hier enden und nicht im Backend (WP-166-Spike).
        """
        ...

    def console(self, key: str) -> AbstractAsyncContextManager[BoardConsole]:
        """Öffnet die serielle Verbindung. Als Kontextmanager, damit ein abgebrochener
        Vorgang den Port nicht belegt lässt — ein belegter Port sieht beim nächsten Versuch
        aus wie ein Board, das nicht antwortet."""
        ...
