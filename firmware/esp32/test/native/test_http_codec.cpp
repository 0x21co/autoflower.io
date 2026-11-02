// Nativer Test für den Messwert-Stapel des HTTPS-Wegs (WP-186a, ADR-0026).
#include "core/http_codec.h"
#include "test_framework.h"

using motherplant::BuildIngestPayload;

namespace {

void EachValueCarriesNodeAndTypeBecauseTheServerResolvesTheSensorFromThem() {
  // Der Endpunkt kennt die Sensor-UUIDs, der Node nicht. `node_id` + `type` ist die
  // Alternative, die `backend/sensors/schemas.py` dafuer ausdruecklich vorsieht.
  const auto payload =
      BuildIngestPayload("node-zelt-a", {{"temperature", 21.4}}, "2026-09-06T19:30:00Z");
  GM_CHECK(payload ==
           "{\"measurements\":[{\"timestamp\":\"2026-09-06T19:30:00Z\","
           "\"node_id\":\"node-zelt-a\",\"type\":\"temperature\",\"value\":21.4}]}");
}

void EveryValueCarriesItsOwnTimestampBecauseThatIsWhatMakesAResendHarmless() {
  // Der Server schreibt mit ON CONFLICT DO UPDATE auf (time, sensor_id). Ohne eigene Zeit
  // setzt er die Empfangszeit ein — und derselbe Wert bekaeme bei jeder Wiederholung eine
  // neue Zeit. Genau dann waeren es Dubletten, und ein Idempotenzschluessel muesste her.
  const auto payload = BuildIngestPayload(
      "node-a", {{"temperature", 21.0}, {"humidity", 55.0}}, "2026-09-06T19:30:00Z");
  std::size_t treffer = 0;
  for (std::size_t i = payload.find("\"timestamp\""); i != std::string::npos;
       i = payload.find("\"timestamp\"", i + 1)) {
    ++treffer;
  }
  GM_CHECK(treffer == 2);
}

void WithoutAClockNoTimestampIsInventedForTheValues() {
  // Eine erfundene Zeit waere schlimmer als keine — sie saehe aus wie eine Messung. Ob ohne
  // Uhr ueberhaupt gesendet wird, entscheidet der Aufrufer; dieser Bauer luegt nicht.
  const auto payload = BuildIngestPayload("node-a", {{"temperature", 21.0}}, "");
  GM_CHECK(payload.find("timestamp") == std::string::npos);
}

void AnIdentifierWithAQuoteDoesNotBreakTheWholeDocument() {
  // Ohne Maskierung lehnt der Empfaenger den **ganzen** Stapel ab, nicht das Zeichen — und
  // beim Node sieht das aus wie „der Server nimmt meine Werte nicht".
  const auto payload = BuildIngestPayload("node\"a", {{"temperature", 1.0}}, "");
  GM_CHECK(payload.find("\"node_id\":\"node\\\"a\"") != std::string::npos);
}

void AnEmptyBatchIsStillValidJson() {
  GM_CHECK(BuildIngestPayload("node-a", {}, "") == "{\"measurements\":[]}");
}

}  // namespace

void RunHttpCodecTests() {
  GM_RUN(EachValueCarriesNodeAndTypeBecauseTheServerResolvesTheSensorFromThem);
  GM_RUN(EveryValueCarriesItsOwnTimestampBecauseThatIsWhatMakesAResendHarmless);
  GM_RUN(WithoutAClockNoTimestampIsInventedForTheValues);
  GM_RUN(AnIdentifierWithAQuoteDoesNotBreakTheWholeDocument);
  GM_RUN(AnEmptyBatchIsStillValidJson);
}
