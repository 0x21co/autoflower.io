"""Die Grammatik des Einrichtungsprotokolls — **die eine Quelle** (WP-186b, ADR-0026).

Bis zum 2026-09-06 stand sie an drei Stellen: als Konstanten in `node_setup.py`, als
Zeichenketten in `firmware/esp32/core/config_protocol.cpp` und im Kopf dessen, der beides
gelesen hatte. Der Kommentar an `CONFIG_PREFIX` sagte es selbst — „es gibt keinen
Mechanismus, der das erzwingt, weil zwischen C++ und Python keiner läuft".

Mit ADR-0026 kommt ein **dritter** Abspieler dazu: der Browser des Kunden über Web Serial.
Drei Fassungen derselben Grammatik wären dieselbe Schuld wie die Pin-Prüfung in C++ und
Python, die `drivers/esp32_simulation.py` im Kopf einräumt — nur eine Fassung schlimmer.

**Was hier steht und was nicht.** Hier steht die *Grammatik*: Präfix, Marker, Quittungsverben,
Fristen, Zeilengrenze. Hier steht **nicht** die *Reihenfolge* eines Einrichtungsvorgangs
(`SET`* → `CHECK` → `SAVE`, ausser bei Widersprüchen). Die ist Kontrollfluss, und
Kontrollfluss als Datei ist konfigurierbare Fachlogik — also untestbare Fachlogik. Sie bleibt
Code, in Python und in TypeScript, und wird von einem **aufgezeichneten Gespräch**
zusammengehalten (`backend/tests/fixtures/node_setup_conversation.json`), das beide Abspieler
Zeile für Zeile reproduzieren müssen. Das prüft Verhalten, nicht Implementierung (§11).

**Drei Gates halten die Fassungen zusammen** (`scripts/node_protocol_check.py`, in
`check.sh`):

1. `RESPONSE_PREFIX` gegen `kConfigResponsePrefix` in der Firmware-Kopfdatei.
2. `frontend/lib/nodeProtocol.ts` gegen diese Datei — erzeugt, eingecheckt, verglichen.
3. Das aufgezeichnete Gespräch gegen den Python-Abspieler (pytest) und gegen den
   TypeScript-Abspieler (`node --test`).
"""

from __future__ import annotations

from typing import Final

RESPONSE_PREFIX: Final = "cfg> "
"""Jede Protokollzeile der Firmware beginnt damit.

**Das Präfix ist der ganze Unterschied zwischen „parsebar" und „meistens richtig".** Auf
derselben Leitung laufen die Log-Ausgaben mit — Messwerte, WLAN-Meldungen, der Rohwert des
Feuchtesensors. Ohne die Kennzeichnung müsste der Abspieler raten, was Antwort ist und was
Geplauder, und ein Node, der beim Einrichten gerade eine Messung ausgibt, hätte den Vorgang
verdorben.

Muss mit `kConfigResponsePrefix` in `firmware/esp32/core/config_protocol.h`
übereinstimmen — Gate 1 prüft das.
"""

MARKER_OK: Final = "OK"
MARKER_ERR: Final = "ERR"
MARKER_COMMENT: Final = "#"
MARKER_MISSING: Final = "?"
"""Ein Pflichtfeld fehlt (`CHECK`). Firmware: `antwort.Line("? " + eintrag)`."""
MARKER_PROBLEM: Final = "!"
"""Ein Widerspruch (`CHECK`). Firmware: `antwort.Line("! " + eintrag)`."""

VALUE_SEPARATOR: Final = "="
"""`schluessel=wert` — die Form, in der `LIST` und `SET` zurücklesen."""

ACK_VERB_OVERRIDES: Final = {"unset": "set"}
"""Befehle, die **nicht** unter ihrem eigenen Namen quittiert werden.

`UNSET` quittiert die Firmware als `OK set <key>`, weil es derselbe Zweig im Parser ist
(`config_protocol.cpp`). Alles andere quittiert unter seinem eigenen Namen — darum eine
Ausnahmeliste und keine vollständige Tabelle: eine Tabelle müsste bei jedem neuen Befehl
nachgezogen werden und fiele sonst stillschweigend aus, wie die Zielnamen-Prüfung in
WP-166b1.
"""

DRAIN_TIMEOUT_S: Final = 0.2
"""So lange wird auf einen Nachzügler gewartet, bevor die Leitung als leer gilt."""

MAX_STRAGGLERS: Final = 40
"""Obergrenze fürs Aufräumen. Ein Node, der ununterbrochen redet, darf den Vorgang nicht
anhalten — er misst ja weiter, und Messzeilen laufen auf derselben Leitung."""

REPLY_TIMEOUT_S: Final = 20.0
"""Frist für jede Antwort **ausser der ersten**.

**Von 3 s heraufgesetzt am 2026-09-06, nach einem Lauf an echter Hardware.** Die alte Zahl
stand auf der Annahme, nur der *Start* koste Zeit: `setup()` hängt einmal im WLAN-Versuch,
danach läuft `loop()` flüssig. Das stimmt nicht.

Ein Board im **Werkszustand** hat `wifi.ssid=changeme` und `mqtt.host=192.168.1.50` — beides
zeigt ins Leere, und genau dieser Zustand ist beim Einrichten der Normalfall. `loop()` läuft
darum immer wieder in WLAN- und Broker-Versuche und liest in dieser Zeit nichts von der
seriellen Leitung. `LIST` kam durch, das erste `SET` lief in die Frist — und der Benutzer
las „Das Board antwortet nicht", obwohl es nur beschäftigt war. Dieselbe Verwechslung wie
vor WP-176, nur eine Ebene später.

**Die eigentliche Ursache liegt in der Firmware** (WP-194): eine `loop()`, die für Sekunden
nicht auf die Leitung sieht, macht jede Frist zur Glückssache. Diese Zahl ist der Behelf,
der das Einrichten heute möglich macht — sie kostet nur im Fehlerfall Zeit."""

FIRST_REPLY_TIMEOUT_S: Final = 45.0
"""Frist für die **erste** Antwort, und sie ist aus Schaden gelernt.

Das Öffnen der seriellen Leitung setzt das Board zurück (DTR/RTS), und danach hängt die
Firmware in `setup()` bis zu 20 s im WLAN-Verbindungsversuch (`kWifiConnectTimeoutMs`). In
dieser Zeit liest sie nichts: `PollSerialConfig()` steht in `loop()`, und `loop()` läuft noch
nicht. Am 2026-09-05 auf einem NodeMCU gemessen: `LIST` sofort nach dem Öffnen geschickt,
Antwort nach 21,9 s.

**Mit den vorherigen 3 s scheiterte darum jeder Einrichtungsvorgang an echter Hardware** —
mit „Das Board antwortet nicht", also einem Verdacht gegen die Firmware, die in Wahrheit nur
beschäftigt war.
"""

MAX_LINE_BYTES: Final = 192
"""Die längste Zeile, die der Abspieler auf die Leitung lässt.

**Der Wert stand auf 128, dem UART-FIFO des ESP32** — und damit war er strenger als die
Firmware. Das hat genau einen Befehl unmöglich gemacht, und zwar den, der am längsten
unbemerkt fehlt: `SET ota.public_key <130 Hex>` ist mit 149 Byte länger, und der Browser-Weg
brach damit ab, bevor der Signierschlüssel den Node erreichte (WP-221). Ein Node ohne ihn
nimmt **kein** OTA-Update dieser Anlage an.

**Warum 128 zu streng ist:** die FIFO-Grenze galt, solange die Firmware während des
WLAN-Versuchs 20 s nicht las (WP-176). Seither steht `Serial.setRxBufferSize(4096)` vor
`Serial.begin`, der WLAN-Versuch blockiert nicht mehr, und die 149 Byte lange Zeile ist am
2026-09-05 an echter Hardware **gemessen** vollständig angekommen.

**Warum nicht gleich `kMaxCommandLineLength` (3072).** Das ist die Grenze der Firmware, aber
nichts über 149 Byte ist je über eine echte Leitung gegangen. 192 lässt den längsten
tatsächlich benutzten Befehl durch und behält den Riegel, der zählt: ein Wurzelzertifikat
(~1900 Byte) fällt weiterhin auf, statt sich in Bruchstücke aufzulösen — die Wurzeln gehören
ins Abbild (WP-211), nicht durch `SET mqtt.ca`.
"""


def expected_ack_verb(line: str) -> str:
    """Das Verb, mit dem die Firmware diesen Befehl quittiert.

    Wird gebraucht, weil eine Quittung zu einem **anderen** Befehl gehören kann: ein
    Nachzügler auf der Leitung verschiebt sonst jede weitere Antwort um eins. Am 2026-09-05
    las `SAVE` dadurch das `OK check` des Vorgängers und meldete Erfolg, ohne die eigene
    Antwort je gesehen zu haben — eine Erfolgsmeldung ohne Deckung.
    """
    command = line.strip().split(" ")[0].lower()
    return ACK_VERB_OVERRIDES.get(command, command)
