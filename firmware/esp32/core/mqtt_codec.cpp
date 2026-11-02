#include "core/mqtt_codec.h"

#include "core/json.h"

#include <cctype>
#include <cstdio>
#include <cstdlib>

namespace motherplant {

namespace {

std::string Trim(const std::string& text) {
  std::size_t begin = 0;
  while (begin < text.size() && std::isspace(static_cast<unsigned char>(text[begin]))) ++begin;
  std::size_t end = text.size();
  while (end > begin && std::isspace(static_cast<unsigned char>(text[end - 1]))) --end;
  return text.substr(begin, end - begin);
}

// Sucht "key": <wert> im flachen JSON-Objekt und liefert den Rohtext des Werts (bis zum
// nächsten Komma oder der schliessenden Klammer). Reicht für die hier vorkommenden Formen —
// flache Objekte aus Bool/Zahl, keine Verschachtelung, keine Strings mit Escapes.
bool FindRawValue(const std::string& json, const std::string& key, std::string* out_raw) {
  const std::string needle = "\"" + key + "\"";
  const std::size_t key_pos = json.find(needle);
  if (key_pos == std::string::npos) return false;
  std::size_t colon = json.find(':', key_pos + needle.size());
  if (colon == std::string::npos) return false;
  std::size_t value_start = colon + 1;
  while (value_start < json.size() && std::isspace(static_cast<unsigned char>(json[value_start]))) {
    ++value_start;
  }
  std::size_t value_end = value_start;
  while (value_end < json.size() && json[value_end] != ',' && json[value_end] != '}') {
    ++value_end;
  }
  *out_raw = Trim(json.substr(value_start, value_end - value_start));
  return !out_raw->empty();
}

// Entfernt umschliessende Anführungszeichen von einem FindRawValue-Ergebnis. Kein
// Escape-Handling: die hier vorkommenden Strings (Version, URL, Hex) enthalten selbst keine
// Anführungszeichen.
bool UnquoteString(const std::string& raw, std::string* out_value) {
  if (raw.size() < 2 || raw.front() != '"' || raw.back() != '"') return false;
  *out_value = raw.substr(1, raw.size() - 2);
  return true;
}

bool IsHex(const std::string& text) {
  if (text.empty()) return false;
  for (const char c : text) {
    if (!std::isxdigit(static_cast<unsigned char>(c))) return false;
  }
  return true;
}

bool TryParseDouble(const std::string& text, double* out_value) {
  if (text.empty()) return false;
  char* end = nullptr;
  const double parsed = std::strtod(text.c_str(), &end);
  if (end != text.c_str() + text.size()) return false;
  *out_value = parsed;
  return true;
}

}  // namespace

std::string BuildMeasurementsPayload(const std::vector<std::pair<std::string, double>>& measurements,
                                      const std::string& timestamp_iso8601) {
  std::string payload = "{";
  bool wrote_field = false;
  if (!timestamp_iso8601.empty()) {
    payload += "\"timestamp\":\"" + timestamp_iso8601 + "\"";
    wrote_field = true;
  }
  if (wrote_field) payload += ",";
  payload += "\"measurements\":{";
  for (std::size_t i = 0; i < measurements.size(); ++i) {
    if (i > 0) payload += ",";
    payload += "\"" + measurements[i].first + "\":" + JsonNumber(measurements[i].second);
  }
  payload += "}}";
  return payload;
}

std::string BuildStatusPayload(std::uint32_t uptime_s, const std::string& firmware_version,
                                int rssi_dbm, std::uint32_t free_heap_bytes) {
  char buffer[160];
  std::snprintf(buffer, sizeof(buffer),
                "{\"uptime_s\":%u,\"firmware\":\"%s\",\"rssi\":%d,\"free_heap\":%u}",
                static_cast<unsigned int>(uptime_s), firmware_version.c_str(), rssi_dbm,
                static_cast<unsigned int>(free_heap_bytes));
  return std::string(buffer);
}

std::string BuildDeviceStatePayload(bool power, double output_percent, bool has_power_w,
                                     double power_w) {
  std::string payload = "{\"power\":";
  payload += power ? "true" : "false";
  payload += ",\"output\":" + JsonNumber(output_percent);
  if (has_power_w) {
    payload += ",\"power_w\":" + JsonNumber(power_w);
  }
  payload += "}";
  return payload;
}

SetCommand ParseSetCommand(const std::string& raw_payload) {
  SetCommand result;
  const std::string payload = Trim(raw_payload);
  if (payload.empty()) return result;

  if (payload.front() == '{') {
    // Vollständige Form. Beide Felder sind optional — nur setzen, was vorhanden ist, statt
    // beide als "false"/"0" zu erfinden.
    std::string raw;
    if (FindRawValue(payload, "power", &raw)) {
      if (raw == "true") {
        result.has_power = true;
        result.power = true;
      } else if (raw == "false") {
        result.has_power = true;
        result.power = false;
      }
    }
    if (FindRawValue(payload, "output", &raw)) {
      double value = 0.0;
      if (TryParseDouble(raw, &value)) {
        result.has_output = true;
        result.output = value;
      }
    }
    result.valid = result.has_power || result.has_output;
    return result;
  }

  // "ON"/"OFF" — nur power, output bleibt bewusst unangetastet: eine gedimmte Lampe soll beim
  // reinen Einschalten nicht auf einen erfundenen Prozentwert springen.
  if (payload == "ON") {
    result.valid = true;
    result.has_power = true;
    result.power = true;
    return result;
  }
  if (payload == "OFF") {
    result.valid = true;
    result.has_power = true;
    result.power = false;
    return result;
  }

  // Bare Zahl — Prozent. power ergibt sich aus dem Wert: 0 % heisst aus, alles darüber an.
  double value = 0.0;
  if (TryParseDouble(payload, &value)) {
    result.valid = true;
    result.has_output = true;
    result.output = value;
    result.has_power = true;
    result.power = value > 0.0;
    return result;
  }

  return result;  // valid bleibt false — der Aufrufer muss das als Fehler behandeln.
}

OtaCommand ParseOtaCommand(const std::string& payload) {
  OtaCommand result;
  std::string raw;

  if (!FindRawValue(payload, "version", &raw) || !UnquoteString(raw, &result.version)) return result;
  if (!FindRawValue(payload, "url", &raw) || !UnquoteString(raw, &result.url)) return result;
  if (!FindRawValue(payload, "sha256", &raw) || !UnquoteString(raw, &result.sha256_hex)) return result;
  if (!IsHex(result.sha256_hex) || result.sha256_hex.size() != 64) return result;  // SHA-256: 32 Byte
  if (!FindRawValue(payload, "signature", &raw) || !UnquoteString(raw, &result.signature_hex)) {
    return result;
  }
  if (!IsHex(result.signature_hex)) return result;

  result.valid = true;
  return result;
}

}  // namespace motherplant
