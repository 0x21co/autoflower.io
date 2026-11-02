// Signiertes Firmware-Update: Signaturprüfung vor jedem Byte Download, danach Flashen über
// HTTPUpdate (WP-039b, ADR-0018). Nur kompilierbar geprüft, nicht nativ getestet — mbedtls und
// die Update-Klasse sind ESP32-Silizium, kein Mock davon wäre eine geprüfte Aussage
// (ADR-0014, wie hal_actuator.h).
#pragma once

#include <WiFiClientSecure.h>

#include "core/mqtt_codec.h"
#include "core/node_config.h"

namespace motherplant::ota {

// Prüft die Signatur des Befehls gegen `config.firmware_public_key`, lädt bei Erfolg die Datei von
// `command.url`, prüft die SHA-256-Prüfsumme währenddessen (Streaming, keine Kopie im RAM) und
// flasht sie. Ein WiFiClient wird übergeben statt selbst erzeugt, damit der Aufrufer
// entscheidet, ob TLS nötig ist (derselbe Grund wie bei MQTT — GM_MQTT_USE_TLS in main.cpp).
//
// Reboottet den Node bei Erfolg **nicht selbst** — das macht `Update.end()` intern über
// HTTPUpdate, sobald `apply()` zurückkehrt, kommt dieser Aufruf nie zurück. Bei jedem Fehler
// (Signatur ungültig, Download fehlgeschlagen, Prüfsumme falsch, Flash-Fehler) bleibt die
// aktuell laufende Firmware unangetastet: `Update.begin()` wird erst nach bestandener
// Signaturprüfung aufgerufen, und jeder Fehlerpfad danach endet in `Update.abort()`, nie in
// `Update.end()` — das ESP32-Partitionsschema markiert eine Firmware erst mit `Update.end()`
// als bootfähig (kein Scratch-Partition-Bedarf, siehe ADR-0018).
// **Der Schlüssel kommt seit WP-166a aus der Konfiguration** (NVS), nicht mehr aus einer
// Kopfdatei: er ist pro Anlage verschieden, und ein generisch gebautes Binary kann ihn nicht
// mitbringen. Ist keiner gesetzt, wird das Update abgelehnt und das auf der Konsole gesagt.
void Apply(const motherplant::OtaCommand& command, WiFiClient& wifi_client,
           const motherplant::NodeConfig& config);

}  // namespace motherplant::ota
