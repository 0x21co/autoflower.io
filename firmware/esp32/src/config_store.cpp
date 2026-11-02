#include "config_store.h"

#include <Arduino.h>
#include <Preferences.h>

namespace motherplant::nvs {
namespace {

// Ein eigener Namensraum, damit `Erase()` nur die Konfiguration trifft und nicht das, was
// andere Teile des Kerns (WiFi-Kalibrierung, OTA-Partitionswahl) im NVS ablegen.
constexpr const char* kNamespace = "gmcfg";

// **Hoechstens 15 Zeichen je Schluessel** — die Grenze von NVS. Die Feldtabelle haelt sie
// ein, der native Test prueft es (test/native/test_node_config.cpp). Fuer die Aktorkanaele
// wird sie hier gebaut: "a7.roles" ist der laengste.
String ActuatorNvsKey(std::size_t index, const char* feld) {
  return String("a") + String(static_cast<unsigned>(index)) + "." + feld;
}

void MeldeAbgelehnt(const char* key, const String& wert, const std::string& fehler) {
  Serial.printf("NVS: '%s' = '%s' uebergangen — %s\n", key, wert.c_str(), fehler.c_str());
}

}  // namespace

bool Load(NodeConfig* config) {
  if (config == nullptr) return false;
  Preferences prefs;
  if (!prefs.begin(kNamespace, /*readOnly=*/true)) {
    // Kein Namensraum heisst: hier war noch nie ein Node eingerichtet. Das ist der
    // Normalfall bei einem frisch geflashten Board, kein Fehler.
    return false;
  }

  bool etwas_geladen = false;
  // **In der Reihenfolge der Feldtabelle**, und das ist kein Zufall: `sensor.soil.pin` steht
  // dort vor `sensor.soil.enabled`, weil das Einschalten den Pin prueft (core/node_config.cpp).
  for (const ConfigField& feld : ConfigFields()) {
    if (!prefs.isKey(feld.nvs_key)) continue;
    const String wert = prefs.getString(feld.nvs_key, "");
    std::string fehler;
    if (feld.set(*config, std::string(wert.c_str()), &fehler)) {
      etwas_geladen = true;
    } else {
      MeldeAbgelehnt(feld.key, wert, fehler);
    }
  }

  // Die Kanaele danach: `actuator.count` ist ein gewoehnliches Feld und oben schon gesetzt,
  // aber ein Kanal, der geschrieben wird, hebt die Zahl ohnehin an.
  for (std::size_t i = 0; i < kMaxActuatorChannels; ++i) {
    for (const char* feld : {"id", "kind", "pin", "ledc", "roles"}) {
      const String nvs_key = ActuatorNvsKey(i, feld);
      if (!prefs.isKey(nvs_key.c_str())) continue;
      const String wert = prefs.getString(nvs_key.c_str(), "");
      const std::string schluessel =
          "actuator." + std::to_string(static_cast<unsigned>(i)) + "." + feld;
      std::string fehler;
      if (SetConfigValue(*config, schluessel, std::string(wert.c_str()), &fehler)) {
        etwas_geladen = true;
      } else {
        MeldeAbgelehnt(schluessel.c_str(), wert, fehler);
      }
    }
  }

  prefs.end();
  return etwas_geladen;
}

bool Save(const NodeConfig& config) {
  Preferences prefs;
  if (!prefs.begin(kNamespace, /*readOnly=*/false)) {
    Serial.println("NVS: Namensraum nicht zu oeffnen — nichts gespeichert");
    return false;
  }
  // **Erst leeren.** Sonst bliebe ein Schluessel eines frueheren Zustands stehen — etwa der
  // vierte Aktorkanal eines Nodes, der jetzt nur noch zwei hat — und tauchte beim naechsten
  // Laden wieder auf.
  prefs.clear();

  bool vollstaendig = true;
  for (const ConfigField& feld : ConfigFields()) {
    // `get` liefert den echten Wert, auch bei Geheimnissen: maskiert wird nur, was ueber die
    // serielle Leitung hinausgeht (core/node_config.cpp), nicht was ins Flash geht.
    const std::string wert = feld.get(config);
    if (prefs.putString(feld.nvs_key, wert.c_str()) == 0 && !wert.empty()) {
      Serial.printf("NVS: '%s' konnte nicht geschrieben werden\n", feld.key);
      vollstaendig = false;
    }
  }
  for (std::size_t i = 0; i < config.actuator_count; ++i) {
    for (const char* feld : {"id", "kind", "pin", "ledc", "roles"}) {
      const std::string schluessel =
          "actuator." + std::to_string(static_cast<unsigned>(i)) + "." + feld;
      std::string wert;
      std::string fehler;
      if (!GetConfigValue(config, schluessel, &wert, &fehler)) continue;
      if (prefs.putString(ActuatorNvsKey(i, feld).c_str(), wert.c_str()) == 0 && !wert.empty()) {
        Serial.printf("NVS: '%s' konnte nicht geschrieben werden\n", schluessel.c_str());
        vollstaendig = false;
      }
    }
  }
  prefs.end();
  return vollstaendig;
}

bool Erase() {
  Preferences prefs;
  if (!prefs.begin(kNamespace, /*readOnly=*/false)) return false;
  const bool ok = prefs.clear();
  prefs.end();
  return ok;
}

}  // namespace motherplant::nvs
