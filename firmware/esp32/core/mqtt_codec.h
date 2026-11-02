// Nutzlasten nach dem Vertrag in docs/MQTT.md — reine String-Ein-/Ausgabe, kein WiFi, kein
// MQTT-Client (ADR-0014). Kein JSON-Framework: die Formen sind klein und ortsfest genug, dass
// ein Hand-Parser weniger Risiko ist als eine weitere Fremdabhängigkeit auf einem Node mit
// wenig Flash.
#pragma once

#include <cstdint>
#include <string>
#include <vector>

namespace motherplant {

// Baut die zusammengefasste Messwert-Nutzlast (docs/MQTT.md, Abschnitt "Messwert", zweite
// Form). `timestamp_iso8601` leer zu lassen ist erlaubt — dann bewertet der Hub den
// Empfangszeitpunkt, wie im Vertrag vorgesehen. Ein Node ohne NTP-Synchronisation soll keinen
// erfundenen Zeitstempel schicken.
std::string BuildMeasurementsPayload(const std::vector<std::pair<std::string, double>>& measurements,
                                      const std::string& timestamp_iso8601 = "");

// Baut die Heartbeat-Nutzlast für .../status.
std::string BuildStatusPayload(std::uint32_t uptime_s, const std::string& firmware_version,
                                int rssi_dbm, std::uint32_t free_heap_bytes);

// Baut die Gerätezustands-Nutzlast für .../state, die der Node nach jedem ausgeführten
// Schaltbefehl veröffentlichen **muss** (docs/MQTT.md: der Hub wertet eine ausbleibende
// Bestätigung als DeviceUnavailableError). `power_w` ist optional — nicht jeder Kanal hat
// eine Strommessung.
std::string BuildDeviceStatePayload(bool power, double output_percent, bool has_power_w = false,
                                     double power_w = 0.0);

// Ergebnis des Parsens eines Schaltbefehls von .../set. `valid` ist false, wenn die Nutzlast
// keiner der drei in docs/MQTT.md erlaubten Formen entspricht — der Aufrufer muss diesen Fall
// als Fehler behandeln (loggen, nichts schalten), nicht als "kein Befehl".
struct SetCommand {
  bool valid = false;
  bool has_power = false;
  bool power = false;
  bool has_output = false;
  double output = 0.0;
};

// Parst die drei erlaubten Formen aus docs/MQTT.md, Abschnitt "Schaltbefehl":
//   {"power":true,"output":55.0}   vollständige Form (nur die vorhandenen Felder gesetzt)
//   "55"                            Kurzform: Prozent, power ergibt sich aus output > 0
//   "ON" / "OFF"                    Kurzform: nur power, output bleibt unangetastet
SetCommand ParseSetCommand(const std::string& payload);

// Ergebnis des Parsens eines OTA-Befehls von .../ota (docs/MQTT.md, WP-039b, ADR-0018).
// `valid` ist false, wenn eines der vier Pflichtfelder fehlt oder `sha256`/`signature` sich
// nicht als Hex-String dekodieren lassen — der Aufrufer darf ohne alle vier nichts laden,
// sonst fehlt entweder das Ziel oder die Prüfgrundlage.
struct OtaCommand {
  bool valid = false;
  std::string version;
  std::string url;
  std::string sha256_hex;
  std::string signature_hex;
};

// Parst die OTA-Befehlsform aus docs/MQTT.md:
//   {"version":"1.5.0","url":"http://...","sha256":"<hex>","signature":"<hex>"}
OtaCommand ParseOtaCommand(const std::string& payload);

}  // namespace motherplant
