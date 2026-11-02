#include "core/node_config.h"

#include "core/load_cell.h"

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstdlib>

namespace motherplant {
namespace {

bool ParseLong(const std::string& text, long* out) {
  if (text.empty()) return false;
  char* ende = nullptr;
  const long wert = std::strtol(text.c_str(), &ende, 10);
  if (ende == nullptr || *ende != '\0') return false;
  *out = wert;
  return true;
}

// **`0`/`1` und `true`/`false`, sonst nichts.** „an", „yes", „ja" waeren freundlich, aber ein
// Tippfehler („tru") wuerde dann als false durchgehen und der Sensor bliebe stumm — lieber
// eine Fehlermeldung als ein still abgeschalteter Kanal.
bool ParseBool(const std::string& text, bool* out) {
  if (text == "1" || text == "true") {
    *out = true;
    return true;
  }
  if (text == "0" || text == "false") {
    *out = false;
    return true;
  }
  return false;
}

bool Fail(std::string* error, const std::string& message) {
  if (error != nullptr) *error = message;
  return false;
}

// Ob eine Zeichenkette als PEM-Zertifikat durchgehen kann (WP-223).
//
// **Der Anlass ist ein halber Tag Fehlersuche am 2026-09-07.** Hier stand nur die Suche
// nach `-----BEGIN CERTIFICATE-----`. Ein **abgeschnittenes** Zertifikat hat diese Zeile —
// es wurde also gespeichert, ueberlebte jedes Flashen im NVS, und mbedTLS scheiterte
// Wochen spaeter mit
//
//     PEM - PEM string is not as expected : BASE64 - Invalid character in input (-4396)
//
// waehrend der Node im Sekundentakt „Broker nicht erreichbar" meldete. **Von aussen sieht
// das aus wie ein Netz- oder Zertifikatsproblem der Anlage**, nicht wie ein Wert, den
// jemand einmal halb hineingeschrieben hat. Genau dieser Fall ist ueber die serielle
// Leitung der wahrscheinlichste: eine zu lange Zeile geht unterwegs verloren (WP-176).
//
// Geprueft wird die **Form**, nicht die Gueltigkeit: Anfang, Ende und ein Rumpf, der nur
// Base64 enthaelt. Ob das Zertifikat zur Anlage passt, kann hier niemand wissen — aber ob
// es ueberhaupt eines ist, schon.
bool IsPlausiblePem(const std::string& pem, std::string* error) {
  static const char* kBegin = "-----BEGIN CERTIFICATE-----";
  static const char* kEnd = "-----END CERTIFICATE-----";
  const std::size_t anfang = pem.find(kBegin);
  if (anfang == std::string::npos) {
    return Fail(error, "mqtt.ca: PEM erwartet (-----BEGIN CERTIFICATE-----)");
  }
  const std::size_t ende = pem.find(kEnd, anfang);
  if (ende == std::string::npos) {
    // **Der Fall, der wirklich vorkommt.** Der Anfang kam an, der Rest nicht.
    return Fail(error,
                "mqtt.ca: das Zertifikat ist unvollstaendig — die Zeile "
                "-----END CERTIFICATE----- fehlt. Ueber die serielle Leitung passt ein "
                "Wurzelzertifikat nicht (Zeilengrenze); es gehoert ins Abbild.");
  }
  const std::size_t rumpf_ab = anfang + std::string(kBegin).size();
  for (std::size_t i = rumpf_ab; i < ende; ++i) {
    const char c = pem[i];
    const bool base64 = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                        (c >= '0' && c <= '9') || c == '+' || c == '/' || c == '=';
    const bool trennzeichen = c == '\n' || c == '\r';
    if (!base64 && !trennzeichen) {
      return Fail(error, "mqtt.ca: kein Base64 an Position " + std::to_string(i - rumpf_ab) +
                             " des Zertifikatsrumpfs — der Wert ist unterwegs beschaedigt "
                             "worden");
    }
  }
  // **Base64 kommt in Vierergruppen.** Zwei Marken uebereinander (Rumpf leer) und ein
  // Rumpf, dem Zeichen fehlen, fallen damit auf — ohne eine Mindestlaenge zu erfinden, die
  // niemand begruenden kann. Eine feste Zahl haette hier nur so lange gehalten, bis jemand
  // ein Zertifikat mit anderer Schluessellaenge einsetzt.
  std::size_t zeichen = 0;
  for (std::size_t i = rumpf_ab; i < ende; ++i) {
    if (pem[i] != '\n' && pem[i] != '\r') ++zeichen;
  }
  if (zeichen == 0) {
    return Fail(error, "mqtt.ca: zwischen den beiden Marken steht kein Zertifikat");
  }
  if (zeichen % 4 != 0) {
    return Fail(error, "mqtt.ca: der Zertifikatsrumpf hat " + std::to_string(zeichen) +
                           " Zeichen — Base64 kommt in Vierergruppen, es fehlt also etwas");
  }
  return true;
}

std::string Bool(bool value) { return value ? "1" : "0"; }
std::string Num(long value) { return std::to_string(value); }

// PEM-Zeilenumbrueche fuer das Zeilenprotokoll. `\\n` und `\\r` sind die einzigen
// Ersatzschreibweisen — mehr braucht ein Zertifikat nicht, und jede weitere waere eine
// Sprache, die jemand lernen muesste.
std::string EscapeNewlines(const std::string& value) {
  std::string aus;
  aus.reserve(value.size());
  for (const char c : value) {
    if (c == '\n') {
      aus += "\\n";
    } else if (c == '\r') {
      aus += "\\r";
    } else {
      aus += c;
    }
  }
  return aus;
}

std::string UnescapeNewlines(const std::string& value) {
  std::string aus;
  aus.reserve(value.size());
  for (std::size_t i = 0; i < value.size(); ++i) {
    if (value[i] == '\\' && i + 1 < value.size() && (value[i + 1] == 'n' || value[i + 1] == 'r')) {
      aus += value[i + 1] == 'n' ? '\n' : '\r';
      ++i;
    } else {
      aus += value[i];
    }
  }
  return aus;
}

std::string MaskSecret(const std::string& value) {
  return value.empty() ? "<leer>" : "<gesetzt>";
}

int HexNibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

// Ein Bezeichner, der als MQTT-Topic-Bestandteil taugt. `/`, `+` und `#` sind im Topic-Baum
// belegt (docs/MQTT.md) — eine node_id mit `/` darin baut stillschweigend eine zusaetzliche
// Ebene und der Node abonniert Topics, die niemand bedient.
bool IsTopicSafe(const std::string& value) {
  if (value.empty()) return false;
  for (const char c : value) {
    const bool erlaubt = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
                         (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.';
    if (!erlaubt) return false;
  }
  return true;
}

bool SetTopicSafe(std::string& ziel, const std::string& value, const char* was,
                  std::string* error) {
  if (!IsTopicSafe(value)) {
    return Fail(error, std::string(was) +
                           ": nur a-z, A-Z, 0-9, '-', '_' und '.' — der Wert wird Teil eines "
                           "MQTT-Topics (docs/MQTT.md)");
  }
  ziel = value;
  return true;
}

bool SetUnsigned(std::uint32_t& ziel, const std::string& value, long min, long max,
                 const char* was, std::string* error) {
  long wert = 0;
  if (!ParseLong(value, &wert)) return Fail(error, std::string(was) + ": ganze Zahl erwartet");
  if (wert < min || wert > max) {
    return Fail(error, std::string(was) + ": erlaubt ist " + Num(min) + "…" + Num(max));
  }
  ziel = static_cast<std::uint32_t>(wert);
  return true;
}

bool SetIntRange(int& ziel, const std::string& value, long min, long max, const char* was,
                 std::string* error) {
  long wert = 0;
  if (!ParseLong(value, &wert)) return Fail(error, std::string(was) + ": ganze Zahl erwartet");
  if (wert < min || wert > max) {
    return Fail(error, std::string(was) + ": erlaubt ist " + Num(min) + "…" + Num(max));
  }
  ziel = static_cast<int>(wert);
  return true;
}

bool SetLongRange(long& ziel, const std::string& value, long min, long max, const char* was,
                  std::string* error) {
  long wert = 0;
  if (!ParseLong(value, &wert)) return Fail(error, std::string(was) + ": ganze Zahl erwartet");
  if (wert < min || wert > max) {
    return Fail(error, std::string(was) + ": erlaubt ist " + Num(min) + "…" + Num(max));
  }
  ziel = wert;
  return true;
}

// **Eine Zahl mit Nachkommastellen, und sie kommt so zurueck, wie sie hineinging.**
// `std::to_string(double)` haengt sechs Nullen an; wer „2.5" setzt und „2.500000" zurueck
// bekommt, glaubt beim naechsten Blick, es sei etwas passiert.
std::string Dezimal(double wert) {
  std::string text = std::to_string(wert);
  if (text.find('.') == std::string::npos) return text;
  while (!text.empty() && text.back() == '0') text.pop_back();
  if (!text.empty() && text.back() == '.') text.pop_back();
  return text;
}

bool SetDouble(double& ziel, const std::string& value, double min, double max, const char* was,
               std::string* error) {
  if (value.empty()) return Fail(error, std::string(was) + ": Zahl erwartet");
  char* ende = nullptr;
  const double wert = std::strtod(value.c_str(), &ende);
  if (ende == nullptr || *ende != '\0') return Fail(error, std::string(was) + ": Zahl erwartet");
  if (wert < min || wert > max) {
    return Fail(error, std::string(was) + ": erlaubt ist " + Dezimal(min) + "…" + Dezimal(max));
  }
  ziel = wert;
  return true;
}

bool SetBoolField(bool& ziel, const std::string& value, const char* was, std::string* error) {
  bool wert = false;
  if (!ParseBool(value, &wert)) return Fail(error, std::string(was) + ": 0/1 oder false/true");
  ziel = wert;
  return true;
}

std::string KindToText(ActuatorChannelConfig::Kind kind) {
  switch (kind) {
    case ActuatorChannelConfig::Kind::kRelay:
      return "relay";
    case ActuatorChannelConfig::Kind::kPwm:
      return "pwm";
    case ActuatorChannelConfig::Kind::kAnalog10V:
      return "analog10v";
  }
  return "relay";
}

bool TextToKind(const std::string& text, ActuatorChannelConfig::Kind* out) {
  if (text == "relay") {
    *out = ActuatorChannelConfig::Kind::kRelay;
    return true;
  }
  if (text == "pwm") {
    *out = ActuatorChannelConfig::Kind::kPwm;
    return true;
  }
  if (text == "analog10v") {
    *out = ActuatorChannelConfig::Kind::kAnalog10V;
    return true;
  }
  return false;
}

std::string RolesToText(const ActuatorChannelConfig& channel) {
  std::string text;
  const auto anhaengen = [&text](const char* name) {
    if (!text.empty()) text += ",";
    text += name;
  };
  if (channel.is_exhaust_role) anhaengen("exhaust");
  if (channel.is_circulation_role) anhaengen("circulation");
  if (channel.is_light_role) anhaengen("light");
  if (channel.is_irrigation_role) anhaengen("irrigation");
  return text.empty() ? "-" : text;
}

// **Eine unbekannte Rolle wird abgewiesen, nicht ignoriert.** Ein Kanal ohne erkannte Rolle
// bleibt im Fail-Safe unangetastet (Spec §36) — ein Tippfehler in „exhaust" wuerde also
// genau die Abluft aus dem Rueckfall nehmen, ohne dass irgendwo etwas fehlschlaegt.
bool TextToRoles(const std::string& text, ActuatorChannelConfig* channel, std::string* error) {
  ActuatorChannelConfig kopie = *channel;
  kopie.is_exhaust_role = false;
  kopie.is_circulation_role = false;
  kopie.is_light_role = false;
  kopie.is_irrigation_role = false;
  if (text != "-" && !text.empty()) {
    std::size_t start = 0;
    while (start <= text.size()) {
      const std::size_t komma = text.find(',', start);
      const std::string rolle =
          text.substr(start, komma == std::string::npos ? std::string::npos : komma - start);
      if (rolle == "exhaust") {
        kopie.is_exhaust_role = true;
      } else if (rolle == "circulation") {
        kopie.is_circulation_role = true;
      } else if (rolle == "light") {
        kopie.is_light_role = true;
      } else if (rolle == "irrigation") {
        kopie.is_irrigation_role = true;
      } else {
        return Fail(error, "unbekannte Rolle '" + rolle +
                               "' — erlaubt: exhaust, circulation, light, irrigation, '-'");
      }
      if (komma == std::string::npos) break;
      start = komma + 1;
    }
  }
  *channel = kopie;
  return true;
}

// Zerlegt `actuator.<index>.<feld>`. `false`, wenn der Schluessel nicht so aussieht.
bool SplitActuatorKey(const std::string& key, std::size_t* index, std::string* field) {
  static const std::string prefix = "actuator.";
  if (key.compare(0, prefix.size(), prefix) != 0) return false;
  const std::size_t punkt = key.find('.', prefix.size());
  if (punkt == std::string::npos) return false;
  const std::string index_text = key.substr(prefix.size(), punkt - prefix.size());
  long wert = 0;
  if (!ParseLong(index_text, &wert) || wert < 0) return false;
  *index = static_cast<std::size_t>(wert);
  *field = key.substr(punkt + 1);
  return true;
}

}  // namespace

const std::vector<ConfigField>& ConfigFields() {
  // Die Reihenfolge ist die Ausgabereihenfolge von LIST — von „wer bin ich" ueber „wohin
  // melde ich mich" zu „was haengt dran".
  //
  // **Sie ist zugleich die Ladereihenfolge aus dem NVS, und das ist kein Detail:**
  // `sensor.soil.pin` steht vor `sensor.soil.enabled`, weil das Einschalten den Pin prueft.
  // Andersherum wuerde ein gespeicherter Node mit Sensor an GPIO35 beim Laden an der eigenen
  // Pruefung scheitern, obwohl er richtig konfiguriert ist.
  static const std::vector<ConfigField> felder = {
      {"node.id", "node.id", FieldKind::kString,
       [](const NodeConfig& c) { return c.node_id; },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetTopicSafe(c.node_id, v, "node.id", e);
       }},
      {"node.grow", "node.grow", FieldKind::kString,
       [](const NodeConfig& c) { return c.grow_id; },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetTopicSafe(c.grow_id, v, "node.grow", e);
       }},
      {"node.source", "node.src", FieldKind::kString,
       [](const NodeConfig& c) { return c.sensor_source; },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetTopicSafe(c.sensor_source, v, "node.source", e);
       }},

      {"wifi.ssid", "wifi.ssid", FieldKind::kString,
       [](const NodeConfig& c) { return c.wifi_ssid; },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         // 32 Byte ist die Grenze aus IEEE 802.11; ein laengerer Name ist ein Tippfehler.
         if (v.size() > 32) return Fail(e, "wifi.ssid: hoechstens 32 Zeichen");
         c.wifi_ssid = v;
         return true;
       }},
      {"wifi.password", "wifi.pw", FieldKind::kSecret,
       [](const NodeConfig& c) { return c.wifi_password; },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         // Ein WPA2-Passwort hat 8–63 Zeichen; leer heisst „offenes Netz" und ist erlaubt.
         if (!v.empty() && (v.size() < 8 || v.size() > 63)) {
           return Fail(e, "wifi.password: 8…63 Zeichen (oder leer fuer ein offenes Netz)");
         }
         c.wifi_password = v;
         return true;
       }},

      {"mqtt.host", "mqtt.host", FieldKind::kString,
       [](const NodeConfig& c) { return c.mqtt_host; },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         if (v.find(' ') != std::string::npos) return Fail(e, "mqtt.host: kein Leerzeichen");
         c.mqtt_host = v;
         return true;
       }},
      {"mqtt.port", "mqtt.port", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.mqtt_port); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetIntRange(c.mqtt_port, v, 1, 65535, "mqtt.port", e);
       }},
      {"mqtt.tls", "mqtt.tls", FieldKind::kBool,
       [](const NodeConfig& c) { return Bool(c.mqtt_use_tls); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetBoolField(c.mqtt_use_tls, v, "mqtt.tls", e);
       }},
      {"mqtt.user", "mqtt.user", FieldKind::kString,
       [](const NodeConfig& c) { return c.mqtt_username; },
       [](NodeConfig& c, const std::string& v, std::string*) {
         c.mqtt_username = v;
         return true;
       }},
      {"mqtt.password", "mqtt.pw", FieldKind::kSecret,
       [](const NodeConfig& c) { return c.mqtt_password; },
       [](NodeConfig& c, const std::string& v, std::string*) {
         c.mqtt_password = v;
         return true;
       }},
      // **Zeilenumbrueche als `\\n`.** Ein PEM-Block hat Umbrueche, ein Zeilenprotokoll
      // kennt keine — ohne Ersatzschreibweise waere die CA der einzige Wert, der sich ueber
      // die serielle Leitung nicht setzen liesse, und TLS bliebe an den Entwicklerweg
      // gebunden. Ein Backslash kommt in einem PEM nicht vor, die Umkehrung ist also
      // eindeutig; beim Lesen wird wieder maskiert.
      {"mqtt.ca", "mqtt.ca", FieldKind::kString,
       [](const NodeConfig& c) { return EscapeNewlines(c.mqtt_ca_cert); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         const std::string pem = UnescapeNewlines(v);
         // **Erst verteilen, dann umstellen** (docs/DEVELOPMENT.md): ein Node mit falscher
         // oder fehlender CA schweigt nach der TLS-Umstellung, ohne dass das wie ein Fehler
         // aussieht. Die Form wird darum hier geprueft und nicht erst beim Verbinden.
         if (!pem.empty() && !IsPlausiblePem(pem, e)) return false;
         c.mqtt_ca_cert = pem;
         return true;
       }},

      // **Der HTTPS-Weg (WP-186a).** Beide Schluessel sind unter 15 Zeichen — die
      // NVS-Grenze, an der `interval.measurement_ms` mit 23 Zeichen schon einmal
      // aufgelaufen ist (der Test darunter erzwingt es).
      {"api.host", "api.host", FieldKind::kString,
       [](const NodeConfig& c) { return c.api_host; },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         // **Nur der Hostname.** Ein mitgeschicktes `https://` oder ein Pfad ergaebe eine
         // URL wie `https://https://host/api/...` — der Node bekaeme eine Konfiguration,
         // die richtig aussieht und nie ankommt. Das faellt hier auf und nicht erst beim
         // ersten Sendeversuch, den niemand sieht.
         if (v.find("://") != std::string::npos) {
           return Fail(e, "api.host: nur der Hostname, ohne https://");
         }
         if (v.find('/') != std::string::npos) return Fail(e, "api.host: kein Pfad");
         if (v.find(' ') != std::string::npos) return Fail(e, "api.host: kein Leerzeichen");
         c.api_host = v;
         return true;
       }},
      {"node.token", "node.token", FieldKind::kSecret,
       [](const NodeConfig& c) { return c.node_token; },
       [](NodeConfig& c, const std::string& v, std::string*) {
         c.node_token = v;
         return true;
       }},

      {"interval.measurement_ms", "iv.meas", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(static_cast<long>(c.measurement_interval_ms)); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetUnsigned(c.measurement_interval_ms, v, 1000, 3600000,
                            "interval.measurement_ms", e);
       }},
      {"interval.status_ms", "iv.stat", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(static_cast<long>(c.status_interval_ms)); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetUnsigned(c.status_interval_ms, v, 1000, 3600000, "interval.status_ms", e);
       }},

      {"failsafe.timeout_s", "fs.timeout", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(static_cast<long>(c.failsafe_timeout_s)); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetUnsigned(c.failsafe_timeout_s, v, 5, 86400, "failsafe.timeout_s", e);
       }},
      {"fallback.light_on_s", "fb.on", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(static_cast<long>(c.fallback_light_on_s)); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetUnsigned(c.fallback_light_on_s, v, 0, 86399, "fallback.light_on_s", e);
       }},
      {"fallback.light_off_s", "fb.off", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(static_cast<long>(c.fallback_light_off_s)); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetUnsigned(c.fallback_light_off_s, v, 0, 86399, "fallback.light_off_s", e);
       }},
      {"time.utc_offset_s", "tz.offset", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(static_cast<long>(c.local_utc_offset_s)); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetUnsigned(c.local_utc_offset_s, v, 0, 86399, "time.utc_offset_s", e);
       }},

      {"sensor.dht.enabled", "s.dht.en", FieldKind::kBool,
       [](const NodeConfig& c) { return Bool(c.dht_enabled); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetBoolField(c.dht_enabled, v, "sensor.dht.enabled", e);
       }},
      {"sensor.dht.pin", "s.dht.pin", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.dht_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.dht.pin", e)) return false;
         if (!IsInputCapablePin(pin)) {
           return Fail(e, "sensor.dht.pin: GPIO" + Num(pin) +
                              " ist nicht nutzbar (GPIO6–11 haengen am SPI-Flash)");
         }
         c.dht_pin = pin;
         return true;
       }},

      // ── SHT3x am I2C-Bus (WP-220) ─────────────────────────────────────────────
      //
      // **Beide Leitungen muessen ausgeben koennen.** I2C ist ein Open-Drain-Bus: Master
      // und Sensor ziehen dieselbe Leitung nach Masse. GPIO34–39 sind reine Eingaenge —
      // ein Bus daran kommt nie zustande, und das sieht aus wie ein nicht angeschlossener
      // Sensor.
      {"sensor.sht.sda", "s.sht.sda", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.sht_sda_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.sht.sda", e)) return false;
         if (!IsOutputCapablePin(pin)) {
           return Fail(e, "sensor.sht.sda: GPIO" + Num(pin) +
                              " kann nicht ausgeben. I2C ist ein Open-Drain-Bus; GPIO34–39 "
                              "sind reine Eingaenge und taugen dafuer nicht.");
         }
         if (pin == c.sht_scl_pin) {
           return Fail(e, "sensor.sht.sda: SDA und SCL liegen dann beide auf GPIO" + Num(pin) +
                              " — der Bus braucht zwei getrennte Leitungen");
         }
         c.sht_sda_pin = pin;
         return true;
       }},
      {"sensor.sht.scl", "s.sht.scl", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.sht_scl_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.sht.scl", e)) return false;
         if (!IsOutputCapablePin(pin)) {
           return Fail(e, "sensor.sht.scl: GPIO" + Num(pin) +
                              " kann nicht ausgeben. I2C ist ein Open-Drain-Bus; GPIO34–39 "
                              "sind reine Eingaenge und taugen dafuer nicht.");
         }
         if (pin == c.sht_sda_pin) {
           return Fail(e, "sensor.sht.scl: SDA und SCL liegen dann beide auf GPIO" + Num(pin) +
                              " — der Bus braucht zwei getrennte Leitungen");
         }
         c.sht_scl_pin = pin;
         return true;
       }},
      {"sensor.sht.enabled", "s.sht.en", FieldKind::kBool,
       [](const NodeConfig& c) { return Bool(c.sht_enabled); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         bool an = false;
         if (!ParseBool(v, &an)) return Fail(e, "sensor.sht.enabled: 0/1 oder false/true");
         // Die Pinpruefung auch hier, nicht nur an den Pins: sonst genuegt es, die
         // Reihenfolge zu tauschen, um an ihr vorbeizukommen (wie bei sensor.soil).
         if (an && (!IsOutputCapablePin(c.sht_sda_pin) || !IsOutputCapablePin(c.sht_scl_pin))) {
           return Fail(e, "sensor.sht.enabled: SDA (GPIO" + Num(c.sht_sda_pin) + ") und SCL "
                          "(GPIO" + Num(c.sht_scl_pin) +
                              ") muessen beide ausgeben koennen — erst die Pins setzen");
         }
         if (an && c.sht_sda_pin == c.sht_scl_pin) {
           return Fail(e, "sensor.sht.enabled: SDA und SCL liegen beide auf GPIO" +
                              Num(c.sht_sda_pin) + " — der Bus braucht zwei Leitungen");
         }
         c.sht_enabled = an;
         return true;
       }},

      // ── MLX90640 am I2C-Bus (WP-248) ─────────────────────────────────────────────
      {"sensor.thermal.sda", "s.th.sda", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.thermal_sda_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.thermal.sda", e)) return false;
         if (!IsOutputCapablePin(pin)) {
           return Fail(e, "sensor.thermal.sda: GPIO" + Num(pin) +
                              " kann nicht ausgeben. I2C ist ein Open-Drain-Bus.");
         }
         if (pin == c.thermal_scl_pin) {
           return Fail(e, "sensor.thermal.sda: SDA und SCL liegen dann beide auf GPIO" +
                              Num(pin) + " — der Bus braucht zwei getrennte Leitungen");
         }
         c.thermal_sda_pin = pin;
         return true;
       }},
      {"sensor.thermal.scl", "s.th.scl", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.thermal_scl_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.thermal.scl", e)) return false;
         if (!IsOutputCapablePin(pin)) {
           return Fail(e, "sensor.thermal.scl: GPIO" + Num(pin) +
                              " kann nicht ausgeben. I2C ist ein Open-Drain-Bus.");
         }
         if (pin == c.thermal_sda_pin) {
           return Fail(e, "sensor.thermal.scl: SDA und SCL liegen dann beide auf GPIO" +
                              Num(pin) + " — der Bus braucht zwei getrennte Leitungen");
         }
         c.thermal_scl_pin = pin;
         return true;
       }},
      {"sensor.thermal.enabled", "s.th.en", FieldKind::kBool,
       [](const NodeConfig& c) { return Bool(c.thermal_enabled); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         bool an = false;
         if (!ParseBool(v, &an)) return Fail(e, "sensor.thermal.enabled: 0/1 oder false/true");
         if (an &&
             (!IsOutputCapablePin(c.thermal_sda_pin) || !IsOutputCapablePin(c.thermal_scl_pin))) {
           return Fail(e, "sensor.thermal.enabled: SDA (GPIO" + Num(c.thermal_sda_pin) +
                              ") und SCL (GPIO" + Num(c.thermal_scl_pin) +
                              ") muessen beide ausgeben koennen — erst die Pins setzen");
         }
         if (an && c.thermal_sda_pin == c.thermal_scl_pin) {
           return Fail(e, "sensor.thermal.enabled: SDA und SCL liegen beide auf GPIO" +
                              Num(c.thermal_sda_pin) + " — der Bus braucht zwei Leitungen");
         }
         c.thermal_enabled = an;
         return true;
       }},
      {"sensor.thermal.interval_ms", "s.th.ms", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(static_cast<long>(c.thermal_interval_ms)); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         // 5000 ms untere Grenze: schneller ist am eigentlichen Sensor ohnehin nicht
         // sinnvoll (MLX90640-Refresh-Rate) und wuerde die Backend-Drossel
         // (`Settings.ingest_max_thermal_captures_per_minute`, Vorgabe 30) sofort reissen.
         return SetUnsigned(c.thermal_interval_ms, v, 5000, 3600000, "sensor.thermal.interval_ms",
                             e);
       }},

      // ── M5Stack NCIR (MLX90614) am I2C-Bus (WP-240c) ─────────────────────────────
      {"sensor.ncir.sda", "s.nc.sda", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.ncir_sda_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.ncir.sda", e)) return false;
         if (!IsOutputCapablePin(pin)) {
           return Fail(e, "sensor.ncir.sda: GPIO" + Num(pin) +
                              " kann nicht ausgeben. I2C ist ein Open-Drain-Bus; GPIO34–39 "
                              "sind reine Eingaenge und taugen dafuer nicht.");
         }
         if (pin == c.ncir_scl_pin) {
           return Fail(e, "sensor.ncir.sda: SDA und SCL liegen dann beide auf GPIO" + Num(pin) +
                              " — der Bus braucht zwei getrennte Leitungen");
         }
         c.ncir_sda_pin = pin;
         return true;
       }},
      {"sensor.ncir.scl", "s.nc.scl", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.ncir_scl_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.ncir.scl", e)) return false;
         if (!IsOutputCapablePin(pin)) {
           return Fail(e, "sensor.ncir.scl: GPIO" + Num(pin) +
                              " kann nicht ausgeben. I2C ist ein Open-Drain-Bus; GPIO34–39 "
                              "sind reine Eingaenge und taugen dafuer nicht.");
         }
         if (pin == c.ncir_sda_pin) {
           return Fail(e, "sensor.ncir.scl: SDA und SCL liegen dann beide auf GPIO" + Num(pin) +
                              " — der Bus braucht zwei getrennte Leitungen");
         }
         c.ncir_scl_pin = pin;
         return true;
       }},
      {"sensor.ncir.enabled", "s.nc.en", FieldKind::kBool,
       [](const NodeConfig& c) { return Bool(c.ncir_enabled); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         bool an = false;
         if (!ParseBool(v, &an)) return Fail(e, "sensor.ncir.enabled: 0/1 oder false/true");
         // Die Pinpruefung auch hier, nicht nur an den Pins: sonst genuegt es, die
         // Reihenfolge zu tauschen, um an ihr vorbeizukommen (wie bei sensor.sht).
         if (an && (!IsOutputCapablePin(c.ncir_sda_pin) || !IsOutputCapablePin(c.ncir_scl_pin))) {
           return Fail(e, "sensor.ncir.enabled: SDA (GPIO" + Num(c.ncir_sda_pin) + ") und SCL "
                          "(GPIO" + Num(c.ncir_scl_pin) +
                              ") muessen beide ausgeben koennen — erst die Pins setzen");
         }
         if (an && c.ncir_sda_pin == c.ncir_scl_pin) {
           return Fail(e, "sensor.ncir.enabled: SDA und SCL liegen beide auf GPIO" +
                              Num(c.ncir_sda_pin) + " — der Bus braucht zwei Leitungen");
         }
         c.ncir_enabled = an;
         return true;
       }},

      {"sensor.soil.pin", "s.soil.pin", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.soil_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.soil.pin", e)) return false;
         // **WP-166a.1a.** Drei Zeilen Pruefung ersparen eine Fehlersuche, die aussieht wie
         // ein Verdrahtungsfehler: ADC2 ist belegt, solange WLAN laeuft.
         if (!IsAdc1Pin(pin)) {
           return Fail(e, "sensor.soil.pin: GPIO" + Num(pin) +
                              " liegt auf ADC2 und ist unbenutzbar, solange WLAN laeuft. "
                              "Analogsensoren gehoeren an GPIO32–39 (ADC1).");
         }
         c.soil_pin = pin;
         return true;
       }},
      {"sensor.soil.enabled", "s.soil.en", FieldKind::kBool,
       [](const NodeConfig& c) { return Bool(c.soil_enabled); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         bool an = false;
         if (!ParseBool(v, &an)) return Fail(e, "sensor.soil.enabled: 0/1 oder false/true");
         // Die ADC1-Pruefung auch hier, nicht nur beim Pin: sonst genuegt es, den Pin vor dem
         // Einschalten zu setzen, um an der Pruefung vorbeizukommen.
         if (an && !IsAdc1Pin(c.soil_pin)) {
           return Fail(e, "sensor.soil.enabled: GPIO" + Num(c.soil_pin) +
                              " liegt nicht auf ADC1 (GPIO32–39) — erst sensor.soil.pin setzen");
         }
         c.soil_enabled = an;
         return true;
       }},
      {"sensor.soil.raw_dry", "s.soil.dry", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.soil_raw_dry); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetIntRange(c.soil_raw_dry, v, 0, 4095, "sensor.soil.raw_dry", e);
       }},
      {"sensor.soil.raw_wet", "s.soil.wet", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.soil_raw_wet); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetIntRange(c.soil_raw_wet, v, 0, 4095, "sensor.soil.raw_wet", e);
       }},
      {"sensor.soil.samples", "s.soil.n", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.soil_samples); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetIntRange(c.soil_samples, v, 1, 128, "sensor.soil.samples", e);
       }},

      // ── Waegezelle am HX711 (WP-175) ──────────────────────────────────────────────
      //
      // **Die Pins stehen vor dem Einschalten**, aus demselben Grund wie beim
      // Feuchtesensor: das Einschalten prueft sie.
      {"sensor.weight.dout", "s.wgt.dout", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.weight_dout_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.weight.dout", e)) return false;
         // **Keine ADC-Regel hier.** Der HX711 hat seinen eigenen Wandler; DOUT ist ein
         // gewoehnlicher Digitaleingang und darf deshalb auch auf GPIO34–39 liegen.
         if (!IsInputCapablePin(pin)) {
           return Fail(e, "sensor.weight.dout: GPIO" + Num(pin) +
                              " ist nicht nutzbar (GPIO6–11 haengen am SPI-Flash)");
         }
         c.weight_dout_pin = pin;
         return true;
       }},
      {"sensor.weight.sck", "s.wgt.sck", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.weight_sck_pin); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         int pin = 0;
         if (!SetIntRange(pin, v, 0, 39, "sensor.weight.sck", e)) return false;
         // **SCK muss ausgeben koennen.** GPIO34–39 sind reine Eingaenge; der Takt kaeme
         // dort nie an, und der HX711 liefert dann dauerhaft einen Anschlagwert — was wie
         // eine defekte Zelle aussieht.
         if (!IsOutputCapablePin(pin)) {
           return Fail(e, "sensor.weight.sck: GPIO" + Num(pin) +
                              " kann nicht ausgeben (GPIO34–39 sind reine Eingaenge). Der "
                              "Takt kaeme nie am HX711 an.");
         }
         c.weight_sck_pin = pin;
         return true;
       }},
      {"sensor.weight.enabled", "s.wgt.en", FieldKind::kBool,
       [](const NodeConfig& c) { return Bool(c.weight_enabled); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         bool an = false;
         if (!ParseBool(v, &an)) return Fail(e, "sensor.weight.enabled: 0/1 oder false/true");
         if (an && c.weight_dout_pin == c.weight_sck_pin) {
           return Fail(e, "sensor.weight.enabled: DOUT und SCK liegen beide auf GPIO" +
                              Num(c.weight_dout_pin) +
                              " — der HX711 braucht zwei getrennte Pins");
         }
         if (an && !IsOutputCapablePin(c.weight_sck_pin)) {
           return Fail(e, "sensor.weight.enabled: GPIO" + Num(c.weight_sck_pin) +
                              " kann nicht ausgeben — erst sensor.weight.sck setzen");
         }
         c.weight_enabled = an;
         return true;
       }},
      {"sensor.weight.raw_zero", "s.wgt.zero", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.weight_raw_zero); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetLongRange(c.weight_raw_zero, v, kHx711Min, kHx711Max,
                             "sensor.weight.raw_zero", e);
       }},
      {"sensor.weight.raw_known", "s.wgt.known", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.weight_raw_known); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetLongRange(c.weight_raw_known, v, kHx711Min, kHx711Max,
                             "sensor.weight.raw_known", e);
       }},
      {"sensor.weight.known_kg", "s.wgt.kg", FieldKind::kString,
       [](const NodeConfig& c) { return Dezimal(c.weight_known_kg); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         // Obergrenze 500 kg: vier 50-kg-Halbbruecken tragen zusammen rund 200 kg, und eine
         // Zahl darueber ist ein Tippfehler, kein Messaufbau.
         return SetDouble(c.weight_known_kg, v, 0.0, 500.0, "sensor.weight.known_kg", e);
       }},
      {"sensor.weight.samples", "s.wgt.n", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(c.weight_samples); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         return SetIntRange(c.weight_samples, v, 1,
                            static_cast<long>(kMaxLoadCellSamples), "sensor.weight.samples", e);
       }},

      {"ota.public_key", "ota.pubkey", FieldKind::kString,
       [](const NodeConfig& c) { return FirmwarePublicKeyHex(c); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         if (v.empty()) {
           c.firmware_public_key_set = false;
           for (std::size_t i = 0; i < kFirmwarePublicKeySize; ++i) c.firmware_public_key[i] = 0;
           return true;
         }
         std::uint8_t schluessel[kFirmwarePublicKeySize] = {};
         if (!ParseFirmwarePublicKey(v, schluessel, e)) return false;
         for (std::size_t i = 0; i < kFirmwarePublicKeySize; ++i) {
           c.firmware_public_key[i] = schluessel[i];
         }
         c.firmware_public_key_set = true;
         return true;
       }},

      {"actuator.count", "act.count", FieldKind::kInt,
       [](const NodeConfig& c) { return Num(static_cast<long>(c.actuator_count)); },
       [](NodeConfig& c, const std::string& v, std::string* e) {
         long anzahl = 0;
         if (!ParseLong(v, &anzahl)) return Fail(e, "actuator.count: ganze Zahl erwartet");
         // **Null ist gueltig** (WP-166a.5): ein reiner Sensor-Node hat keine Aktoren.
         if (anzahl < 0 || static_cast<std::size_t>(anzahl) > kMaxActuatorChannels) {
           return Fail(e, "actuator.count: 0…" + Num(static_cast<long>(kMaxActuatorChannels)));
         }
         // Wegfallende Kanaele werden geleert, damit ein spaeteres Heraufsetzen nicht die
         // Reste des vorigen Nodes wieder sichtbar macht.
         for (std::size_t i = static_cast<std::size_t>(anzahl); i < kMaxActuatorChannels; ++i) {
           c.actuators[i] = ActuatorChannelConfig{};
         }
         c.actuator_count = static_cast<std::size_t>(anzahl);
         return true;
       }},
  };
  return felder;
}

const ConfigField* FindConfigField(const std::string& key) {
  for (const ConfigField& feld : ConfigFields()) {
    if (key == feld.key) return &feld;
  }
  return nullptr;
}

bool SetConfigValue(NodeConfig& config, const std::string& key, const std::string& value,
                    std::string* error) {
  if (const ConfigField* feld = FindConfigField(key); feld != nullptr) {
    return feld->set(config, value, error);
  }

  std::size_t index = 0;
  std::string feldname;
  if (!SplitActuatorKey(key, &index, &feldname)) {
    return Fail(error, "unbekannter Schluessel '" + key + "'");
  }
  if (index >= kMaxActuatorChannels) {
    return Fail(error, "actuator." + Num(static_cast<long>(index)) + ": es gibt hoechstens " +
                           Num(static_cast<long>(kMaxActuatorChannels)) + " Kanaele");
  }
  ActuatorChannelConfig kanal = config.actuators[index];
  if (feldname == "id") {
    if (!SetTopicSafe(kanal.device_id, value, key.c_str(), error)) return false;
  } else if (feldname == "kind") {
    if (!TextToKind(value, &kanal.kind)) {
      return Fail(error, key + ": erlaubt sind relay, pwm, analog10v");
    }
  } else if (feldname == "pin") {
    int pin = 0;
    if (!SetIntRange(pin, value, 0, 39, key.c_str(), error)) return false;
    // **GPIO34–39 koennen nicht ausgeben** — ein Relais daran schaltet nie, und das sieht aus
    // wie ein defektes Relais. Gegenstueck zur ADC2-Falle beim Sensor.
    if (!IsOutputCapablePin(pin)) {
      return Fail(error, key + ": GPIO" + Num(pin) +
                             " kann nicht ausgeben (GPIO34–39 sind reine Eingaenge, GPIO6–11 "
                             "haengen am SPI-Flash)");
    }
    kanal.pin = pin;
  } else if (feldname == "ledc") {
    if (!SetIntRange(kanal.ledc_channel, value, -1, 15, key.c_str(), error)) return false;
  } else if (feldname == "roles") {
    if (!TextToRoles(value, &kanal, error)) return false;
  } else {
    return Fail(error, "unbekannter Schluessel '" + key + "'");
  }
  config.actuators[index] = kanal;
  // Ein Kanal, der beschrieben wird, zaehlt auch mit. Sonst muesste man `actuator.count` in
  // der richtigen Reihenfolge setzen, und ein vergessenes `count` liesse den gerade
  // eingetragenen Kanal wirkungslos — ohne Fehlermeldung.
  if (index + 1 > config.actuator_count) config.actuator_count = index + 1;
  return true;
}

bool GetConfigValue(const NodeConfig& config, const std::string& key, std::string* out,
                    std::string* error) {
  if (const ConfigField* feld = FindConfigField(key); feld != nullptr) {
    *out = feld->kind == FieldKind::kSecret ? MaskSecret(feld->get(config)) : feld->get(config);
    return true;
  }
  std::size_t index = 0;
  std::string feldname;
  if (!SplitActuatorKey(key, &index, &feldname) || index >= config.actuator_count) {
    return Fail(error, "unbekannter Schluessel '" + key + "'");
  }
  const ActuatorChannelConfig& kanal = config.actuators[index];
  if (feldname == "id") {
    *out = kanal.device_id;
  } else if (feldname == "kind") {
    *out = KindToText(kanal.kind);
  } else if (feldname == "pin") {
    *out = Num(kanal.pin);
  } else if (feldname == "ledc") {
    *out = Num(kanal.ledc_channel);
  } else if (feldname == "roles") {
    *out = RolesToText(kanal);
  } else {
    return Fail(error, "unbekannter Schluessel '" + key + "'");
  }
  return true;
}

std::vector<std::pair<std::string, std::string>> DumpConfig(const NodeConfig& config) {
  std::vector<std::pair<std::string, std::string>> eintraege;
  for (const ConfigField& feld : ConfigFields()) {
    const std::string wert =
        feld.kind == FieldKind::kSecret ? MaskSecret(feld.get(config)) : feld.get(config);
    eintraege.emplace_back(feld.key, wert);
  }
  for (std::size_t i = 0; i < config.actuator_count; ++i) {
    const std::string prefix = "actuator." + Num(static_cast<long>(i)) + ".";
    const ActuatorChannelConfig& kanal = config.actuators[i];
    eintraege.emplace_back(prefix + "id", kanal.device_id);
    eintraege.emplace_back(prefix + "kind", KindToText(kanal.kind));
    eintraege.emplace_back(prefix + "pin", Num(kanal.pin));
    eintraege.emplace_back(prefix + "ledc", Num(kanal.ledc_channel));
    eintraege.emplace_back(prefix + "roles", RolesToText(kanal));
  }
  return eintraege;
}

std::vector<std::string> ValidateConfig(const NodeConfig& config) {
  std::vector<std::string> fehler;

  if (config.soil_enabled && !IsAdc1Pin(config.soil_pin)) {
    fehler.push_back("Substratfeuchte an GPIO" + Num(config.soil_pin) +
                     ": ADC2 ist unbenutzbar, solange WLAN laeuft (GPIO32–39 nehmen)");
  }
  if (config.dht_enabled && !IsInputCapablePin(config.dht_pin)) {
    fehler.push_back("DHT an GPIO" + Num(config.dht_pin) + ": dieser Pin ist nicht nutzbar");
  }
  if (config.weight_enabled) {
    if (config.weight_dout_pin == config.weight_sck_pin) {
      fehler.push_back("Waegezelle: DOUT und SCK liegen beide auf GPIO" +
                       Num(config.weight_dout_pin) + " — der HX711 braucht zwei Pins");
    }
    if (!IsOutputCapablePin(config.weight_sck_pin)) {
      fehler.push_back("Waegezelle: GPIO" + Num(config.weight_sck_pin) +
                       " kann nicht ausgeben — der Takt kaeme nie am HX711 an");
    }
    if (!IsInputCapablePin(config.weight_dout_pin)) {
      fehler.push_back("Waegezelle: GPIO" + Num(config.weight_dout_pin) + " ist nicht nutzbar");
    }
    // **Zwei Sensoren auf demselben Pin messen beide Unsinn**, und keiner der beiden meldet
    // einen Fehler — das ist die teuerste Art Verdrahtungsfehler.
    if (config.soil_enabled && (config.soil_pin == config.weight_dout_pin ||
                                config.soil_pin == config.weight_sck_pin)) {
      fehler.push_back("GPIO" + Num(config.soil_pin) +
                       " ist doppelt belegt (Substratfeuchte und Waegezelle)");
    }
    if (config.dht_enabled && (config.dht_pin == config.weight_dout_pin ||
                               config.dht_pin == config.weight_sck_pin)) {
      fehler.push_back("GPIO" + Num(config.dht_pin) +
                       " ist doppelt belegt (DHT und Waegezelle)");
    }
  }
  // ── Der I2C-Bus und seine Nachbarn (WP-220) ─────────────────────────────────────
  //
  // **Am Grove-Stecker des Atom Lite liegen genau zwei Pins**, und drei Sensorarten haben
  // sie als Vorgabe: SHT3x (SDA/SCL), Waegezelle (DOUT/SCK) und der Analogeingang der
  // Substratfeuchte. Zwei davon gleichzeitig einzuschalten ergibt keinen Fehler auf dem
  // Bus, sondern zwei Sensoren, die beide Unsinn messen und keiner davon meldet es.
  if (config.sht_enabled && config.dht_enabled) {
    // **Beide melden `temperature` und `humidity`.** In einer Nachricht stuende dieselbe
    // Groesse zweimal; der Server schreibt auf `(time, sensor_id)` mit
    // `ON CONFLICT DO UPDATE`, also gewinnt der zuletzt gesendete — still, und ohne dass
    // jemand sieht, welcher Sensor die Kurve gerade zeichnet.
    fehler.push_back(
        "DHT22 und SHT3x sind beide an: sie melden dieselben Groessen (temperature, "
        "humidity), und in der Anlage gewinnt still einer von beiden. Einen abschalten.");
  }
  if (config.sht_enabled) {
    if (config.sht_sda_pin == config.sht_scl_pin) {
      fehler.push_back("SHT3x: SDA und SCL liegen beide auf GPIO" + Num(config.sht_sda_pin) +
                       " — der I2C-Bus braucht zwei Leitungen");
    }
    if (!IsOutputCapablePin(config.sht_sda_pin) || !IsOutputCapablePin(config.sht_scl_pin)) {
      fehler.push_back("SHT3x: SDA (GPIO" + Num(config.sht_sda_pin) + ") und SCL (GPIO" +
                       Num(config.sht_scl_pin) +
                       ") muessen ausgeben koennen — I2C ist ein Open-Drain-Bus");
    }
    if (config.weight_enabled &&
        (config.sht_sda_pin == config.weight_dout_pin ||
         config.sht_sda_pin == config.weight_sck_pin ||
         config.sht_scl_pin == config.weight_dout_pin ||
         config.sht_scl_pin == config.weight_sck_pin)) {
      fehler.push_back(
          "GPIO " + Num(config.sht_sda_pin) + "/" + Num(config.sht_scl_pin) +
          " ist doppelt belegt (SHT3x und Waegezelle) — am Grove-Stecker gibt es zwei Pins, "
          "und beide Sensoren wollen sie");
    }
    if (config.soil_enabled &&
        (config.soil_pin == config.sht_sda_pin || config.soil_pin == config.sht_scl_pin)) {
      fehler.push_back("GPIO" + Num(config.soil_pin) +
                       " ist doppelt belegt (Substratfeuchte und SHT3x)");
    }
    if (config.dht_enabled &&
        (config.dht_pin == config.sht_sda_pin || config.dht_pin == config.sht_scl_pin)) {
      fehler.push_back("GPIO" + Num(config.dht_pin) + " ist doppelt belegt (DHT und SHT3x)");
    }
  }
  if (config.thermal_enabled) {
    if (config.thermal_sda_pin == config.thermal_scl_pin) {
      fehler.push_back("Thermalkamera: SDA und SCL liegen beide auf GPIO" +
                       Num(config.thermal_sda_pin) + " — der I2C-Bus braucht zwei Leitungen");
    }
    if (!IsOutputCapablePin(config.thermal_sda_pin) ||
        !IsOutputCapablePin(config.thermal_scl_pin)) {
      fehler.push_back("Thermalkamera: SDA (GPIO" + Num(config.thermal_sda_pin) + ") und SCL "
                       "(GPIO" + Num(config.thermal_scl_pin) +
                       ") muessen ausgeben koennen — I2C ist ein Open-Drain-Bus");
    }
    // **Kein GPIO-Konflikt wie bei SHT3x/Waage — dieselben Pins sind hier der Normalfall,
    // nicht der Fehlerfall.** I2C traegt mehrere Geraete auf einem Draht, solange ihre
    // Busadressen sich unterscheiden (SHT3x und MLX90640 tun das). Ein Fehler ist es erst,
    // wenn beide Sensoren **unterschiedliche** Pins fuer denselben physischen Bus angeben —
    // das waere keine Konfiguration, sondern zwei Behauptungen ueber denselben Draht, und
    // `ApplyConfigToHardware()` (main.cpp) kann `Wire.begin()` nur einmal aufrufen.
    if (config.sht_enabled && (config.thermal_sda_pin != config.sht_sda_pin ||
                               config.thermal_scl_pin != config.sht_scl_pin)) {
      fehler.push_back(
          "SHT3x (GPIO" + Num(config.sht_sda_pin) + "/" + Num(config.sht_scl_pin) +
          ") und Thermalkamera (GPIO" + Num(config.thermal_sda_pin) + "/" +
          Num(config.thermal_scl_pin) +
          ") sind auf verschiedene Pins gesetzt — physisch ist es aber derselbe I2C-Bus. "
          "Beide auf dieselben zwei Pins setzen.");
    }
  }
  if (config.ncir_enabled) {
    if (config.ncir_sda_pin == config.ncir_scl_pin) {
      fehler.push_back("NCIR: SDA und SCL liegen beide auf GPIO" + Num(config.ncir_sda_pin) +
                       " — der I2C-Bus braucht zwei Leitungen");
    }
    if (!IsOutputCapablePin(config.ncir_sda_pin) || !IsOutputCapablePin(config.ncir_scl_pin)) {
      fehler.push_back("NCIR: SDA (GPIO" + Num(config.ncir_sda_pin) + ") und SCL (GPIO" +
                       Num(config.ncir_scl_pin) +
                       ") muessen ausgeben koennen — I2C ist ein Open-Drain-Bus");
    }
    if (config.weight_enabled &&
        (config.ncir_sda_pin == config.weight_dout_pin ||
         config.ncir_sda_pin == config.weight_sck_pin ||
         config.ncir_scl_pin == config.weight_dout_pin ||
         config.ncir_scl_pin == config.weight_sck_pin)) {
      fehler.push_back(
          "GPIO " + Num(config.ncir_sda_pin) + "/" + Num(config.ncir_scl_pin) +
          " ist doppelt belegt (NCIR und Waegezelle) — am Grove-Stecker gibt es zwei Pins, "
          "und beide Sensoren wollen sie");
    }
    if (config.soil_enabled &&
        (config.soil_pin == config.ncir_sda_pin || config.soil_pin == config.ncir_scl_pin)) {
      fehler.push_back("GPIO" + Num(config.soil_pin) +
                       " ist doppelt belegt (Substratfeuchte und NCIR)");
    }
    if (config.dht_enabled &&
        (config.dht_pin == config.ncir_sda_pin || config.dht_pin == config.ncir_scl_pin)) {
      fehler.push_back("GPIO" + Num(config.dht_pin) + " ist doppelt belegt (DHT und NCIR)");
    }
    // **Derselbe physische Bus wie SHT3x/Thermalkamera, kein GPIO-Konflikt im I2C-Sinn**
    // (dieselbe Begruendung wie beim SHT3x/Thermalkamera-Vergleich oben) — aber
    // `ApplyConfigToHardware()` (main.cpp) ruft `Wire.begin()` nur einmal auf, darum
    // muessen alle aktiven I2C-Sensoren dieselben zwei Pins angeben.
    if (config.sht_enabled &&
        (config.ncir_sda_pin != config.sht_sda_pin || config.ncir_scl_pin != config.sht_scl_pin)) {
      fehler.push_back(
          "SHT3x (GPIO" + Num(config.sht_sda_pin) + "/" + Num(config.sht_scl_pin) +
          ") und NCIR (GPIO" + Num(config.ncir_sda_pin) + "/" + Num(config.ncir_scl_pin) +
          ") sind auf verschiedene Pins gesetzt — physisch ist es aber derselbe I2C-Bus. "
          "Beide auf dieselben zwei Pins setzen.");
    }
    if (config.thermal_enabled && (config.ncir_sda_pin != config.thermal_sda_pin ||
                                   config.ncir_scl_pin != config.thermal_scl_pin)) {
      fehler.push_back(
          "Thermalkamera (GPIO" + Num(config.thermal_sda_pin) + "/" +
          Num(config.thermal_scl_pin) + ") und NCIR (GPIO" + Num(config.ncir_sda_pin) + "/" +
          Num(config.ncir_scl_pin) +
          ") sind auf verschiedene Pins gesetzt — physisch ist es aber derselbe I2C-Bus. "
          "Beide auf dieselben zwei Pins setzen.");
    }
  }

  if (config.fallback_light_on_s == config.fallback_light_off_s) {
    fehler.push_back(
        "fallback.light_on_s und fallback.light_off_s sind gleich — daraus ergibt sich kein "
        "Lichtplan");
  }

  for (std::size_t i = 0; i < config.actuator_count; ++i) {
    const ActuatorChannelConfig& kanal = config.actuators[i];
    const std::string wo = "actuator." + Num(static_cast<long>(i));
    if (kanal.device_id.empty()) {
      fehler.push_back(wo + ": keine device_id — der Node abonniert sonst kein .../set");
      continue;
    }
    if (!IsOutputCapablePin(kanal.pin)) {
      fehler.push_back(wo + " (" + kanal.device_id + "): GPIO" + Num(kanal.pin) +
                       " kann nicht ausgeben");
    }
    const bool braucht_ledc = kanal.kind != ActuatorChannelConfig::Kind::kRelay;
    if (braucht_ledc && (kanal.ledc_channel < 0 || kanal.ledc_channel > 15)) {
      fehler.push_back(wo + " (" + kanal.device_id + "): " + KindToText(kanal.kind) +
                       " braucht einen ledc-Kanal 0…15");
    }
    for (std::size_t j = i + 1; j < config.actuator_count; ++j) {
      const ActuatorChannelConfig& anderer = config.actuators[j];
      if (!anderer.device_id.empty() && anderer.device_id == kanal.device_id) {
        fehler.push_back("device_id '" + kanal.device_id + "' ist doppelt vergeben (" + wo +
                         " und actuator." + Num(static_cast<long>(j)) + ")");
      }
      if (anderer.pin == kanal.pin) {
        fehler.push_back("GPIO" + Num(kanal.pin) + " ist doppelt belegt (" + wo +
                         " und actuator." + Num(static_cast<long>(j)) + ")");
      }
      if (braucht_ledc && anderer.kind != ActuatorChannelConfig::Kind::kRelay &&
          anderer.ledc_channel == kanal.ledc_channel) {
        // Zwei Kanaele auf demselben ledc-Kanal teilen sich einen Tastgrad: der zuletzt
        // geschriebene Wert gilt fuer beide. Das sieht aus wie ein Geraet, das von selbst
        // umspringt.
        fehler.push_back("ledc-Kanal " + Num(kanal.ledc_channel) + " ist doppelt belegt (" + wo +
                         " und actuator." + Num(static_cast<long>(j)) + ")");
      }
    }
  }
  return fehler;
}

std::vector<std::string> MissingConfig(const NodeConfig& config) {
  std::vector<std::string> fehlt;
  if (config.node_id.empty()) fehlt.push_back("node.id — ohne Kennung kein Topic");
  if (config.grow_id.empty()) fehlt.push_back("node.grow — die dreistellige Grow-Nummer");
  if (config.sensor_source.empty()) {
    fehlt.push_back("node.source — die Quelle der Messwerte (Zone oder Node-ID)");
  }
  if (config.wifi_ssid.empty()) fehlt.push_back("wifi.ssid — der Node bleibt ohne Netz");
  if (config.mqtt_host.empty()) fehlt.push_back("mqtt.host — der Node findet keinen Hub");
  // **`mqtt.ca` ist seit WP-211 keine Pflicht mehr.** Ist es leer, nimmt der Node die
  // oeffentlichen Wurzeln aus dem Abbild (`src/trust_roots.h`, dieselben, die der
  // HTTPS-Weg benutzt) — und die passen zu einem Let's-Encrypt-Zertifikat, wie eine
  // Cloud-Instanz es hat.
  //
  // Hier stand „mqtt.ca — TLS ist an, aber ohne CA scheitert jede Verbindung". Der Satz
  // war richtig, solange es nur die Haus-CA gab (ADR-0017); mit den eingebauten Wurzeln
  // haette er das Speichern einer voelig gueltigen Konfiguration verhindert.
  //
  // **Und andersherum geht es nicht:** ein PEM passt nicht durch `SET mqtt.ca` — die
  // Zeilengrenze des Protokolls sind 128 Byte (der UART-FIFO), ein Wurzelzertifikat ist
  // rund zehnmal so lang. Wer eine eigene CA will, baut sie ins Abbild oder benutzt 1883
  // im eigenen Netz.
  if (!config.firmware_public_key_set) {
    // **Der Punkt, der leicht zu uebersehen ist** (WP-166a.2): ohne diesen Wert nimmt der
    // Node kein einziges OTA-Update dieser Anlage an — und faellt damit erst Monate spaeter
    // auf, wenn er als Einziger auf einer alten Version steht.
    fehlt.push_back(
        "ota.public_key — ohne den Signierschluessel dieser Anlage nimmt der Node kein "
        "OTA-Update an (GET /api/v1/firmware/signing-key)");
  }
  if (!config.dht_enabled && !config.sht_enabled && !config.soil_enabled &&
      !config.weight_enabled && !config.thermal_enabled && !config.ncir_enabled) {
    fehlt.push_back("kein Sensor aktiviert — der Node meldet nur Statusnachrichten");
  }
  if (config.soil_enabled && config.soil_raw_dry == config.soil_raw_wet) {
    fehlt.push_back(
        "sensor.soil.raw_dry/raw_wet — unkalibriert, die Substratfeuchte wird nicht "
        "veroeffentlicht");
  }
  if (config.weight_enabled) {
    const LoadCellCalibration kalibrierung{config.weight_raw_zero, config.weight_raw_known,
                                           config.weight_known_kg};
    if (!IsCalibrated(kalibrierung)) {
      fehlt.push_back(
          "sensor.weight.raw_zero/raw_known/known_kg — die Waage ist nicht tariert und hat "
          "kein bekanntes Gewicht gesehen; es wird nichts veroeffentlicht");
    }
  }
  return fehlt;
}

bool ParseFirmwarePublicKey(const std::string& hex, std::uint8_t* out, std::string* error) {
  if (out == nullptr) return Fail(error, "kein Ziel");
  if (hex.size() != kFirmwarePublicKeySize * 2) {
    return Fail(error, "ota.public_key: " + std::to_string(kFirmwarePublicKeySize * 2) +
                           " Hex-Zeichen erwartet, " + std::to_string(hex.size()) + " bekommen "
                           "(public_key_hex aus GET /api/v1/firmware/signing-key)");
  }
  for (std::size_t i = 0; i < kFirmwarePublicKeySize; ++i) {
    const int hoch = HexNibble(hex[2 * i]);
    const int niedrig = HexNibble(hex[2 * i + 1]);
    if (hoch < 0 || niedrig < 0) {
      return Fail(error, "ota.public_key: kein Hex an Position " + std::to_string(2 * i));
    }
    out[i] = static_cast<std::uint8_t>((hoch << 4) | niedrig);
  }
  // Ein PEM-Block oder ein komprimierter Punkt (0x02/0x03) faellt hier auf. mbedtls wuerde
  // ihn spaeter ablehnen — aber erst beim ersten OTA-Versuch, also Monate danach.
  if (out[0] != 0x04) {
    return Fail(error,
                "ota.public_key: erwartet wird der unkomprimierte P-256-Punkt (beginnt mit 04)");
  }
  return true;
}

std::string FirmwarePublicKeyHex(const NodeConfig& config) {
  if (!config.firmware_public_key_set) return "";
  static const char* ziffern = "0123456789abcdef";
  std::string hex;
  hex.reserve(kFirmwarePublicKeySize * 2);
  for (std::size_t i = 0; i < kFirmwarePublicKeySize; ++i) {
    hex += ziffern[config.firmware_public_key[i] >> 4];
    hex += ziffern[config.firmware_public_key[i] & 0x0F];
  }
  return hex;
}

}  // namespace motherplant
