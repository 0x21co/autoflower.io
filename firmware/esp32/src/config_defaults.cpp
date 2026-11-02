#include "config_defaults.h"

// `__has_include` statt eines Build-Flags: die Datei ist da oder sie ist es nicht, und ein
// vergessenes Flag waere ein Fehlerbild ohne Fehlermeldung.
#if defined(__has_include)
#if __has_include("secrets.h")
#include "secrets.h"
#define GM_HAVE_SECRETS_H 1
#endif
#if __has_include("node_config.h")
#include "node_config.h"
#define GM_HAVE_NODE_CONFIG_H 1
#endif
#endif

namespace motherplant {

bool HasCompiledDefaults() {
#if defined(GM_HAVE_SECRETS_H) || defined(GM_HAVE_NODE_CONFIG_H)
  return true;
#else
  return false;
#endif
}

NodeConfig DefaultNodeConfig() {
  NodeConfig config;

#if defined(GM_HAVE_SECRETS_H)
  config.wifi_ssid = GM_WIFI_SSID;
  config.wifi_password = GM_WIFI_PASSWORD;
  config.mqtt_host = GM_MQTT_HOST;
  config.mqtt_use_tls = GM_MQTT_USE_TLS != 0;
  config.mqtt_port = config.mqtt_use_tls ? GM_MQTT_PORT_TLS : GM_MQTT_PORT_PLAIN;
  config.mqtt_username = GM_MQTT_USERNAME;
  config.mqtt_password = GM_MQTT_PASSWORD;
  // `GM_MQTT_CA_CERT` ist eine Variable, kein Makro (siehe secrets.h.example) — sie laesst
  // sich also nicht mit `#if defined` abfragen. Jede aus der Vorlage abgeleitete Datei hat
  // sie, genau wie GM_WIFI_SSID.
  config.mqtt_ca_cert = GM_MQTT_CA_CERT;
#endif

#if defined(GM_HAVE_NODE_CONFIG_H)
  config.node_id = GM_NODE_ID;
  config.grow_id = GM_GROW_ID;
  config.sensor_source = GM_SENSOR_SOURCE;
  config.measurement_interval_ms = GM_MEASUREMENT_INTERVAL_MS;
  config.status_interval_ms = GM_STATUS_INTERVAL_MS;
  config.failsafe_timeout_s = GM_FAILSAFE_TIMEOUT_S;
  config.fallback_light_on_s = GM_FALLBACK_LIGHT_ON_S;
  config.fallback_light_off_s = GM_FALLBACK_LIGHT_OFF_S;
  config.local_utc_offset_s = GM_LOCAL_UTC_OFFSET_S;
  // **`GM_NO_DEFAULT_SENSORS` — dritter Fall derselben Wurzel** (WP-179). `GM_DHT_PIN 4`
  // beschreibt den NodeMCU. Am Grove-Stecker des Atom liegen GPIO26 und GPIO32; GPIO4
  // gehoert nicht dazu, also meldet ein frisch beschriebenes Atom endlos "DHT22:
  // Lesefehler" fuer einen Sensor, der nie an diesem Pin haengen wird.
  //
  // Anders als bei den Aktorkanaelen stuerzt hier nichts ab — es ist nur eine Behauptung
  // ueber eine Verkabelung, die es nicht gibt. **Deshalb aus statt auf einen geratenen
  // Grove-Pin**: eine geratene Vorgabe ist genau die Sorte, die spaeter wie ein Defekt
  // aussieht. Der Benutzer schaltet den Sensor im Assistenten ein und waehlt den Pin —
  // dieselbe Haltung wie bei der Waage, die vor dem Abgleich nichts meldet.
#if defined(GM_NO_DEFAULT_SENSORS)
  config.dht_enabled = false;
  config.dht_pin = GM_DHT_PIN;
#else
  config.dht_enabled = GM_DHT_ENABLED != 0;
  config.dht_pin = GM_DHT_PIN;
#endif
  config.soil_enabled = GM_SOIL_ENABLED != 0;
  config.soil_pin = GM_SOIL_PIN;
  config.soil_raw_dry = GM_SOIL_RAW_DRY;
  config.soil_raw_wet = GM_SOIL_RAW_WET;
  config.soil_samples = GM_SOIL_SAMPLES;

  // Ein leerer Schluessel bleibt ein leerer Schluessel — nicht 65 Nullbytes, die spaeter wie
  // ein gesetzter Wert aussehen und erst beim ersten OTA-Versuch auffallen.
  {
    const std::string hex = GM_FIRMWARE_PUBLIC_KEY_HEX;
    std::string fehler;
    if (!hex.empty() && ParseFirmwarePublicKey(hex, config.firmware_public_key, &fehler)) {
      config.firmware_public_key_set = true;
    }
  }

// **`GM_NO_DEFAULT_ACTUATORS` ist kein Schalter fuer Geschmack, sondern gegen einen Absturz.**
// Die Vorbelegung in `node_config.h.example` beschreibt den NodeMCU (GPIO16–19). Auf dem
// M5Stack Atom Lite gibt es diese Stifte nicht, und GPIO16/17 haengen dort am eingebauten
// Flash — ein damit beschriebenes Atom startete am 2026-09-05 im Sekundentakt neu. Beide
// Ziele teilen sich dieselbe Kopfdatei; die Unterscheidung kann darum nur am Build haengen
// (`platformio.ini`, `[env:m5stack-atom]`).
#if defined(GM_DEFAULT_ACTUATORS) && !defined(GM_NO_DEFAULT_ACTUATORS)
#define GM_ADD_ACTUATOR(id, art, pin_nr, ledc, exhaust, circulation, light, irrigation) \
  if (config.actuator_count < kMaxActuatorChannels) {                                    \
    ActuatorChannelConfig& kanal = config.actuators[config.actuator_count++];            \
    kanal.device_id = id;                                                                \
    kanal.kind = ActuatorChannelConfig::Kind::art;                                       \
    kanal.pin = pin_nr;                                                                  \
    kanal.ledc_channel = ledc;                                                           \
    kanal.is_exhaust_role = exhaust;                                                     \
    kanal.is_circulation_role = circulation;                                             \
    kanal.is_light_role = light;                                                         \
    kanal.is_irrigation_role = irrigation;                                               \
  }
  GM_DEFAULT_ACTUATORS(GM_ADD_ACTUATOR)
#undef GM_ADD_ACTUATOR
#endif
#endif

  return config;
}

}  // namespace motherplant
