# ADR-0014 — Firmware-Toolchain und native Testbarkeit

**Datum:** 2026-08-28 · **Status:** akzeptiert · **Spec:** §6, §36, §37, §49

## Kontext

WP-027 verlangt Firmware für den ESP32-Grow-Node: Sensor-Publish, Relais/PWM/0–10-V-Ausgabe,
Watchdog und ein lokales Fallback-Profil, wenn der Hub länger als 60 Sekunden nicht mehr
gehört wurde (§37). Bisher liegt in `firmware/esp32/` nur ein `.gitkeep`.

Spec §49 verlangt Simulation Mode: die Plattform muss ohne physische Hardware entwickelbar
und **automatisch testbar** bleiben. Für das Backend heisst das Simulator und pytest gegen
eine `FrozenClock`. Für Firmware gibt es kein Äquivalent — ein `pytest`, das einen ESP32
braucht, wäre kein Test, sondern ein Feldversuch.

## Entscheidung

**PlatformIO** als Build-System, **C++17**, **Arduino-Framework** als Ziel für den ESP32
(die Bibliotheken für WiFi, MQTT-über-TLS und die üblichen Sensoren sind dort ausgereift und
dokumentiert; ESP-IDF direkt böte keinen Vorteil, der die zusätzliche Komplexität aufwiegt).

**Die Kernlogik ist strikt von der Hardware-Anbindung getrennt** — dieselbe Trennung wie
`DeviceDriver` im Backend (ADR-0003), nur auf der Firmware-Seite:

```
firmware/esp32/
├── core/       reines C++, kein Arduino.h, kein WiFi, kein MQTT-Client.
│               Fail-Safe-Zustandsmaschine, Fallback-Profil, lokaler Lichtplan,
│               Payload-Codec. Zeit kommt als Parameter (uint32_t Sekunden), nie aus
│               einer eigenen Uhr — exakt das Prinzip von backend/core/clock.py.
├── src/        main.cpp und HAL: WiFi, PubSubClient/TLS, GPIO/PWM/0–10 V, Sensoren.
│               Verdrahtet core/ mit echter Hardware. Nicht nativ testbar, nur
│               kompilierbar (PlatformIO `esp32dev`-Target, keine Zielhardware nötig
│               für einen Build).
├── test/native/ Tests für core/, kompiliert mit dem Host-Compiler (PlatformIO-Env
│               `native`), laufen ohne ESP32 in Sekunden.
└── platformio.ini
```

**Kein externes Testframework.** Ein minimaler, selbstgeschriebener Assert-Makro-Satz
(`test/native/test_framework.h`) reicht für eine Handvoll Zustandstests und macht die
Firmware-Toolchain nicht von einer weiteren Fremdabhängigkeit abhängig, deren Versionsstand
gepflegt werden müsste. Unity (das übliche PlatformIO-Testframework) bringt keinen Vorteil,
der diese zusätzliche Abhängigkeit rechtfertigt, solange die Testmenge klein bleibt — wird sie
grösser, ist der Wechsel mit denselben Testfällen jederzeit möglich.

**Der native Test läuft im Container** (ADR-0006): `scripts/check.sh` baut dafür ein
eigenes, schlankes Image aus `firmware/esp32/Dockerfile.native` (Basis `gcc:13`), damit
kein zweites, ungepinntes Image (`docker run gcc:13` direkt) den Check unreproduzierbar
macht.

## Begründung

**Der ehrliche Nachweis ohne Zielhardware ist die Fail-Safe-Zustandsmaschine, nicht der
komplette Node.** Watchdog-Timeout und Fallback-Profil sind genau die Logik, die im
Ernstfall zählt (§36/§37) — und genau die Logik, die sich vollständig ohne WiFi, MQTT oder
echte GPIOs prüfen lässt: eine Folge von Zeitstempeln hinein, ein Zustand heraus. Die
HAL-Anbindung (WiFi verbinden, MQTT-TLS-Handshake, tatsächliches Schalten eines Relais) lässt
sich nicht ehrlich simulieren — ein Mock-WiFi wäre eine Behauptung über das reale Verhalten,
die niemand nachmisst. Für sie bleibt der Nachweis auf **Kompilierbarkeit** beschränkt, bis
F-004 (Zielhardware) beantwortet ist.

**Deshalb ist WP-027 geteilt:**

- **WP-027a** — Fail-Safe-Kernlogik, native Tests, keine Hardware-Bibliothek eingebunden.
- **WP-027b** — HAL-Anbindung: MQTT-Payload nach `docs/MQTT.md`, TLS mit der Root-CA aus
  `scripts/certs.sh` (WP-038c1), Node-Token, GPIO/PWM/0–10-V-Treiber, Sensor-Treiber.
  Nachweis über einen PlatformIO-Build ohne Zielhardware; ein Betrieb am echten Node bleibt
  offen, bis F-004 beantwortet ist.

## Grenzen, ausdrücklich benannt

- Der native Test prüft **keine** Zeitgeber-Genauigkeit, kein WiFi-Reconnect-Verhalten,
  keine reale MQTT-TLS-Verbindung und keine Stromaufnahme eines Relais. Er prüft, dass die
  Zustandsmaschine bei gegebenen Zeitstempeln das tut, was §36/§37 verlangen.
- Der PlatformIO-Build für `esp32dev` läuft nicht automatisch in `scripts/check.sh` — er
  braucht die ESP32-Toolchain (mehrere hundert MB) und bringt ohne Zielhardware keinen
  zusätzlichen Nachweis über den nativen Test hinaus. Er ist manuell auszulösen
  (`docs/DEVELOPMENT.md`) und wird Pflicht, sobald F-004 eine Zielhardware benennt.
- Ein Hardware-Watchdog (`esp_task_wdt`) schützt gegen einen hängenden Task, nicht gegen den
  Verlust der Hub-Verbindung — beide heissen im Sprachgebrauch der Spec „Watchdog", sind aber
  zwei verschiedene Mechanismen. Der Hardware-Watchdog gehört zu WP-027b und ist naturgemäss
  nicht nativ testbar: sein einziger Zweck ist, einen echten Hänger auf echter Hardware zu
  beenden.

## Konsequenzen

- Wer `core/` erweitert, schreibt zuerst einen nativen Test — die Regel aus §74 gilt auch
  für Firmware.
- `src/` darf `core/` nur benutzen, nie umgekehrt. Ein `#include <Arduino.h>` in `core/`
  wäre ein Bruch dieser Grenze.
