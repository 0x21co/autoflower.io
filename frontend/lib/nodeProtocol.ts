// ERZEUGT von scripts/node_protocol_check.py — nicht von Hand ändern.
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
export const RESPONSE_PREFIX = "cfg> " as const;

export const MARKER_OK = "OK" as const;
export const MARKER_ERR = "ERR" as const;
export const MARKER_COMMENT = "#" as const;
/** Ein Pflichtfeld fehlt (CHECK). */
export const MARKER_MISSING = "?" as const;
/** Ein Widerspruch (CHECK). */
export const MARKER_PROBLEM = "!" as const;

export const VALUE_SEPARATOR = "=" as const;

/**
 * Befehle, die nicht unter ihrem eigenen Namen quittiert werden.
 * UNSET quittiert die Firmware als `OK set <key>` — derselbe Zweig im Parser.
 */
export const ACK_VERB_OVERRIDES: Record<string, string> = {
  unset: "set",
};

/** So lange wird auf einen Nachzügler gewartet, bevor die Leitung als leer gilt. */
export const DRAIN_TIMEOUT_MS = 200 as const;
/** Obergrenze fürs Aufräumen — ein Node, der ununterbrochen redet, darf nicht anhalten. */
export const MAX_STRAGGLERS = 40 as const;
/** Frist für jede Antwort ausser der ersten. */
export const REPLY_TIMEOUT_MS = 20000 as const;
/**
 * Frist für die erste Antwort. Aus Schaden gelernt: das Öffnen der Leitung setzt das
 * Board zurück, und danach hängt die Firmware bis zu 20 s im WLAN-Versuch, in denen sie
 * nichts liest. Gemessen am 2026-09-05: Antwort nach 21,9 s.
 */
export const FIRST_REPLY_TIMEOUT_MS = 45000 as const;
/**
 * Der UART-FIFO des ESP32. Eine längere Zeile überlebt die Leitung nur, wenn der Node
 * zuhört — sonst geht die Mitte verloren und der Parser sieht Bruchstücke. Im Browser
 * besonders wichtig, weil es dort kein dmesg gibt.
 */
export const MAX_LINE_BYTES = 192 as const;

/** Das Verb, mit dem die Firmware diesen Befehl quittiert. */
export function expectedAckVerb(line: string): string {
  // **Der Vorgabewert ist der Typpruefung geschuldet, nicht einem denkbaren Fall.**
  // `split` liefert auf jeder Zeichenkette mindestens ein Element; die Oberflaeche steht
  // aber auf `noUncheckedIndexedAccess`, und dort ist `[0]` `string | undefined`. Ein
  // `!` waere hier kuerzer und wuerde die naechste Aenderung nicht mehr pruefen.
  const [first = ""] = line.trim().split(" ");
  const command = first.toLowerCase();
  return ACK_VERB_OVERRIDES[command] ?? command;
}
