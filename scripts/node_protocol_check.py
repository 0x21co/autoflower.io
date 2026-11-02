#!/usr/bin/env python3
"""Hält die drei Fassungen der Protokoll-Grammatik zusammen (WP-186b, ADR-0026).

    python3 scripts/node_protocol_check.py            # prüfen (Rückgabewert zählt)
    python3 scripts/node_protocol_check.py --write     # die TypeScript-Fassung neu erzeugen

Seit ADR-0026 gibt es **drei** Abspieler des Einrichtungsprotokolls: die Firmware (C++), das
Backend (Python) und der Browser des Kunden über Web Serial (TypeScript). Die Grammatik steht
in `backend/devices/node_protocol.py`; hier stehen die zwei Gates, die verhindern, dass die
anderen beiden davon abdriften.

**Warum ein Gate und nicht ein gemeinsamer Import.** Die Datei müsste in beiden
Docker-Build-Kontexten liegen, und sie liegt in keinem: `Dockerfile.frontend` kopiert nur
`frontend/`, und `.dockerignore` schliesst `docs` aus. Ein Import über die Ordnergrenze wäre
also im Image nicht da — und der Fehler fiele erst beim Bauen des Produktions-Images auf,
nicht im Entwicklungsstand. Darum: eine Quelle, eine **erzeugte und eingecheckte** Fassung
daneben, und ein Vergleich, der scheitert, wenn jemand nur eine von beiden anfasst.

Dieselbe Sorte Absicherung wie `scripts/compose_env_check.py`: dort erreicht eine Einstellung
den Container nie, hier läuft eine Grammatik auseinander — beides sieht richtig aus und ist es
nicht.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
QUELLE = WURZEL / "backend" / "devices" / "node_protocol.py"
FIRMWARE_HEADER = WURZEL / "firmware" / "esp32" / "core" / "config_protocol.h"
TS_ZIEL = WURZEL / "frontend" / "lib" / "nodeProtocol.ts"

sys.path.insert(0, str(WURZEL / "backend"))
from devices import node_protocol as proto  # noqa: E402

def js(wert: str) -> str:
    """Eine Zeichenkette als TypeScript-Literal — doppelte Anfuehrungszeichen, wie Prettier."""
    return json.dumps(wert, ensure_ascii=False)


ERZEUGT_HINWEIS = "// ERZEUGT von scripts/node_protocol_check.py — nicht von Hand ändern."


def firmware_prefix() -> str | None:
    """Das Präfix, wie die Firmware es schreibt — oder `None`, wenn die Zeile fehlt.

    `None` ist ausdrücklich **kein** stiller Erfolg: ein umbenanntes `kConfigResponsePrefix`
    ist genau der Fall, den dieses Gate fangen soll. Wer hier `return ""` schriebe, hätte ein
    Gate, das nach einer Umbenennung für immer grün ist — dieselbe Falle wie die
    Zielnamen-Prüfung in WP-166b1, die stillschweigend ausfiel.
    """
    if not FIRMWARE_HEADER.is_file():
        return None
    muster = re.compile(r'kConfigResponsePrefix\s*=\s*"([^"]*)"')
    for zeile in FIRMWARE_HEADER.read_text(encoding="utf-8").splitlines():
        if (treffer := muster.search(zeile)) is not None:
            return treffer.group(1)
    return None


def ts_fassung() -> str:
    """Die TypeScript-Fassung der Grammatik, aus der Python-Quelle erzeugt."""
    # **Doppelte Anfuehrungszeichen und unquotete Schluessel** — nicht Geschmack, sondern
    # die Prettier-Regeln des Frontends (`singleQuote: false`, `quoteProps` als Vorgabe
    # "as-needed"). Eine erzeugte Datei, die `prettier --check` nicht besteht, macht das
    # Gate des Frontends rot und sieht dabei aus wie ein Formatierungsfehler des Menschen.
    overrides = "\n".join(
        f"  {schluessel}: {js(wert)},"
        for schluessel, wert in sorted(proto.ACK_VERB_OVERRIDES.items())
    )
    return f'''{ERZEUGT_HINWEIS}
//
// Quelle: backend/devices/node_protocol.py · Gate: scripts/node_protocol_check.py
// Warum es diese Datei gibt und nicht einen gemeinsamen Import, steht im Gate.
//
// **Hier steht die Grammatik, nicht die Reihenfolge.** Der Ablauf eines
// Einrichtungsvorgangs (SET* -> CHECK -> SAVE, ausser bei Widersprüchen) ist
// Kontrollfluss und bleibt Code; zusammengehalten wird er von dem aufgezeichneten
// Gespräch in backend/tests/fixtures/node_setup_conversation.json, das dieser
// Abspieler und der in Python beide reproduzieren müssen.

/** Jede Protokollzeile der Firmware beginnt damit. Alles andere ist Geplauder. */
export const RESPONSE_PREFIX = {js(proto.RESPONSE_PREFIX)} as const;

export const MARKER_OK = {js(proto.MARKER_OK)} as const;
export const MARKER_ERR = {js(proto.MARKER_ERR)} as const;
export const MARKER_COMMENT = {js(proto.MARKER_COMMENT)} as const;
/** Ein Pflichtfeld fehlt (CHECK). */
export const MARKER_MISSING = {js(proto.MARKER_MISSING)} as const;
/** Ein Widerspruch (CHECK). */
export const MARKER_PROBLEM = {js(proto.MARKER_PROBLEM)} as const;

export const VALUE_SEPARATOR = {js(proto.VALUE_SEPARATOR)} as const;

/**
 * Befehle, die nicht unter ihrem eigenen Namen quittiert werden.
 * UNSET quittiert die Firmware als `OK set <key>` — derselbe Zweig im Parser.
 */
export const ACK_VERB_OVERRIDES: Record<string, string> = {{
{overrides}
}};

/** So lange wird auf einen Nachzügler gewartet, bevor die Leitung als leer gilt. */
export const DRAIN_TIMEOUT_MS = {int(proto.DRAIN_TIMEOUT_S * 1000)} as const;
/** Obergrenze fürs Aufräumen — ein Node, der ununterbrochen redet, darf nicht anhalten. */
export const MAX_STRAGGLERS = {proto.MAX_STRAGGLERS} as const;
/** Frist für jede Antwort ausser der ersten. */
export const REPLY_TIMEOUT_MS = {int(proto.REPLY_TIMEOUT_S * 1000)} as const;
/**
 * Frist für die erste Antwort. Aus Schaden gelernt: das Öffnen der Leitung setzt das
 * Board zurück, und danach hängt die Firmware bis zu 20 s im WLAN-Versuch, in denen sie
 * nichts liest. Gemessen am 2026-09-05: Antwort nach 21,9 s.
 */
export const FIRST_REPLY_TIMEOUT_MS = {int(proto.FIRST_REPLY_TIMEOUT_S * 1000)} as const;
/**
 * Der UART-FIFO des ESP32. Eine längere Zeile überlebt die Leitung nur, wenn der Node
 * zuhört — sonst geht die Mitte verloren und der Parser sieht Bruchstücke. Im Browser
 * besonders wichtig, weil es dort kein dmesg gibt.
 */
export const MAX_LINE_BYTES = {proto.MAX_LINE_BYTES} as const;

/** Das Verb, mit dem die Firmware diesen Befehl quittiert. */
export function expectedAckVerb(line: string): string {{
  // **Der Vorgabewert ist der Typpruefung geschuldet, nicht einem denkbaren Fall.**
  // `split` liefert auf jeder Zeichenkette mindestens ein Element; die Oberflaeche steht
  // aber auf `noUncheckedIndexedAccess`, und dort ist `[0]` `string | undefined`. Ein
  // `!` waere hier kuerzer und wuerde die naechste Aenderung nicht mehr pruefen.
  const [first = ""] = line.trim().split(" ");
  const command = first.toLowerCase();
  return ACK_VERB_OVERRIDES[command] ?? command;
}}
'''


def main() -> int:
    schreiben = "--write" in sys.argv[1:]
    fehler: list[str] = []

    # ── Gate 1: Firmware ──────────────────────────────────────────────────────
    aus_firmware = firmware_prefix()
    if aus_firmware is None:
        fehler.append(
            f"kConfigResponsePrefix nicht gefunden in {FIRMWARE_HEADER.relative_to(WURZEL)}. "
            "Umbenannt oder verschoben? Dann ist dieses Gate zu korrigieren, nicht zu "
            "entfernen — sonst prueft es nie wieder etwas."
        )
    elif aus_firmware != proto.RESPONSE_PREFIX:
        fehler.append(
            f"Praefix laeuft auseinander: Firmware {aus_firmware!r}, "
            f"node_protocol.py {js(proto.RESPONSE_PREFIX)}. Ohne das Praefix erkennt kein "
            "Abspieler eine Antwort — der Node sieht dann aus wie ein Node ohne Firmware."
        )

    # ── Gate 2: TypeScript-Fassung ────────────────────────────────────────────
    erwartet = ts_fassung()
    if schreiben:
        TS_ZIEL.parent.mkdir(parents=True, exist_ok=True)
        TS_ZIEL.write_text(erwartet, encoding="utf-8")
        print(f"geschrieben: {TS_ZIEL.relative_to(WURZEL)}")
    elif not TS_ZIEL.is_file():
        fehler.append(
            f"{TS_ZIEL.relative_to(WURZEL)} fehlt. "
            "Erzeugen mit: python3 scripts/node_protocol_check.py --write"
        )
    elif TS_ZIEL.read_text(encoding="utf-8") != erwartet:
        fehler.append(
            f"{TS_ZIEL.relative_to(WURZEL)} passt nicht zu node_protocol.py. "
            "Neu erzeugen mit: python3 scripts/node_protocol_check.py --write"
        )

    if fehler:
        print("Protokoll-Grammatik: FEHLER", file=sys.stderr)
        for eintrag in fehler:
            print(f"  - {eintrag}", file=sys.stderr)
        return 1

    print(
        "Protokoll-Grammatik: Firmware, Python und TypeScript stimmen ueberein "
        f"(Praefix {js(proto.RESPONSE_PREFIX)})."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
