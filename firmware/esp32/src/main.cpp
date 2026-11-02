// Grow Node — Sensor-Publish, Aktor-Ansteuerung, MQTT-TLS, Fail-Safe (WP-027b, Spec §6, §36,
// §45). Verdrahtet die nativ getestete Kernlogik aus core/ (ADR-0014) mit echter Hardware.
// Dieser Anteil ist nur kompilierbar geprüft, nicht nativ getestet — ein Mock-WiFi wäre eine
// Behauptung über reales Verhalten, die niemand nachmisst.
//
// **Seit WP-166a ist nichts davon mehr einkompiliert.** Kennungen, Netz, Broker, Sensoren und
// Aktoren stehen zur Laufzeit in `g_config` und kommen aus dem NVS (src/config_store.h); die
// Kopfdateien liefern nur noch eine Vorbelegung für den Entwicklerweg. Damit passt ein Binary
// auf jeden Node — die Voraussetzung dafür, dass der Hub generisch flashen kann (ADR-0024).
#include <Arduino.h>
#include <DHT.h>
#include <PubSubClient.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <Wire.h>
#include <esp_task_wdt.h>
#include <time.h>

#include <string>
#include <utility>
#include <vector>

#include "config_defaults.h"
#include "trust_roots.h"
#include "config_store.h"
#include "core/config_protocol.h"
#include "core/failsafe.h"
#include "core/load_cell.h"
#include "core/light_timer.h"
#include "core/http_codec.h"
#include "core/json.h"
#include "core/mqtt_codec.h"
#include "core/node_config.h"
#include "core/mlx90614.h"
#include "core/sht3x.h"
#include "core/soil_moisture.h"
#include "core/version.h"
#include "hal_actuator.h"
#include "hal_hx711.h"
#include "hal_thermal.h"
#include "ota.h"

using motherplant::ActuatorChannelConfig;
using motherplant::ConfigEffect;
using motherplant::FailSafeController;
using motherplant::LocalLightTimer;
using motherplant::NodeConfig;
using motherplant::NodeMode;

namespace {

// Was dieser Node ist. **Eine Kopie im RAM, keine Wahrheit im NVS:** gespeichert wird erst
// auf `SAVE`, damit ein halb eingegebener Zustand keinen Neustart überlebt.
NodeConfig g_config;

// Beide Clients liegen bereit; welcher benutzt wird, entscheidet die Konfiguration beim
// Start. Vorher war das ein `#if` — TLS umzustellen hiess neu bauen, und damit war es für
// einen Node, der nie an einem Entwicklerrechner hängt, unerreichbar.
WiFiClient plain_client;
WiFiClientSecure tls_client;
WiFiClient* active_client = &plain_client;
PubSubClient mqtt_client;

// Hardware-Watchdog: schützt gegen einen hängenden Task auf echtem Silizium — ein anderer
// Mechanismus als der Heartbeat-Timeout aus core/failsafe.h, der den Verlust der
// Hub-Verbindung erkennt (ADR-0014).
//
// **War 10 s, bis zum WP-248-Livetest 2026-09-09.** Der allererste Thermal-Upload loeste
// `task_wdt: Aborting` aus — ein TLS-Handschlag plus ~8-KB-Nutzlast ueber echtes WLAN kann
// laenger dauern, als „grosszügig über der längsten erwarteten Blockierung" damals
// angenommen hat (die bisherigen Cloud-Aufrufe hatten alle Nutzlasten im
// Zweistelligen-Byte-Bereich). `esp_task_wdt_reset()` direkt vor dem TLS-Aufbau
// (`PostJsonToApi()`) dazugekommen, plus dieser Puffer — beide zusammen, nicht als
// Ersatz freinander: der Reset gibt dem Aufruf ein frisches Zeitfenster, der groessere
// Wert deckt einen einzelnen langsamen Handschlag innerhalb dieses Fensters ab.
constexpr std::uint32_t kHardwareWatchdogTimeoutS = 20;

// Wie lange ein einzelner WLAN-Versuch laeuft, bevor der Node ohne Netz weitermacht.
constexpr unsigned long kWifiConnectTimeoutMs = 20000UL;

// Abstand zwischen zwei Wiederverbindungsversuchen. **Nicht in jedem Schleifendurchlauf**:
// ein fehlgeschlagener MQTT-Verbindungsversuch kostet Zeit, und im Sekundentakt zu klopfen
// wuerde die Messung ausbremsen, die gerade das Einzige ist, was noch funktioniert.
constexpr unsigned long kReconnectIntervalMs = 15000UL;

// **Kurz, weil die Schleife daran haengt.** Ein Fremdsystem, das nicht antwortet, blockiert
// sonst den Durchlauf — und in dieser Zeit liest der Node die serielle Leitung nicht
// (WP-194). Fuenf Sekunden reichen fuer eine Antwort ueber eine gewoehnliche Leitung.
constexpr int kApiTimeoutS = 5;

// Siehe `ConnectMqtt()`: dieselbe Ueberlegung, anderes Fremdsystem.
constexpr uint16_t kMqttSocketTimeoutS = 4;

// Damit der erste gelungene Versand genau einmal gemeldet wird.
bool erster_erfolg_gemeldet = false;
unsigned long last_reconnect_ms = 0;

// Ein laufender WLAN-Versuch. **Der Node wartet nicht darauf** — er fragt in jedem
// Schleifendurchlauf nach, ob er inzwischen steht (WP-176).
bool wifi_versuch_laeuft = false;
unsigned long wifi_versuch_begonnen_ms = 0;

// NTP laeuft nach dem Verbinden nebenher weiter. Bis es antwortet, bleibt `time_synced`
// falsch, und der Fallback-Lichtplan sagt ehrlich "Tageszeit unbekannt".
bool ntp_laeuft = false;
unsigned long ntp_begonnen_ms = 0;
constexpr unsigned long kNtpTimeoutMs = 30000UL;

// **Der Empfangspuffer der seriellen Leitung.** Die Vorgabe von Arduino-ESP32 ist klein,
// und `kMaxCommandLineLength` unten ist es nicht: die Root-CA kommt als *eine* Zeile
// herein. Am 2026-09-05 hat genau das zugeschlagen — eine 149 Zeichen lange Zeile
// (`SET ota.public_key <130 Hex>`) zerfiel unterwegs in Bruchstuecke, die der Parser als
// unbekannte Befehle ablehnte. Der Signierschluessel landete nie auf dem Node.
constexpr int kSerialRxBufferSize = 4096;

// Die längste Zeile, die das Einrichtungsprotokoll annimmt. Grosszügig, weil die Root-CA als
// eine Zeile hereinkommt (`\n` als Ersatzschreibweise, core/node_config.cpp).
constexpr std::size_t kMaxCommandLineLength = 3072;
std::string command_line;

DHT* dht = nullptr;

FailSafeController failsafe;
LocalLightTimer fallback_light_timer(6UL * 3600UL, 22UL * 3600UL);

// Der zuletzt vom Hub empfangene Wunsch je Kanal — das ist der Ausgang im Normalbetrieb.
// Ausserhalb des Fallbacks tut der Node nichts von sich aus (Spec §9: Geräte werden nicht in
// der Automationslogik programmiert — die Logik lebt im Hub, der Node ist Aktor plus
// Fail-Safe-Rückfallebene, kein zweiter Entscheider).
//
// **Die Grösse ist eine Obergrenze, kein Bestand** (WP-166a.5): wie viele Kanäle es
// tatsächlich gibt, sagt `g_config.actuator_count`, und null davon ist gültig.
struct CommandedState {
  bool power = false;
  double percent = 0.0;
};
CommandedState commanded[motherplant::kMaxActuatorChannels];

unsigned long last_measurement_ms = 0;
unsigned long last_status_ms = 0;
unsigned long last_thermal_ms = 0;
bool time_synced = false;

std::string Topic(const std::string& suffix) { return "grow/" + g_config.grow_id + suffix; }

std::string NodeTopic(const std::string& suffix) {
  return Topic("/node/" + g_config.node_id + suffix);
}

std::string DeviceTopic(const std::string& device_id, const std::string& suffix) {
  return Topic("/device/" + device_id + suffix);
}

// Ob der Node überhaupt versuchen soll, sich zu melden. Ohne Kennung oder Grow-Nummer wären
// die Topics `grow//node/` — syntaktisch gültig und inhaltlich unsinnig; der Node würde sich
// unter einer Adresse anmelden, die niemand abonniert, und das sähe von aussen nach einem
// funktionierenden Node aus.
bool CanTalkToHub() {
  return !g_config.node_id.empty() && !g_config.grow_id.empty() && !g_config.mqtt_host.empty();
}

// **Der Schalter zwischen den beiden Formen** (ADR-0026). Ist `api.host` gesetzt, laeuft
// Form B: die Werte gehen ueber HTTPS an die eigene Instanz, und der Broker kommt nicht vor.
// Sonst bleibt es bei Form A ueber MQTT.
//
// **Nie beide.** Ein Node, der doppelt liefert, ist schlimmer als einer, der schweigt: die
// Werte kaemen zweimal an, mit unterschiedlichen Zeitstempeln, und niemand saehe daran, dass
// es dieselbe Messung war.
bool UsesCloudIngest() { return !g_config.api_host.empty(); }

// Der eigene Zeitstempel in UTC, oder leer, solange die Uhr nicht steht.
//
// **Er ist der Grund, warum ein wiederholter Stapel harmlos ist.** Der Server schreibt mit
// `ON CONFLICT DO UPDATE` auf `(time, sensor_id)`; ohne eigene Zeit setzt er die
// Empfangszeit ein, und dieselbe Messung bekaeme bei jeder Wiederholung eine neue Zeit
// (ADR-0026, Korrektur vom 2026-09-06).
std::string UtcIso8601Now() {
  if (!time_synced) return std::string();
  const time_t jetzt = time(nullptr);
  struct tm utc {};
  gmtime_r(&jetzt, &utc);
  char puffer[32];
  if (strftime(puffer, sizeof(puffer), "%Y-%m-%dT%H:%M:%SZ", &utc) == 0) return std::string();
  return std::string(puffer);
}

// Eine Einzelmessung des SHT3x (WP-220).
//
// **Die Busanbindung steht hier, die Umrechnung in core/sht3x.cpp** (ADR-0014): was falsch
// sein kann — Pruefsumme und Formel — ist nativ geprueft, `Wire` ist Hardware.
//
// `false` mit gefuelltem `grund`, wenn nichts Brauchbares kam. **Drei Ursachen, drei
// Meldungen:** kein Sensor am Bus (NACK oder zu wenige Bytes), gestoerte Leitung (CRC),
// defektes Bauteil (Wert ausserhalb des Messbereichs). Eine Sammelmeldung „Lesefehler"
// haette denselben Wert wie Schweigen.
bool ReadSht3x(motherplant::Sht3xReading* messung, const char** grund) {
  Wire.beginTransmission(motherplant::kSht3xAddress);
  Wire.write(static_cast<std::uint8_t>(motherplant::kSht3xMeasureHighRepeatability >> 8));
  Wire.write(static_cast<std::uint8_t>(motherplant::kSht3xMeasureHighRepeatability & 0xFF));
  if (Wire.endTransmission() != 0) {
    *grund =
        "kein SHT3x an Adresse 0x44 — Verdrahtung pruefen (SDA, SCL, 3V3, GND am Grove-Stecker)";
    return false;
  }
  // **Warten statt Clock Stretching** (core/sht3x.h): der Sensor haelt die Leitung nicht
  // fest, er antwortet erst, wenn er fertig ist.
  delay(motherplant::kSht3xMeasureDelayMs);

  std::uint8_t rahmen[motherplant::kSht3xFrameSize] = {};
  const std::size_t gelesen = Wire.requestFrom(
      static_cast<int>(motherplant::kSht3xAddress), static_cast<int>(motherplant::kSht3xFrameSize));
  if (gelesen != motherplant::kSht3xFrameSize) {
    *grund = "SHT3x antwortet nicht vollstaendig — Leitung zu lang oder Stecker locker?";
    return false;
  }
  for (std::size_t i = 0; i < motherplant::kSht3xFrameSize; ++i) {
    rahmen[i] = static_cast<std::uint8_t>(Wire.read());
  }

  motherplant::Sht3xError fehler = motherplant::Sht3xError::kNone;
  if (!motherplant::DecodeSht3xMeasurement(rahmen, motherplant::kSht3xFrameSize, messung, &fehler)) {
    *grund = fehler == motherplant::Sht3xError::kOutOfRange
                 ? "SHT3x meldet einen Wert ausserhalb seines Messbereichs — Bauteil defekt"
                 : "SHT3x: Pruefsumme falsch — gestoerte Leitung, nichts veroeffentlicht";
    return false;
  }
  return true;
}

// Eine Einzelmessung des MLX90614 hinter dem M5Stack-NCIR-Sensor (WP-240c).
//
// **SMBus-Read-Word, Register 0x07** (TOBJ1, Objekttemperatur — core/mlx90614.h): ein
// Kommandobyte, dann zwei Datenbytes zurueck. **Ohne PEC-Byte**, siehe die Begruendung in
// core/mlx90614.h — `Wire.requestFrom` fragt darum bewusst nur zwei Bytes an, nicht drei.
//
// `false` mit gefuelltem `grund`, wenn nichts Brauchbares kam — dieselbe Aufteilung wie
// bei `ReadSht3x`: kein Sensor am Bus (NACK oder zu wenige Bytes) gegenueber einem Wert
// ausserhalb des Plausibilitaetsbereichs (Bauteil oder Leitung gestoert).
bool ReadMlx90614(motherplant::Mlx90614Reading* messung, const char** grund) {
  Wire.beginTransmission(motherplant::kMlx90614Address);
  Wire.write(motherplant::kMlx90614RegisterObjectTemperature);
  if (Wire.endTransmission(/*sendStop=*/false) != 0) {
    *grund = "kein NCIR/MLX90614 an Adresse 0x5A — Verdrahtung pruefen (SDA, SCL, 3V3, GND "
             "am Grove-Stecker)";
    return false;
  }

  std::uint8_t rahmen[motherplant::kMlx90614FrameSize] = {};
  const std::size_t gelesen = Wire.requestFrom(
      static_cast<int>(motherplant::kMlx90614Address),
      static_cast<int>(motherplant::kMlx90614FrameSize));
  if (gelesen != motherplant::kMlx90614FrameSize) {
    *grund = "NCIR antwortet nicht vollstaendig — Leitung zu lang oder Stecker locker?";
    return false;
  }
  for (std::size_t i = 0; i < motherplant::kMlx90614FrameSize; ++i) {
    rahmen[i] = static_cast<std::uint8_t>(Wire.read());
  }

  motherplant::Mlx90614Error fehler = motherplant::Mlx90614Error::kNone;
  if (!motherplant::DecodeMlx90614Measurement(rahmen, motherplant::kMlx90614FrameSize, messung,
                                               &fehler)) {
    *grund = "NCIR meldet einen Wert ausserhalb des Plausibilitaetsbereichs fuer eine "
             "Blatttemperatur — Bauteil oder Leitung pruefen, nichts veroeffentlicht";
    return false;
  }
  return true;
}

int ReadSoilRaw() {
  long summe = 0;
  for (int i = 0; i < g_config.soil_samples; ++i) {
    summe += analogRead(g_config.soil_pin);
    delay(2);
  }
  return static_cast<int>(summe / g_config.soil_samples);
}

// **Der Median mehrerer Messungen, nicht der Mittelwert** (WP-175). Haelt SCK laenger als
// 60 µs high, setzt sich der HX711 zurueck und liefert Unsinn; auf einem ESP32 mit
// laufendem WLAN passiert das gelegentlich. Ein einzelner Ausreisser zieht einen
// Mittelwert mit, einen Median nicht.
//
// `false`, wenn der HX711 nicht antwortet — dann ist keiner angeschlossen, und das ist
// etwas anderes als „die Waage ist leer".
bool ReadLoadCellMedian(long* raw) {
  long werte[motherplant::kMaxLoadCellSamples];
  std::size_t gelesen = 0;
  const int gewuenscht = g_config.weight_samples;
  for (int i = 0; i < gewuenscht && gelesen < motherplant::kMaxLoadCellSamples; ++i) {
    long einzeln = 0;
    if (motherplant::hal::ReadLoadCellRaw(g_config, &einzeln)) {
      werte[gelesen++] = einzeln;
    }
    esp_task_wdt_reset();
  }
  if (gelesen == 0) return false;
  *raw = motherplant::MedianRawReading(werte, gelesen);
  return true;
}

// Sekunden seit Mitternacht Ortszeit — nur gültig, wenn NTP schon synchronisiert hat. Ohne
// verlässliche Zeit lieber "kein Licht" behaupten als eine geratene Tageszeit: ein Node ohne
// RTC und ohne NTP-Verbindung weiss es schlicht nicht.
bool LocalSecondsOfDay(std::uint32_t* out_seconds) {
  if (!time_synced) return false;
  const time_t now = time(nullptr);
  const std::uint32_t local = static_cast<std::uint32_t>(now) + g_config.local_utc_offset_s;
  *out_seconds = local % 86400UL;
  return true;
}

void ApplyFallbackToAllChannels() {
  std::uint32_t seconds_of_day = 0;
  const bool light_on =
      LocalSecondsOfDay(&seconds_of_day) && fallback_light_timer.ShouldBeOn(seconds_of_day);
  const auto outputs = FailSafeController::ComputeFallbackOutputs(light_on);

  for (std::size_t i = 0; i < g_config.actuator_count; ++i) {
    const ActuatorChannelConfig& channel = g_config.actuators[i];
    bool power = false;
    double percent = 0.0;
    if (channel.is_exhaust_role) {
      power = outputs.exhaust_active;
      percent = outputs.exhaust_percent;
    } else if (channel.is_circulation_role) {
      power = outputs.circulation_active;
      percent = outputs.circulation_percent;
    } else if (channel.is_light_role) {
      power = outputs.light_on;
      percent = outputs.light_on ? 100.0 : 0.0;
    } else if (channel.is_irrigation_role) {
      power = outputs.irrigation_enabled;  // immer false — siehe Spec §36
      percent = 0.0;
    } else {
      // Kanal ohne Fail-Safe-Rolle: unangetastet lassen statt einen Wert zu erfinden.
      continue;
    }
    motherplant::hal::ApplyChannel(channel, power, percent);
  }
}

void ApplyCommandedToAllChannels() {
  for (std::size_t i = 0; i < g_config.actuator_count; ++i) {
    motherplant::hal::ApplyChannel(g_config.actuators[i], commanded[i].power, commanded[i].percent);
  }
}

void PublishDeviceState(std::size_t channel_index) {
  const ActuatorChannelConfig& channel = g_config.actuators[channel_index];
  const std::string payload = motherplant::BuildDeviceStatePayload(
      commanded[channel_index].power, commanded[channel_index].percent);
  mqtt_client.publish(DeviceTopic(channel.device_id, "/state").c_str(), payload.c_str(),
                       /*retained=*/true);
}

void HandleMessage(char* topic, byte* payload, unsigned int length) {
  const std::string topic_str(topic);
  const std::string payload_str(reinterpret_cast<char*>(payload), length);

  if (topic_str == Topic("/hub/status")) {
    failsafe.OnHubHeartbeat(static_cast<std::uint32_t>(millis() / 1000));
    return;
  }

  if (topic_str == NodeTopic("/ota")) {
    const auto command = motherplant::ParseOtaCommand(payload_str);
    if (!command.valid) {
      // Wie bei ParseSetCommand: eine unverständliche Nutzlast bleibt ohne Wirkung, statt
      // geraten zu werden — hier mit höherem Einsatz als bei einem Schaltbefehl.
      return;
    }
    // **Sauber trennen, bevor der Download denselben Client übernimmt** (WP-226). Ohne
    // diese Zeile reisst der Download-`GET` die laufende MQTT-Verbindung auf demselben
    // Socket ab, ohne dass PubSubClient ein DISCONNECT-Paket schickt — der Broker wertet
    // das als ungeplanten Abbruch und feuert das Last Will (`.../available` → "offline",
    // docs/MQTT.md). Das Update selbst kam trotzdem vollständig an; nur die Anzeige log
    // den Node für die Dauer des Downloads fälschlich als abgestürzt.
    //
    // `disconnect()` sendet das DISCONNECT-Paket und schliesst den Socket sauber — kein
    // Last Will, `*active_client` ist danach frei für `ota::Apply()`. Ein zweiter,
    // gleichzeitig offener `WiFiClientSecure` (parallel zu MQTT) wäre eine Heap-Frage, die
    // sich nur am echten Board messen liesse (WP-226-Notiz); dieser Weg braucht keinen
    // zusätzlichen TLS-Client und damit auch keine Messung. Erreichbarkeit über MQTT bleibt
    // während des Downloads weiterhin aus — das war auch vorher schon so, `loop()` kehrt
    // erst nach `Apply()` zurück.
    if (mqtt_client.connected()) {
      mqtt_client.disconnect();
    }
    motherplant::ota::Apply(command, *active_client, g_config);
    // Bei Erfolg kehrt Apply() nie zurück (ESP.restart()). Kommt der Aufruf hier an, ist ein
    // Fehlerpfad gegriffen: die aktuell laufende Firmware läuft unverändert weiter, und die
    // Wiederverbindung übernimmt der bestehende Reconnect-Weg in `loop()` (`ConnectMqtt()`,
    // ausgelöst sobald `!mqtt_client.connected()`) — kein zusätzlicher Aufruf hier nötig.
    return;
  }

  for (std::size_t i = 0; i < g_config.actuator_count; ++i) {
    const ActuatorChannelConfig& channel = g_config.actuators[i];
    if (topic_str != DeviceTopic(channel.device_id, "/set")) continue;

    const auto command = motherplant::ParseSetCommand(payload_str);
    if (!command.valid) {
      // Bewusst nicht raten: eine unbekannte Nutzlast bleibt ohne Wirkung, statt einen
      // Zustand zu erfinden. Der Hub sieht am Ausbleiben der .../state-Bestätigung, dass
      // nichts passiert ist (docs/MQTT.md: DeviceUnavailableError bei Timeout).
      return;
    }
    if (command.has_power) commanded[i].power = command.power;
    if (command.has_output) commanded[i].percent = command.output;

    // Nur ausserhalb des Fallbacks sofort anwenden — im Fallback hat die lokale
    // Sicherheitslogik Vorrang vor einem Befehl, der wegen desselben Ausfalls, der den
    // Fallback ausgelöst hat, ohnehin nicht mehr vom Hub geprüft wurde.
    if (!failsafe.IsFallbackActive()) {
      motherplant::hal::ApplyChannel(channel, commanded[i].power, commanded[i].percent);
      PublishDeviceState(i);
    }
    return;
  }
}

// **Ein Verbindungsversuch, kein Warten bis in alle Ewigkeit** (WP-160a).
//
// Vorher lief hier eine Endlosschleife, die den Watchdog von innen zuruecksetzte. Ein Node
// mit falschem WLAN-Passwort — oder einer, der neben einem 5-GHz-Netz steht, das der ESP32
// nicht sieht — blieb damit in `setup()` stehen: kein Neustart, keine Meldung, keine
// Messung. Auf der seriellen Konsole erschien **gar nichts**, und das ist von einem toten
// Board nicht zu unterscheiden.
//
// Schlimmer noch: der Node erreichte damit nie seine eigene Fail-Safe-Logik (Spec §36),
// die genau fuer den Fall „kein Hub" gebaut ist. Ein Ausfall der Verbindung darf einen
// Node nicht anhalten, sondern muss ihn in den lokalen Rueckfall bringen.
void StartWiFiVersuch() {
  if (g_config.wifi_ssid.empty()) return;
  Serial.printf("WLAN: verbinde mit '%s' …\n", g_config.wifi_ssid.c_str());
  WiFi.mode(WIFI_STA);
  WiFi.begin(g_config.wifi_ssid.c_str(), g_config.wifi_password.c_str());
  wifi_versuch_laeuft = true;
  wifi_versuch_begonnen_ms = millis();
}

// **Nachsehen, nicht warten.** Gibt `true` zurueck, wenn die Verbindung in diesem Durchlauf
// zustande gekommen ist — nur dann lohnt ein MQTT-Versuch.
bool PollWiFi() {
  if (!wifi_versuch_laeuft) return false;
  if (WiFi.status() == WL_CONNECTED) {
    wifi_versuch_laeuft = false;
    Serial.print("WLAN: verbunden, IP ");
    Serial.println(WiFi.localIP());
    // Best-effort NTP, und ab jetzt ebenfalls nebenher: `getLocalTime` mit Wartezeit haette
    // den Node fuer weitere Sekunden taub gemacht.
    configTime(0, 0, "pool.ntp.org", "time.nist.gov");
    ntp_laeuft = true;
    ntp_begonnen_ms = millis();
    return true;
  }
  if (millis() - wifi_versuch_begonnen_ms >= kWifiConnectTimeoutMs) {
    wifi_versuch_laeuft = false;
    last_reconnect_ms = millis();
    Serial.println(
        "WLAN: keine Verbindung. Der Node misst weiter und versucht es erneut.\n"
        "      Pruefen: SET wifi.ssid / SET wifi.password — und dass es ein 2,4-GHz-Netz\n"
        "      ist, ein reines 5-GHz-Netz sieht der ESP32 nicht.");
  }
  return false;
}

// NTP fragt nicht zurueck; hier wird nur nachgesehen, ob die Zeit inzwischen steht. Die
// Wartezeit ist 0 — ein Aufruf kostet damit nichts und blockiert nichts.
void PollNtp() {
  if (!ntp_laeuft) return;
  struct tm timeinfo;
  if (getLocalTime(&timeinfo, /*timeout_ms=*/0)) {
    time_synced = true;
    ntp_laeuft = false;
    return;
  }
  if (millis() - ntp_begonnen_ms >= kNtpTimeoutMs) {
    ntp_laeuft = false;
    Serial.println("NTP: keine Antwort — der Fallback-Lichtplan bleibt ohne Tageszeit.");
  }
}

// **Ein Verbindungsversuch je Aufruf** — aus demselben Grund wie beim WLAN
// (WP-160a). Vorher wartete auch diese Schleife endlos; ein nicht erreichbarer Broker hielt
// den Node in `setup()` fest, statt ihn in den Fail-Safe zu bringen.
bool ConnectMqtt() {
  if (!CanTalkToHub()) return false;
  mqtt_client.setServer(g_config.mqtt_host.c_str(), g_config.mqtt_port);
  mqtt_client.setCallback(HandleMessage);
  // **Der Verbindungsversuch blockiert `loop()`, und `loop()` liest die serielle Leitung**
  // (WP-194). PubSubClient wartet ohne diese Zeile mit dem Standard von 15 s — und der
  // Versuch wiederholt sich alle `kReconnectIntervalMs`, also ebenfalls 15 s. Ein Node,
  // dessen Broker nicht erreichbar ist, war damit **die halbe Zeit taub**: am 2026-09-06
  // beim Einrichten im Browser lief genau darin das erste `SET` in seine Frist.
  //
  // Das ist die billige Haelfte der Behebung. Die eigentliche waere ein nicht-blockierender
  // Verbindungsaufbau, wie ihn der WLAN-Teil in WP-176 bekommen hat.
  mqtt_client.setSocketTimeout(kMqttSocketTimeoutS);

  const std::string available_topic = NodeTopic("/available");
  {
    esp_task_wdt_reset();
    // Last Will: bricht die Verbindung ungeplant ab, setzt der Broker selbst "offline"
    // (docs/MQTT.md). Es gibt nur ein Last Will pro Client — die Geräte-Verfügbarkeit unten
    // wird darum nur beim Verbinden aktiv als "online" gemeldet, nicht per LWT abgesichert;
    // das ist eine bewusste Einschränkung, siehe ADR-0014.
    const bool connected = mqtt_client.connect(
        g_config.node_id.c_str(), g_config.mqtt_username.c_str(), g_config.mqtt_password.c_str(),
        available_topic.c_str(), /*willQos=*/1, /*willRetain=*/true, "offline");
    if (connected) {
      mqtt_client.publish(available_topic.c_str(), "online", /*retained=*/true);
      mqtt_client.subscribe(Topic("/hub/status").c_str());
      mqtt_client.subscribe(NodeTopic("/ota").c_str());
      for (std::size_t i = 0; i < g_config.actuator_count; ++i) {
        const ActuatorChannelConfig& channel = g_config.actuators[i];
        mqtt_client.subscribe(DeviceTopic(channel.device_id, "/set").c_str());
        mqtt_client.publish(DeviceTopic(channel.device_id, "/available").c_str(), "online",
                             /*retained=*/true);
      }
      Serial.println("MQTT: verbunden");
      return true;
    }
    Serial.printf("MQTT: Broker %s nicht erreichbar (Fehler %d) — weiter ohne Hub\n",
                  g_config.mqtt_host.c_str(), mqtt_client.state());
  }
  return false;
}

// Ein JSON-POST an die eigene Instanz — die gemeinsame Haelfte beider HTTPS-Wege
// (WP-186a fuer die Messwerte, WP-210 fuer den Status).
//
// **Warum das ausgeklammert ist, obwohl es nur zwei Aufrufer gibt.** Nicht die Zeilenzahl
// ist der Punkt, sondern **wovon sie handelt**: Vertrauensanker, Fristen und die beiden
// Koepfe sind Eigenschaften der Verbindung zu dieser Anlage und nicht der jeweiligen
// Meldung. Zweimal dieselben vierzig Zeilen hiessen, dass eine geaenderte CA oder ein
// geaendertes Timeout an einer von zwei Stellen haengen bleibt — und der Statusweg ist
// der, in den seltener jemand hineinsieht.
//
// Rueckgabewert: der HTTP-Code, oder ein negativer Wert von `HTTPClient` (dann steht in
// `fehlertext` die Begruendung). Die **Auswertung** bleibt beim Aufrufer: 202 heisst fuer
// einen Messwertstapel etwas anderes als fuer einen Status.
int PostJsonToApi(const std::string& pfad, const std::string& payload, std::string* fehlertext) {
  // **Vor dem TLS-Handschlag, nicht danach.** `client.setTimeout()` deckt nur
  // Socket-Lese-/Schreibvorgaenge ab, nicht den Handschlag selbst — der kann laenger
  // dauern als `kHardwareWatchdogTimeoutS`, ohne dass irgendetwas haengt (WP-248-Livetest,
  // 2026-09-09: `task_wdt: Aborting` beim allerersten Thermal-Upload, derselbe Fehlerpfad
  // wie WP-225 bei der OTA-Downloadschleife — ein einzelner blockierender Aufruf, der laenger
  // braucht als die Zeit seit dem letzten Reset).
  esp_task_wdt_reset();
  WiFiClientSecure client;
  // **Die Wurzeln, nicht das Zertifikat der Instanz** (src/trust_roots.h). Ein gepinntes
  // Blatt waere alle 90 Tage abgelaufen.
  client.setCACert(motherplant::kTrustRootsPem);
  // Ein Fremdsystem, das troedelt, darf diesen Node nicht mitnehmen: die Messung ist in
  // dieser Lage das Einzige, was noch laeuft.
  client.setTimeout(kApiTimeoutS);

  const std::string url = "https://" + g_config.api_host + pfad;
  HTTPClient http;
  if (!http.begin(client, url.c_str())) {
    if (fehlertext != nullptr) {
      *fehlertext = "Adresse unbrauchbar — api.host pruefen (nur der Hostname).";
    }
    return 0;
  }
  http.setTimeout(kApiTimeoutS * 1000);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Node-Token", g_config.node_token.c_str());
  // **Keine Berechtigung, nur eine Abkuerzung.** Ohne diesen Kopf probiert der Server alle
  // Nodes mit Token durch (api/node_auth.py) — mit ihm ist es ein Vergleich.
  http.addHeader("X-Node-Id", g_config.node_id.c_str());

  // **Die String-Ueberladung, nicht die Zeigerform.** `HTTPClient::POST` verlangt ein
  // `uint8_t*` ohne `const`; das `const` einer `std::string` dafuer wegzucasten waere ein
  // Versprechen, das der Aufrufer nicht halten kann. Ein Stapel liegt bei ein paar hundert
  // Byte — die Kopie ist billiger als die Regel zu brechen.
  const int code = http.POST(String(payload.c_str()));
  if (code <= 0 && fehlertext != nullptr) {
    *fehlertext = std::string("keine Verbindung (") + HTTPClient::errorToString(code).c_str() + ")";
  } else if (code == 202 || code == 201) {
    if (fehlertext != nullptr) *fehlertext = http.getString().c_str();
  }
  http.end();
  return code;
}

// Schickt den Stapel an `POST /api/v1/measurements` der eigenen Instanz (WP-186a).
//
// **Ohne Uhr wird nicht gesendet.** Ein Wert ohne eigene Zeit ist auf diesem Weg schlechter
// als kein Wert: der Server setzte die Empfangszeit ein, und aus einer Wiederholung wuerde
// eine zweite Messung. Lieber eine Runde aussetzen, bis NTP steht.
void SendMeasurementsToApi(const std::vector<std::pair<std::string, double>>& messwerte) {
  // **Kein stilles Ueberspringen.** Ohne diese Zeile kehrte die Funktion wortlos um, und ein
  // Node ohne WLAN schwieg ueber den Grund — waehrend am anderen Ende jemand raet, ob es an
  // der Firmware, am Token oder an der Adresse liegt. Gemeldet wird beim **Wechsel**, nicht
  // in jedem Takt: eine Zeile alle zehn Sekunden waere dasselbe wie keine.
  static bool wlan_fehlte = false;
  if (WiFi.status() != WL_CONNECTED) {
    if (!wlan_fehlte) {
      Serial.println("API: kein WLAN — Werte werden nicht gesendet (SET wifi.ssid / wifi.pass).");
      wlan_fehlte = true;
    }
    return;
  }
  if (wlan_fehlte) {
    Serial.println("API: WLAN wieder da.");
    wlan_fehlte = false;
  }

  const std::string zeit = UtcIso8601Now();
  if (zeit.empty()) {
    Serial.println("API: Uhr steht noch nicht (NTP) — Werte werden nicht gesendet.");
    return;
  }
  if (g_config.node_token.empty()) {
    Serial.println("API: kein node.token gesetzt — die Anlage wuerde mit 401 antworten.");
    return;
  }

  const std::string payload = motherplant::BuildIngestPayload(g_config.node_id, messwerte, zeit);
  std::string antwort;
  const int code = PostJsonToApi("/api/v1/measurements", payload, &antwort);

  if (code == 202) {
    // Der Endpunkt antwortet mit einer Bilanz: angenommen und abgelehnt. Sie interessiert
    // hier nur, wenn etwas abgelehnt wurde — sonst waere jede Runde eine Logzeile.
    if (antwort.find("\"rejections\":[]") == std::string::npos) {
      Serial.printf("API: Werte teilweise abgelehnt — %s\n", antwort.c_str());
    } else if (!erster_erfolg_gemeldet) {
      // **Einmal sagen, dass es geht.** Ein Node, der bei Erfolg schweigt, ist von einem,
      // der gar nicht sendet, nicht zu unterscheiden — und genau diese Frage stand am
      // 2026-09-06 am anderen Ende im Raum.
      Serial.printf("API: verbunden mit %s, %u Werte angenommen.\n", g_config.api_host.c_str(),
                    static_cast<unsigned>(messwerte.size()));
      erster_erfolg_gemeldet = true;
    }
  } else if (code == 401) {
    Serial.println("API: 401 — node.token passt nicht zu dieser Anlage.");
  } else if (code == 429) {
    // **Der Stapel wird nicht weggeworfen**, er kommt in der naechsten Runde erneut. Dank
    // des eigenen Zeitstempels ist das harmlos.
    Serial.println("API: 429 — zu viele Werte je Minute, naechste Runde erneut.");
  } else if (code > 0) {
    Serial.printf("API: HTTP %d\n", code);
  } else {
    Serial.printf("API: %s\n", antwort.c_str());
  }
}

// Schickt eine Thermal-Rohmatrix an `POST /api/v1/ingest/nodes/{node_id}/thermal-captures`
// (WP-248). Dieselben Voraussetzungen wie `SendMeasurementsToApi` — eigene Uhr, gesetztes
// Token —, aber **kein MQTT-Rueckfall**: `MQTT_MAX_PACKET_SIZE` (platformio.ini) liegt bei
// 1024 Byte, eine Matrix mit `kThermalPixelCount` Werten sprengt das um ein Vielfaches.
// Ohne Cloud-Ingest (`UsesCloudIngest()`) bleibt die Kamera darum stumm — das meldet
// `PublishThermal()`, nicht diese Funktion.
void SendThermalCaptureToApi(const float* matrix, std::size_t count) {
  const std::string zeit = UtcIso8601Now();
  if (zeit.empty()) {
    Serial.println("Thermal: Uhr steht noch nicht (NTP) — Aufnahme wird nicht gesendet.");
    return;
  }
  if (g_config.node_token.empty()) {
    Serial.println("Thermal: kein node.token gesetzt — die Anlage wuerde mit 401 antworten.");
    return;
  }

  // **`reserve()` vor der Schleife, nicht danach gemessen.** 768 Werte ohne vorreservierten
  // Speicher heissen bis zu log2(768) ≈ 10 Reallokationen mit Kopie des bereits gewachsenen
  // Puffers — auf einem Geraet mit 320 KB RAM, WLAN- und TLS-Stack bereits belegt, ist das
  // der Unterschied zwischen einer Zuweisung, die durchgeht, und einer, die den Heap
  // fragmentiert und irgendwann fehlschlaegt. Am 2026-09-09 an echter Hardware genau so
  // aufgetreten: `abort()` beim ersten Versuch, eine volle Matrix zu senden (WP-248).
  // 9 Byte je Wert reicht fuer "-123.45," mit Rand; grosszuegiger als knapp ist hier billig.
  std::string werte;
  werte.reserve(count * 9 + 2);
  werte += "[";
  for (std::size_t i = 0; i < count; ++i) {
    if (i > 0) werte += ",";
    werte += motherplant::JsonNumber(matrix[i]);
  }
  werte += "]";

  // **In `werte` weiterschreiben statt eine zweite ~8-KB-Kopie ueber `operator+` zu bauen.**
  // Verkettete `+`-Ausdruecke legen bei `std::string` je Zwischenschritt eine eigene Kopie
  // an; bei einer schon reservierten Matrix waere das kurzzeitig der doppelte Speicher fuer
  // dieselben Daten, genau in dem Moment, in dem TLS fuer den Upload ohnehin schon Heap
  // braucht.
  std::string payload = "{\"captured_at\":";
  payload += motherplant::JsonString(zeit);
  payload += ",\"matrix\":";
  payload += werte;
  payload += "}";

  std::string antwort;
  const int code = PostJsonToApi(
      "/api/v1/ingest/nodes/" + g_config.node_id + "/thermal-captures", payload, &antwort);

  if (code == 201) {
    Serial.println("Thermal: Aufnahme angenommen.");
  } else if (code == 401) {
    Serial.println("Thermal: 401 — node.token passt nicht zu dieser Anlage.");
  } else if (code == 404) {
    Serial.println(
        "Thermal: 404 — fuer diesen Node ist kein Thermalsensor registriert "
        "(POST /api/v1/thermal-sensors in der Anlage).");
  } else if (code == 409) {
    Serial.println("Thermal: 409 — der registrierte Sensor ist keinem Grow zugeordnet.");
  } else if (code == 429) {
    Serial.println("Thermal: 429 — zu viele Aufnahmen je Minute, naechste Runde erneut.");
  } else if (code > 0) {
    Serial.printf("Thermal: HTTP %d\n", code);
  } else {
    Serial.printf("Thermal: %s\n", antwort.c_str());
  }
}

// Der Status ueber HTTPS (WP-210, Befund 1 aus WP-209).
//
// **Ohne diesen Weg meldete ein Node in Form B nie seine Version.** `PublishStatus()`
// beginnt mit `if (!mqtt_client.connected()) return;`, und in Form B ist MQTT nie
// verbunden: die Anlage sah einen Node, der alle zehn Sekunden Messwerte lieferte und
// daneben „Firmware noch nicht gemeldet" stand. **Und ohne Version gibt es keinen
// Versionsvergleich, also kein OTA** — nicht „schwierig", sondern die Anlage weiss nicht,
// was auf dem Geraet laeuft.
//
// **Dieselbe Nutzlast wie ueber MQTT** (`BuildStatusPayload`): ein Erzeuger, zwei
// Transportwege. Ein zweites Format waere eine zweite Wahrheit ueber dieselbe Meldung.
//
// **Kein NTP-Vorbehalt, anders als bei den Messwerten.** Ein Status hat keinen eigenen
// Zeitstempel — die Anlage schreibt die Empfangszeit, und die ist hier richtig. Der Node
// meldet sich damit auch, solange die Uhr noch nicht steht, und genau dann braucht man ihn
// am dringendsten.
void SendStatusToApi() {
  if (WiFi.status() != WL_CONNECTED) return;
  if (g_config.node_id.empty() || g_config.node_token.empty()) return;

  const std::string payload = motherplant::BuildStatusPayload(
      static_cast<std::uint32_t>(millis() / 1000), motherplant::kFirmwareVersion, WiFi.RSSI(),
      ESP.getFreeHeap());
  std::string antwort;
  const int code =
      PostJsonToApi("/api/v1/ingest/nodes/" + g_config.node_id + "/heartbeat", payload, &antwort);

  // **Gemeldet wird nur der Wechsel.** Der Status geht alle 30 s hinaus; eine Zeile je
  // Runde waere dasselbe wie keine (dieselbe Ueberlegung wie beim WLAN-Hinweis oben).
  static int letzter_code = -1;
  if (code == letzter_code) return;
  letzter_code = code;

  if (code == 202) {
    Serial.printf("API: Status angenommen (Firmware %s).\n", motherplant::kFirmwareVersion);
  } else if (code == 403) {
    Serial.println("API: 403 — das Token gehoert zu einem anderen Node als node.id.");
  } else if (code == 404) {
    Serial.println("API: 404 — diese Anlage kennt node.id nicht (in der Oberflaeche anmelden).");
  } else if (code > 0) {
    Serial.printf("API: Status HTTP %d\n", code);
  } else {
    Serial.printf("API: Status — %s\n", antwort.c_str());
  }
}

void PublishMeasurements() {
  // **Gesammelt und in einer Nachricht** (WP-160): die aktivierten Sensoren dieses Nodes
  // gehoeren zum selben Zeitpunkt. Zwei Veroeffentlichungen kurz nacheinander waeren zwei
  // Zeitpunkte, und genau daran scheitert spaeter jede Korrelation zwischen Klima und
  // Substrat.
  std::vector<std::pair<std::string, double>> messwerte;

  if (g_config.sht_enabled) {
    motherplant::Sht3xReading messung;
    const char* grund = "";
    if (!ReadSht3x(&messung, &grund)) {
      // **Nur dieser Sensor faellt aus, nicht die ganze Nachricht** — dieselbe Regel wie
      // beim DHT (WP-160).
      Serial.printf("SHT3x: %s\n", grund);
    } else {
      messwerte.emplace_back("temperature", messung.temperature_c);
      messwerte.emplace_back("humidity", messung.humidity_pct);
    }
  }

  if (g_config.ncir_enabled) {
    motherplant::Mlx90614Reading messung;
    const char* grund = "";
    if (!ReadMlx90614(&messung, &grund)) {
      // **Nur dieser Sensor faellt aus, nicht die ganze Nachricht** — dieselbe Regel wie
      // beim SHT3x (WP-220) und dem DHT (WP-160).
      Serial.printf("NCIR: %s\n", grund);
    } else {
      // **`leaf_temperature`, nicht `temperature`.** Dieser Schluessel gehoert der
      // Luft-/Umgebungstemperatur von DHT/SHT3x — ein Blattsensor braucht einen eigenen
      // Schluessel, damit beide nebeneinander bestehen und
      // `sensors/metrics.py::_climate_metrics` daraus `leaf_vpd`/`leaf_air_delta` bilden
      // kann (WP-240a). Auf der Anlage entscheidet, welcher `Sensor`-Eintrag
      // (`sensor_type=leaf_temperature`) diesen Node/Schluessel abonniert — dasselbe
      // generische Zuordnungsmodell wie bei `substrate_moisture`/`weight`.
      messwerte.emplace_back("leaf_temperature", messung.object_temperature_c);
    }
  }

  if (g_config.dht_enabled && dht != nullptr) {
    const float humidity = dht->readHumidity();
    const float temperature = dht->readTemperature();
    if (isnan(humidity) || isnan(temperature)) {
      // Ein fehlgeschlagener Sensorlesevorgang veröffentlicht nichts, statt einen alten oder
      // erfundenen Wert zu senden — der Hub erkennt einen ausbleibenden Wert an sich schon
      // als Stille, nicht als falsche Zahl.
      //
      // **Nur dieser Sensor faellt aus, nicht die ganze Nachricht.** Vor WP-160 gab es nur
      // den DHT, und ein Rueckgabewert hier war richtig; jetzt wuerde er die Substratfeuchte
      // mit verstummen lassen, obwohl sie gemessen wurde.
      Serial.println("DHT22: Lesefehler — Wert wird nicht veroeffentlicht");
    } else {
      messwerte.emplace_back("temperature", temperature);
      messwerte.emplace_back("humidity", humidity);
    }
  }

  if (g_config.soil_enabled) {
    const int soil_raw = ReadSoilRaw();
    // **Der Rohwert geht immer auf die serielle Konsole**, auch wenn er nicht veroeffentlicht
    // wird — er ist das Werkzeug zur Kalibrierung und zugleich die einzige Moeglichkeit, eine
    // falsche Verdrahtung zu erkennen, bevor jemand einer Prozentzahl glaubt.
    Serial.printf("Substratfeuchte: Rohwert %d\n", soil_raw);
    const motherplant::SoilCalibration kalibrierung{g_config.soil_raw_dry, g_config.soil_raw_wet};
    double soil_percent = 0.0;
    if (motherplant::SoilMoisturePercent(soil_raw, kalibrierung, &soil_percent)) {
      messwerte.emplace_back("substrate_moisture", soil_percent);
    } else if (!motherplant::IsPlausibleRawReading(soil_raw)) {
      Serial.println(
          "Substratfeuchte: Rohwert am Anschlag — Verdrahtung pruefen (ADC1-Pin? 3V3? GND?)");
    } else {
      Serial.println(
          "Substratfeuchte: keine Kalibrierung — SET sensor.soil.raw_dry / raw_wet, dann SAVE");
    }
  }

  if (g_config.weight_enabled) {
    long roh = 0;
    if (!ReadLoadCellMedian(&roh)) {
      Serial.println(
          "Waage: der HX711 antwortet nicht — Verdrahtung pruefen (DOUT, SCK, VCC, GND).");
    } else {
      // **Der Rohwert geht immer auf die serielle Konsole**, wie beim Feuchtesensor: er ist
      // das Werkzeug zum Tarieren und Eichen und zugleich die einzige Moeglichkeit, eine
      // falsche Verdrahtung zu erkennen, bevor jemand einer Zahl in Kilogramm glaubt.
      Serial.printf("Waage: Rohwert %ld\n", roh);
      const motherplant::LoadCellCalibration kalibrierung{
          g_config.weight_raw_zero, g_config.weight_raw_known, g_config.weight_known_kg};
      double kilogramm = 0.0;
      if (motherplant::WeightKilograms(roh, kalibrierung, &kilogramm)) {
        messwerte.emplace_back("weight", kilogramm);
      } else if (!motherplant::IsPlausibleLoadCellReading(roh)) {
        // **Der haeufigste Fehler bei diesem Bausatz.** Vier 50-kg-Halbbruecken ergeben
        // zusammen eine Vollbruecke; eine einzelne angeschlossen liefert einen Anschlagwert.
        Serial.println(
            "Waage: Rohwert am Anschlag — sind alle vier Halbbruecken zu einer Vollbruecke\n"
            "       verschaltet? Eine einzelne Zelle allein ist nicht messbar.");
      } else {
        Serial.println(
            "Waage: nicht kalibriert — leer tarieren (SET sensor.weight.raw_zero <roh>),\n"
            "       dann ein bekanntes Gewicht auflegen (raw_known und known_kg), SAVE.");
      }
    }
  }

  if (messwerte.empty()) return;

  if (UsesCloudIngest()) {
    SendMeasurementsToApi(messwerte);
    return;
  }

  if (!mqtt_client.connected()) return;
  const std::string payload = motherplant::BuildMeasurementsPayload(messwerte);
  mqtt_client.publish(NodeTopic("").c_str(), payload.c_str());
}

// Liest einen Rahmen und schickt ihn (WP-248). **Nur ueber Cloud-Ingest** — der Grund
// steht bei `SendThermalCaptureToApi`. Ein Node in Form A (MQTT) mit eingeschalteter
// Kamera meldet das einmalig, statt bei jedem Takt zu schweigen.
void PublishThermal() {
  if (!g_config.thermal_enabled) return;
  if (!UsesCloudIngest()) {
    static bool gemeldet = false;
    if (!gemeldet) {
      Serial.println(
          "Thermal: kein api.host gesetzt — die Rohmatrix ist fuer MQTT zu gross "
          "(MQTT_MAX_PACKET_SIZE). Cloud-Ingest einrichten (SET api.host).");
      gemeldet = true;
    }
    return;
  }

  static float matrix[motherplant::hal::kThermalPixelCount];
  if (!motherplant::hal::ReadThermalFrame(matrix, motherplant::hal::kThermalPixelCount)) {
    Serial.println("Thermal: MLX90640 liefert keinen Rahmen — Verkabelung/Adresse pruefen.");
    return;
  }
  SendThermalCaptureToApi(matrix, motherplant::hal::kThermalPixelCount);
}

void PublishStatus() {
  // **Der Schalter, der hier gefehlt hat** (WP-210). In Form B kommt der Broker nicht vor
  // (ADR-0026), und diese Funktion kehrte darum wortlos um.
  if (UsesCloudIngest()) {
    SendStatusToApi();
    return;
  }
  if (!mqtt_client.connected()) return;
  const std::string payload =
      motherplant::BuildStatusPayload(static_cast<std::uint32_t>(millis() / 1000),
                                     motherplant::kFirmwareVersion,
                                     WiFi.RSSI(), ESP.getFreeHeap());
  mqtt_client.publish(NodeTopic("/status").c_str(), payload.c_str());
}

// Was dieser Node ist und was er messen soll — als Erstes, noch vor jedem Netzversuch.
//
// **Der Node muss ein Lebenszeichen geben, bevor irgendetwas schiefgehen kann** (WP-160a).
// Ohne diese Ausgabe ist ein Node mit falschem WLAN-Passwort von einem toten Board nicht zu
// unterscheiden — beide schweigen. Und die Kalibrierung des Feuchtesensors findet am
// Schreibtisch statt, mit einem Glas Wasser und ohne Hub: sie darf nicht davon abhaengen,
// dass vorher eine Verbindung zustande kommt.
void PrintBanner(bool aus_nvs) {
  Serial.println();
  Serial.println("── motherplant Grow Node ──────────────────────────────");
  // **Die MAC zuerst.** Sie steht vor jedem Einrichten fest und ohne Zutun des Benutzers —
  // damit legt der Hub den Node vorab an und erkennt ihn nach dem Start wieder (WP-166b).
  Serial.printf("MAC    : %s\n", WiFi.macAddress().c_str());
  Serial.printf("Node   : %s (Grow %s)\n",
                g_config.node_id.empty() ? "<nicht gesetzt>" : g_config.node_id.c_str(),
                g_config.grow_id.empty() ? "-" : g_config.grow_id.c_str());
  Serial.printf("Quelle : %s\n",
                g_config.sensor_source.empty() ? "<nicht gesetzt>" : g_config.sensor_source.c_str());
  Serial.printf("Konfig : %s%s\n", aus_nvs ? "aus dem NVS" : "Werkszustand",
                motherplant::HasCompiledDefaults() ? " (mit einkompilierter Vorbelegung)" : "");
  if (g_config.dht_enabled) {
    Serial.printf("DHT22  : an, Pin %d\n", g_config.dht_pin);
  } else {
    Serial.println("DHT22  : aus");
  }
  if (g_config.sht_enabled) {
    Serial.printf("SHT3x  : an, SDA %d, SCL %d, Adresse 0x%02X\n", g_config.sht_sda_pin,
                  g_config.sht_scl_pin, motherplant::kSht3xAddress);
  } else {
    Serial.println("SHT3x  : aus   (M5Stack ENV III / ENV II: hier einschalten, nicht DHT22)");
  }
  if (g_config.thermal_enabled) {
    Serial.printf("Thermal: an, SDA %d, SCL %d, Takt %u ms\n", g_config.thermal_sda_pin,
                  g_config.thermal_scl_pin, g_config.thermal_interval_ms);
  } else {
    Serial.println("Thermal: aus   (MLX90640: hier einschalten)");
  }
  if (g_config.ncir_enabled) {
    Serial.printf("NCIR   : an, SDA %d, SCL %d, Adresse 0x%02X\n", g_config.ncir_sda_pin,
                  g_config.ncir_scl_pin, motherplant::kMlx90614Address);
  } else {
    Serial.println("NCIR   : aus   (M5Stack NCIR / MLX90614: hier einschalten)");
  }
  if (g_config.soil_enabled) {
    Serial.printf("Substratfeuchte: an, Pin %d, trocken %d, nass %d\n", g_config.soil_pin,
                  g_config.soil_raw_dry, g_config.soil_raw_wet);
  } else {
    Serial.println("Substratfeuchte: aus");
  }
  if (g_config.weight_enabled) {
    Serial.printf("Waage  : an, DOUT %d, SCK %d, null %ld, %g kg bei %ld\n",
                  g_config.weight_dout_pin, g_config.weight_sck_pin, g_config.weight_raw_zero,
                  g_config.weight_known_kg, g_config.weight_raw_known);
  } else {
    Serial.println("Waage  : aus");
  }
  // **Der Wert, den man nicht sieht und der alles verhindert** (WP-223). Ein beschaedigtes
  // `mqtt.ca` im NVS ueberlebt jedes Flashen, und mbedTLS meldet danach einen
  // Base64-Fehler, waehrend der Node im Sekundentakt „Broker nicht erreichbar" sagt. Am
  // 2026-09-07 genau so passiert. Also: hier steht, woher der Vertrauensanker kommt.
  if (g_config.mqtt_use_tls) {
    Serial.printf("MQTT-CA: %s\n", g_config.mqtt_ca_cert.empty()
                                        ? "eingebaute Wurzeln (ISRG X1/X2)"
                                        : "eigene aus dem NVS — UNSET mqtt.ca nimmt die eingebauten");
  }
  Serial.printf("Aktoren: %u\n", static_cast<unsigned>(g_config.actuator_count));
  for (std::size_t i = 0; i < g_config.actuator_count; ++i) {
    Serial.printf("  %u: %s, GPIO%d\n", static_cast<unsigned>(i),
                  g_config.actuators[i].device_id.c_str(), g_config.actuators[i].pin);
  }

  // **Ein Node ohne Konfiguration laeuft trotzdem los und sagt, was ihm fehlt** (WP-166a.4).
  for (const std::string& eintrag : motherplant::MissingConfig(g_config)) {
    Serial.printf("fehlt  : %s\n", eintrag.c_str());
  }
  for (const std::string& eintrag : motherplant::ValidateConfig(g_config)) {
    Serial.printf("Fehler : %s\n", eintrag.c_str());
  }
  Serial.println("Einrichten: HELP eingeben (115200 Baud, Zeilenende senden).");
  Serial.println("──────────────────────────────────────────────────────");
}

// Was von der Konfiguration in Hardware sichtbar wird. Getrennt von `setup()`, weil es nach
// einem `SAVE` erst mit dem Neustart greift — Pin-Modi im laufenden Betrieb umzuwerfen wäre
// ein Zustand, den niemand nachvollzieht.
void ApplyConfigToHardware() {
  failsafe = FailSafeController(g_config.failsafe_timeout_s);
  fallback_light_timer =
      LocalLightTimer(g_config.fallback_light_on_s, g_config.fallback_light_off_s);

  if (g_config.dht_enabled) {
    dht = new DHT(g_config.dht_pin, DHT22);
    dht->begin();
  }
  if (g_config.sht_enabled || g_config.thermal_enabled || g_config.ncir_enabled) {
    // **Der Bus wird nur gestartet, wenn ein Sensor daran haengt.** `Wire.begin()` belegt
    // zwei Pins mit Pull-ups; auf einem Node ohne I2C-Sensor waeren das zwei Pins, die
    // jemand anders braucht.
    //
    // **Nur einmal, auch wenn mehrere Sensoren an sind.** SHT3x, MLX90640 und das NCIR
    // teilen sich denselben physischen Draht (verschiedene Busadressen) —
    // `ValidateConfig` verlangt dafuer dieselben Pins bei allen dreien, also ist es
    // gleichgueltig, welche der Angaben hier gilt.
    const int sda = g_config.sht_enabled       ? g_config.sht_sda_pin
                     : g_config.thermal_enabled ? g_config.thermal_sda_pin
                                                 : g_config.ncir_sda_pin;
    const int scl = g_config.sht_enabled       ? g_config.sht_scl_pin
                     : g_config.thermal_enabled ? g_config.thermal_scl_pin
                                                 : g_config.ncir_scl_pin;
    Wire.begin(sda, scl);
  }
  if (g_config.thermal_enabled) {
    motherplant::hal::SetupThermalCamera();
  }
  if (g_config.soil_enabled) {
    // 11 dB Daempfung: damit reicht der Messbereich bis rund 3,1 V. Der Sensor liefert an
    // 3,3 V trocken etwa 2,4 V — mit der Vorgabe (0–1,1 V) waere alles ueber einem Viertel
    // Feuchte derselbe Anschlagwert.
    analogSetPinAttenuation(g_config.soil_pin, ADC_11db);
  }
  motherplant::hal::SetupLoadCell(g_config);
  motherplant::hal::SetupActuators(g_config);

  if (g_config.mqtt_use_tls) {
    // **Ist keine CA konfiguriert, gelten die oeffentlichen Wurzeln** (WP-211).
    //
    // Bis hierher war `mqtt.ca` Pflicht, und darin stand die Haus-CA — richtig fuer einen
    // Hub im Heimnetz (ADR-0017). Eine Cloud-Instanz hat keine Haus-CA, sondern ein
    // Let's-Encrypt-Zertifikat; dafuer braucht der Node dieselben Wurzeln, die der
    // HTTPS-Weg schon benutzt (`SendMeasurementsToApi`).
    //
    // **Und es geht nicht anders herum:** ein PEM ueber `SET mqtt.ca` passt nicht durch
    // die serielle Leitung. Die Zeilengrenze des Einrichtungsprotokolls sind 128 Byte
    // (`MAX_LINE_BYTES`, der UART-FIFO), ein Wurzelzertifikat ist rund zehnmal so lang.
    // Die Wurzeln **muessen** darum im Abbild liegen.
    //
    // Die Reihenfolge ist Absicht: eine ausdruecklich konfigurierte CA gewinnt. Wer eine
    // eigene benutzt, hat einen Grund, und ein eingebauter Vorrat darf ihn nicht
    // uebergehen.
    if (g_config.mqtt_ca_cert.empty()) {
      tls_client.setCACert(motherplant::kTrustRootsPem);
    } else {
      tls_client.setCACert(g_config.mqtt_ca_cert.c_str());
    }
    active_client = &tls_client;
  } else {
    active_client = &plain_client;
  }
  mqtt_client.setClient(*active_client);
}

// Eine Zeile des Einrichtungsprotokolls. Die Nebenwirkungen stehen hier und nicht im Parser:
// NVS und Neustart gibt es nativ nicht, und beides wäre damit ungetestet (ADR-0014).
void HandleConfigLine(const std::string& line) {
  const motherplant::ConfigResponse antwort = motherplant::ExecuteConfigCommand(line, &g_config);
  for (const std::string& zeile : antwort.lines) {
    Serial.println(zeile.c_str());
  }
  switch (antwort.effect) {
    case ConfigEffect::kSave:
      if (motherplant::nvs::Save(g_config)) {
        Serial.printf("%sOK gespeichert — REBOOT uebernimmt sie\n",
                      motherplant::kConfigResponsePrefix);
      } else {
        Serial.printf("%sERR das Speichern ist fehlgeschlagen\n",
                      motherplant::kConfigResponsePrefix);
      }
      break;
    case ConfigEffect::kErase:
      motherplant::nvs::Erase();
      Serial.printf("%sOK NVS geloescht — REBOOT stellt den Werkszustand her\n",
                    motherplant::kConfigResponsePrefix);
      break;
    case ConfigEffect::kReboot:
      Serial.flush();
      ESP.restart();
      break;
    case ConfigEffect::kNone:
      break;
  }
}

// **Zeichenweise, ohne zu blockieren.** `Serial.readStringUntil` würde bis zum Timeout warten
// und dabei die Messung und den Fail-Safe anhalten — auf einem Node, dessen einzige Aufgabe
// gerade das Schalten ist, wäre das der falsche Handel.
void PollSerialConfig() {
  while (Serial.available() > 0) {
    const int c = Serial.read();
    if (c < 0) break;
    if (c == '\n' || c == '\r') {
      if (!command_line.empty()) {
        HandleConfigLine(command_line);
        command_line.clear();
      }
      continue;
    }
    if (command_line.size() >= kMaxCommandLineLength) {
      // Abschneiden wäre schlimmer als verwerfen: eine halbe Root-CA sähe gesetzt aus.
      Serial.printf("%sERR Zeile zu lang (>%u Zeichen), verworfen\n",
                    motherplant::kConfigResponsePrefix,
                    static_cast<unsigned>(kMaxCommandLineLength));
      command_line.clear();
      // Den Rest der Zeile mitverwerfen, sonst wird er als neue Befehle gelesen.
      while (Serial.available() > 0 && Serial.peek() != '\n' && Serial.peek() != '\r') {
        Serial.read();
      }
      continue;
    }
    command_line += static_cast<char>(c);
  }
}

}  // namespace

void setup() {
  // **Vor `begin()`, sonst wirkt es nicht.**
  Serial.setRxBufferSize(kSerialRxBufferSize);
  Serial.begin(115200);
  // Kurz warten: die serielle Konsole des Entwicklungsrechners haengt sich erst nach dem
  // Reset an, und ohne diese Pause faellt genau der Banner in die Luecke.
  delay(500);

  // **Der Watchdog steht vor allem anderen** (WP-207, Fund vom 2026-09-09 am AtomS3
  // Lite): er stand bisher erst nach `PrintBanner()`/`ApplyConfigToHardware()` — ein Hänger
  // dort (beobachtet: totale Stille nach dem NVS-Log, stabiler USB-Port, kein Reset, auch
  // nach Minuten) hatte damit **keine** Rettung und keinen Hinweis, welche Zeile es war. Der
  // Watchdog hier schützt auch NVS-Laden, Banner und Hardware-Anwendung — alles davon
  // ist synchroner Code ohne Netzwerkwartezeit (WP-176) und bleibt weit unter den 10 s.
  //
  // **Sieben `CHECKPOINT`-Zeilen (2026-09-09 bis 2026-09-09) sind hier wieder raus** — sie
  // hatten genau diesen Hang aufgespürt (die eigentliche Ursache waren ein fehlendes
  // `ARDUINO_USB_CDC_ON_BOOT` und die zu spät scharfgeschaltete Watchdog-Reihenfolge, nicht
  // diese Zeilen selbst). Nach mehreren Dutzend erfolgreichen Boots/Reboots am echten
  // ESP32-DevKit in derselben Session (inklusive mehrerer Absturz-Wiederanläufe über
  // `task_wdt`) galt die Fehlersuche als abgeschlossen, ohne dass eigens ein Test *ohne*
  // die Checkpoints gefahren wurde — die Zeilen selbst hatten nie eine Zeitwirkung über
  // reine UART-Ausgabe hinaus.
  esp_task_wdt_init(kHardwareWatchdogTimeoutS, /*panic_on_timeout=*/true);
  esp_task_wdt_add(nullptr);  // aktueller Task (loop) — ein Hänger löst einen Neustart aus.

  // **Erst die Vorbelegung, dann das NVS.** Was gespeichert ist, gewinnt — und was nicht
  // gespeichert ist, bleibt auf dem einkompilierten Wert. So arbeitet der Entwicklerweg
  // weiter wie bisher, während ein generisch geflashter Node ausschliesslich aus dem NVS
  // lebt (WP-166a).
  g_config = motherplant::DefaultNodeConfig();
  const bool aus_nvs = motherplant::nvs::Load(&g_config);

  PrintBanner(aus_nvs);
  ApplyConfigToHardware();

  // **`setup()` wartet auf nichts mehr** (WP-176). Vorher stand hier ein blockierender
  // Verbindungsaufbau von bis zu 20 s. In dieser Zeit las der Node die serielle Leitung
  // nicht — `PollSerialConfig()` steht in `loop()`, und `loop()` lief noch nicht. Der
  // Banner sagte derweil "Einrichten: HELP eingeben", und der Node antwortete nicht.
  //
  // Es blieb nicht bei Wartezeit: der Aufruf wiederholte sich im Betrieb alle
  // `kReconnectIntervalMs`, und eine lange Zeile, die in so ein Fenster fiel, verlor
  // unterwegs ein Stueck. Der Verbindungsaufbau laeuft jetzt nebenher, `loop()` sieht in
  // jedem Durchlauf nach.
  StartWiFiVersuch();
  last_reconnect_ms = millis();
}

void loop() {
  esp_task_wdt_reset();

  // **Vor allem anderen.** Ein Node, der sich nicht verbinden kann, ist genau der, der
  // eingerichtet werden muss — die serielle Leitung darf nicht davon abhängen, dass zuvor
  // irgendetwas gelingt.
  PollSerialConfig();

  // Ist der laufende Versuch inzwischen durch? Beides kostet nichts, wenn keiner laeuft.
  const bool frisch_verbunden = PollWiFi();
  PollNtp();

  // Wiederverbinden in Abstaenden statt in jedem Durchlauf (WP-160a): ein fehlgeschlagener
  // MQTT-Versuch kostet Zeit, und die Messung ist in dieser Lage das Einzige, was noch
  // laeuft. Der WLAN-Versuch kostet dagegen nichts mehr — er wird nur noch angestossen.
  if (CanTalkToHub() && millis() - last_reconnect_ms >= kReconnectIntervalMs) {
    if (WiFi.status() != WL_CONNECTED && !wifi_versuch_laeuft) {
      last_reconnect_ms = millis();
      StartWiFiVersuch();
    } else if (WiFi.status() == WL_CONNECTED && !mqtt_client.connected()) {
      last_reconnect_ms = millis();
      ConnectMqtt();
    }
  }
  if (frisch_verbunden && CanTalkToHub()) {
    ConnectMqtt();
  }
  mqtt_client.loop();

  const std::uint32_t now_s = static_cast<std::uint32_t>(millis() / 1000);
  const NodeMode mode_before = failsafe.Mode();
  failsafe.Poll(now_s);

  if (failsafe.IsFallbackActive()) {
    ApplyFallbackToAllChannels();
  } else if (mode_before == NodeMode::kFallback) {
    // Rückkehr aus dem Fallback: den zuletzt vom Hub bekannten Wunsch wiederherstellen, nicht
    // beim Fallback-Zustand stehenbleiben.
    ApplyCommandedToAllChannels();
  }

  const unsigned long now_ms = millis();
  if (now_ms - last_measurement_ms >= g_config.measurement_interval_ms) {
    PublishMeasurements();
    last_measurement_ms = now_ms;
  }
  if (now_ms - last_status_ms >= g_config.status_interval_ms) {
    PublishStatus();
    last_status_ms = now_ms;
  }
  if (g_config.thermal_enabled && now_ms - last_thermal_ms >= g_config.thermal_interval_ms) {
    PublishThermal();
    last_thermal_ms = now_ms;
  }
}
