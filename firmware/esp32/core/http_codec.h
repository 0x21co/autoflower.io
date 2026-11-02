#ifndef MOTHERPLANT_CORE_HTTP_CODEC_H
#define MOTHERPLANT_CORE_HTTP_CODEC_H

// Der Messwert-Stapel für den HTTPS-Weg (WP-186a, ADR-0026).
//
// **Ein anderes Format als über MQTT, und das ist keine Nachlässigkeit.** Der Broker bekommt
// ein flaches Objekt je Node (`{"timestamp":…,"measurements":{"temperature":21.4}}`), weil
// der Topic-Baum schon sagt, wer sendet. Der Endpunkt `POST /api/v1/measurements` nimmt
// dagegen eine **Liste einzeln adressierter Werte** entgegen (`backend/sensors/schemas.py`):
// jeder trägt `node_id` und `type`, und genau darüber löst der Server den Sensor auf.
//
// **Der Zeitstempel ist der wichtigste Teil dieser Datei.** Der Server schreibt mit
// `ON CONFLICT DO UPDATE` auf `(time, sensor_id)` — ein erneut geschickter Stapel
// überschreibt sich damit selbst, und ein Idempotenzschlüssel ist unnötig. **Das gilt aber
// nur, wenn der Node seine eigene Zeit mitschickt.** Fehlt sie, setzt der Server die
// Empfangszeit ein, und dieselbe Messung bekommt bei jeder Wiederholung eine neue Zeit —
// dann sind es doch Dubletten, nur mit anderem Namen (ADR-0026, Korrektur vom 2026-09-06).

#include <string>
#include <utility>
#include <vector>

namespace motherplant {

/// Der JSON-Rumpf für `POST /api/v1/measurements`.
///
/// `timestamp_iso8601` ist leer, solange die Uhr des Nodes nicht steht. **Dann entsteht kein
/// Stapel** — der Aufrufer prüft das, denn ein Wert ohne eigene Zeit ist auf diesem Weg
/// schlechter als kein Wert: er sieht aus wie eine Messung und ist eine Wiederholung.
std::string BuildIngestPayload(const std::string& node_id,
                               const std::vector<std::pair<std::string, double>>& measurements,
                               const std::string& timestamp_iso8601);

}  // namespace motherplant

#endif  // MOTHERPLANT_CORE_HTTP_CODEC_H
