#include "core/http_codec.h"

#include "core/json.h"

namespace motherplant {

std::string BuildIngestPayload(const std::string& node_id,
                               const std::vector<std::pair<std::string, double>>& measurements,
                               const std::string& timestamp_iso8601) {
  std::string payload = "{\"measurements\":[";
  for (std::size_t i = 0; i < measurements.size(); ++i) {
    if (i > 0) payload += ",";
    payload += "{";
    if (!timestamp_iso8601.empty()) {
      payload += "\"timestamp\":" + JsonString(timestamp_iso8601) + ",";
    }
    payload += "\"node_id\":" + JsonString(node_id);
    payload += ",\"type\":" + JsonString(measurements[i].first);
    payload += ",\"value\":" + JsonNumber(measurements[i].second);
    payload += "}";
  }
  payload += "]}";
  return payload;
}

}  // namespace motherplant
