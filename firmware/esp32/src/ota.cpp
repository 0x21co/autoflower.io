#include "ota.h"

#include <HTTPClient.h>
#include <esp_task_wdt.h>
#include <Update.h>
#include <mbedtls/ecdsa.h>
#include <mbedtls/sha256.h>

#include <algorithm>
#include <cstdio>
#include <cstring>
#include <vector>

#include "core/node_config.h"

namespace motherplant::ota {

namespace {

// Wie lange der Download stehen darf, bevor er abgebrochen wird (WP-225). Grosszuegig
// gegen eine kurze Funkstoerung, kurz gegen einen Node, der fuer immer haengt.
constexpr unsigned long kOtaStallTimeoutMs = 15000UL;

// Abstand der Fortschrittsmeldungen. 256 kB ergibt bei ~1 MB vier Zeilen — genug, um
// „laeuft" von „haengt" zu unterscheiden, und keine Flut.
constexpr int kOtaProgressStepBytes = 256 * 1024;

bool HexDecode(const std::string& hex, std::uint8_t* out, std::size_t out_len) {
  if (hex.size() != out_len * 2) return false;
  for (std::size_t i = 0; i < out_len; ++i) {
    unsigned int byte = 0;
    if (std::sscanf(hex.c_str() + 2 * i, "%2x", &byte) != 1) return false;
    out[i] = static_cast<std::uint8_t>(byte);
  }
  return true;
}

// Signatur-Hex hat keine feste Länge (DER, variable r/s-Kodierung) — anders als der
// SHA-256-Digest oben, der immer genau 32 Byte sind.
bool HexDecodeVariable(const std::string& hex, std::vector<std::uint8_t>* out) {
  if (hex.size() % 2 != 0) return false;
  out->resize(hex.size() / 2);
  return HexDecode(hex, out->data(), out->size());
}

// Prüft die DER-Signatur über den Digest gegen den Signierschlüssel dieser Anlage (65 Byte,
// unkomprimierter Punkt 0x04||X||Y). Kein PEM-Parser an Bord — die 65 Byte liegen als Rohbytes
// in der Konfiguration, damit mbedtls sie ohne Umweg über einen Zertifikatsparser laden kann.
//
// **Seit WP-166a kommt der Schlüssel aus dem NVS, nicht aus einer Kopfdatei.** Er ist pro
// Anlage verschieden; ein generisch gebautes Binary kann ihn nicht mitbringen.
bool VerifySignature(const std::uint8_t digest[32], const std::vector<std::uint8_t>& signature_der,
                     const std::uint8_t public_key[kFirmwarePublicKeySize]) {
  mbedtls_ecdsa_context ctx;
  mbedtls_ecdsa_init(&ctx);

  bool ok = false;
  do {
    if (mbedtls_ecp_group_load(&ctx.grp, MBEDTLS_ECP_DP_SECP256R1) != 0) break;
    if (mbedtls_ecp_point_read_binary(&ctx.grp, &ctx.Q, public_key, kFirmwarePublicKeySize) !=
        0) {
      break;
    }
    ok = mbedtls_ecdsa_read_signature(&ctx, digest, 32, signature_der.data(),
                                       signature_der.size()) == 0;
  } while (false);

  mbedtls_ecdsa_free(&ctx);
  return ok;
}

}  // namespace

void Apply(const motherplant::OtaCommand& command, WiFiClient& wifi_client,
           const motherplant::NodeConfig& config) {
  // **Ohne Schlüssel wird gar nichts geladen.** Ein Node ohne den Signierschlüssel dieser
  // Anlage darf kein Update annehmen — und er sagt es, statt es kommentarlos zu verwerfen:
  // sonst sieht ein Rollout aus, der einen Node überspringt, nach einem Netzproblem aus.
  if (!config.firmware_public_key_set) {
    Serial.println(
        "OTA: kein Signierschluessel im NVS — Update abgelehnt.\n"
        "     Setzen mit: SET ota.public_key <public_key_hex> und SAVE\n"
        "     (GET /api/v1/firmware/signing-key beim Hub).");
    return;
  }
  std::uint8_t declared_digest[32];
  if (!HexDecode(command.sha256_hex, declared_digest, sizeof(declared_digest))) {
    Serial.println("OTA: sha256 nicht dekodierbar, abgebrochen.");
    return;
  }
  std::vector<std::uint8_t> signature_der;
  if (!HexDecodeVariable(command.signature_hex, &signature_der)) {
    Serial.println("OTA: Signatur nicht dekodierbar, abgebrochen.");
    return;
  }

  // Erst die Signatur über den behaupteten Digest prüfen — **bevor** auch nur ein Byte der
  // eigentlichen Datei angefragt wird. Ein Angreifer, der die URL kontrolliert, kontrolliert
  // damit noch keinen gültigen Digest.
  if (!VerifySignature(declared_digest, signature_der, config.firmware_public_key)) {
    Serial.println("OTA: Signatur ungueltig, abgebrochen.");
    return;
  }

  HTTPClient http;
  if (!http.begin(wifi_client, command.url.c_str())) {
    Serial.println("OTA: Verbindung zur Bezugsadresse fehlgeschlagen.");
    return;
  }
  const int status_code = http.GET();
  if (status_code != HTTP_CODE_OK) {
    Serial.printf("OTA: Download-Status %d, abgebrochen.\n", status_code);
    http.end();
    return;
  }
  const int content_length = http.getSize();
  if (content_length <= 0) {
    Serial.println("OTA: unbekannte Groesse, abgebrochen.");
    http.end();
    return;
  }

  if (!Update.begin(static_cast<size_t>(content_length))) {
    Serial.println("OTA: nicht genug Platz fuer das Update, abgebrochen.");
    http.end();
    return;
  }

  // Streaming-SHA256: die Datei läuft direkt in Update.write, nicht erst komplett ins RAM —
  // ein ESP32-Image ist klein, aber ein zweiter voller Kopiepuffer ist unnötiger Druck auf den
  // ohnehin knappen Heap.
  mbedtls_sha256_context sha_ctx;
  mbedtls_sha256_init(&sha_ctx);
  mbedtls_sha256_starts(&sha_ctx, /*is224=*/0);

  WiFiClient* stream = http.getStreamPtr();
  int remaining = content_length;
  std::uint8_t buffer[512];
  bool write_failed = false;
  // **Der Grund, warum das Update nie durchkam** (WP-225, am 2026-09-07 an echter Hardware
  // gemessen): dieser Block laeuft in `loop()`, und `loop()` haengt am Hardware-Watchdog
  // mit **10 s und `panic_on_timeout=true`** (`main.cpp`, `esp_task_wdt_add(nullptr)`).
  // Ein Anwendungs-Image sind gut 1 MB, und ueber TLS auf einem ESP32 dauert das ein
  // Mehrfaches davon. Der Node lud die Datei also brav — und wurde mitten im Schreiben
  // zurueckgesetzt.
  //
  // **Von aussen sah das aus wie ein Update, das nichts tut:** Download-Status 200 im Log
  // der Anlage, danach ein Node, der sich nach Minuten wieder meldet und **dieselbe
  // Version** nennt wie vorher. Keine Fehlermeldung, nirgends — die Zeile „OTA: Update
  // erfolgreich" wurde nie erreicht, und keine der Abbruchmeldungen davor.
  //
  // Dieselbe Zeile steht schon in `ReadLoadCellMedian` (`main.cpp`), aus demselben Grund.
  unsigned long letzte_daten_ms = millis();
  while (remaining > 0) {
    esp_task_wdt_reset();
    const size_t available = stream->available();
    if (available == 0) {
      // **Und eine Frist statt einer Endlosschleife.** Bleibt der Strom stehen — ein
      // Fremdsystem, das mitten in der Antwort aufhoert —, drehte diese Schleife bis zum
      // Watchdog. Mit ihm ergibt das einen Neustart ohne Begruendung; ohne ihn (jetzt, da
      // er zurueckgesetzt wird) einen Node, der fuer immer haengt. Beides ist schlechter
      // als ein Abbruch mit einem Satz.
      if (millis() - letzte_daten_ms > kOtaStallTimeoutMs) {
        Serial.printf("OTA: der Download steht seit %lu s — abgebrochen, %d Byte fehlten.\n",
                      kOtaStallTimeoutMs / 1000UL, remaining);
        break;
      }
      delay(10);
      continue;
    }
    const size_t chunk = std::min({available, sizeof(buffer), static_cast<size_t>(remaining)});
    const int read = stream->readBytes(reinterpret_cast<char*>(buffer), chunk);
    if (read <= 0) break;
    letzte_daten_ms = millis();
    mbedtls_sha256_update(&sha_ctx, buffer, static_cast<size_t>(read));
    if (Update.write(buffer, static_cast<size_t>(read)) != static_cast<size_t>(read)) {
      write_failed = true;
      break;
    }
    remaining -= read;
    // **Ein Lebenszeichen, damit ein Update von aussen sichtbar ist.** Ein Vorgang, der
    // eine Minute dauert und dabei schweigt, ist von einem haengenden nicht zu
    // unterscheiden — und genau diese Frage stand am 2026-09-07 im Raum.
    const int geladen = content_length - remaining;
    if (geladen / kOtaProgressStepBytes != (geladen - read) / kOtaProgressStepBytes) {
      Serial.printf("OTA: %d von %d Byte geladen.\n", geladen, content_length);
    }
  }
  http.end();

  std::uint8_t actual_digest[32];
  mbedtls_sha256_finish(&sha_ctx, actual_digest);
  mbedtls_sha256_free(&sha_ctx);

  if (write_failed || remaining > 0) {
    Serial.println("OTA: Download unvollstaendig, abgebrochen.");
    Update.abort();
    return;
  }
  if (std::memcmp(actual_digest, declared_digest, sizeof(actual_digest)) != 0) {
    // Kommt nur vor, wenn die Übertragung selbst verfälscht wurde — die Signatur bezeugte
    // bereits, dass `declared_digest` vom Backend stammt. Trotzdem geprüft: die Signatur
    // schützt die Herkunft, nicht die Übertragung.
    Serial.println("OTA: Pruefsumme stimmt nicht, abgebrochen.");
    Update.abort();
    return;
  }

  // Erst hier macht Update.end() die neue Partition bootfähig — jeder Abbruch vorher
  // (return-Pfade oben) liess die aktuell laufende Firmware unangetastet.
  if (!Update.end(/*evenIfRemaining=*/true) || !Update.isFinished()) {
    Serial.println("OTA: Abschluss fehlgeschlagen, abgebrochen.");
    Update.abort();
    return;
  }

  Serial.println("OTA: Update erfolgreich, Neustart.");
  ESP.restart();
}

}  // namespace motherplant::ota
