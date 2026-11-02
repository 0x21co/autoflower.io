"""Versionsvergleich und Update-Ermittlung für Nodes (Spec §59, WP-039a).

Der Benutzer soll sehen: `Node 01   Firmware 1.4.3   Update available: 1.5.0` — wörtlich
das Beispiel aus der Spec. Der gefährliche Fehler wäre, das aus unvergleichbaren
Versionsangaben zu **behaupten**: ein Node, dem fälschlich ein "Update" angezeigt wird, das
in Wahrheit ein Downgrade oder ein anderer Zweig ist, verliert im schlimmsten Fall sein
Fail-Safe-Verhalten beim Flashen. Darum ist das Ergebnis hier überall `bool | None` bzw.
`str | None` — `None` heisst ausdrücklich "nicht vergleichbar", nicht "kein Unterschied".
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from devices.firmware_images import ESP32_TARGETS
from devices.models import FirmwareRelease

LEGACY_KIND = "esp32"
"""Der Vorgabewert von `Node.kind` — und ein Altbestand, kein Build-Ziel (WP-209).

**Zwei Namensraeume fuer dasselbe Board.** `Node.kind` steht seit dem ersten Entwurf auf
`"esp32"` und wurde nie von etwas anderem beschrieben; Releases tragen das **Build-Ziel**
(`esp32dev`, `m5stack-atom`). Gematcht wird `FirmwareRelease.target == Node.kind`, also
traf nie etwas — sichtbar geworden ist es erst, als `scripts/firmware_seed.sh` die echten
Ziele benutzte. Vorher hatte die Oberflaeche beim Hochladen `esp32` vorausgewaehlt, und
von Hand angelegte Releases trafen zufaellig.

Ein Node mit diesem Wert kann sein echtes Ziel nicht nachtraeglich erfahren — die
Zuordnung Chip → Ziel entsteht am Kabel, und das Kabel steckt nicht mehr. Er wird darum
gegen die **Familie** gematcht. **Neue Nodes bekommen ihr Ziel beim Einrichten** und
laufen hier nicht mehr durch.
"""


def passende_ziele(kind: str) -> frozenset[str]:
    """Welche Release-Ziele zu einem Node passen (WP-209).

    Normalerweise genau eines: sein eigenes. **Fuer den Altbestand die ganze Familie** —
    ein Node mit `kind="esp32"` weiss nicht, ob in ihm ein DevKit-Chip oder ein
    Atom-PICO steckt.

    **Das ist bewusst grosszuegig, und der Preis gehoert benannt:** einem Atom Lite kann
    damit ein DevKit-Image angeboten werden, und das passt in der Pinbelegung nicht. Die
    Alternative waere, jedem bestehenden Node dauerhaft jedes Update zu verweigern — und
    das ist kein Zustand, in dem man einen Kunden laesst. Die Oberflaeche sagt darum
    dazu, dass die Zuordnung geraten ist.
    """
    if kind == LEGACY_KIND:
        return ESP32_TARGETS
    return frozenset({kind})


_VERSION_PATTERN = re.compile(r"^\d+(\.\d+)*$")


def parse_version(version: str) -> tuple[int, ...] | None:
    """Zerlegt eine rein numerische, punktgetrennte Version in vergleichbare Zahlen.

    `None` bei allem anderen (`1.4.3-beta`, `v1.4.3`, leer) — das Format ist eine
    Voraussetzung, keine Empfehlung: eine geratene Interpretation wäre hier schlimmer als
    eine fehlende Aussage.
    """
    if not _VERSION_PATTERN.match(version):
        return None
    return tuple(int(part) for part in version.split("."))


def is_newer(candidate: str, current: str) -> bool | None:
    """True/False, wenn beide Versionen vergleichbar sind, sonst `None`."""
    candidate_parsed = parse_version(candidate)
    current_parsed = parse_version(current)
    if candidate_parsed is None or current_parsed is None:
        return None
    return candidate_parsed > current_parsed


def latest_available(
    current_version: str | None, releases: Iterable[FirmwareRelease]
) -> str | None:
    """Die neueste unter den gegebenen Releases, die **nachweislich** neuer ist als
    `current_version` — oder `None`, wenn es keine gibt oder `current_version` fehlt.

    Ein Node, der sich noch nie gemeldet hat (`current_version is None`), hat nichts, wogegen
    verglichen werden könnte — "Update verfügbar" wäre hier eine Vermutung über eine
    Version, die niemand kennt.
    """
    if current_version is None:
        return None

    best_version: str | None = None
    best_parsed: tuple[int, ...] | None = None
    for release in releases:
        if is_newer(release.version, current_version) is not True:
            continue
        parsed = parse_version(release.version)
        if parsed is None:  # kann durch obige Prüfung nicht eintreten, hält mypy zufrieden
            continue
        if best_parsed is None or parsed > best_parsed:
            best_parsed = parsed
            best_version = release.version
    return best_version
