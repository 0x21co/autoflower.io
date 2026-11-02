#include "core/json.h"

#include <cstdio>

namespace motherplant {

std::string JsonNumber(double value) {
  char buffer[32];
  std::snprintf(buffer, sizeof(buffer), "%g", value);
  return std::string(buffer);
}

std::string JsonString(const std::string& value) {
  std::string out = "\"";
  for (const char raw : value) {
    const unsigned char c = static_cast<unsigned char>(raw);
    switch (c) {
      case '"': out += "\\\""; break;
      case '\\': out += "\\\\"; break;
      case '\n': out += "\\n"; break;
      case '\r': out += "\\r"; break;
      case '\t': out += "\\t"; break;
      default:
        if (c < 0x20) {
          // Steuerzeichen sind in JSON nicht roh erlaubt. Sie kommen in einer Node-Kennung
          // nicht vor — aber "kommt nicht vor" ist keine Kodierung, und der Empfaenger
          // lehnt das ganze Dokument ab, nicht das Zeichen.
          char escape[7];
          std::snprintf(escape, sizeof(escape), "\\u%04x", c);
          out += escape;
        } else {
          // **Kein UTF-8-Umbau.** Gueltiges UTF-8 ist in JSON gueltig; die Bytes wandern
          // unveraendert durch. Ungueltiges bliebe ungueltig — das faellt am Empfaenger auf
          // und wird hier nicht stillschweigend zurechtgebogen.
          out += raw;
        }
    }
  }
  out += "\"";
  return out;
}

}  // namespace motherplant
