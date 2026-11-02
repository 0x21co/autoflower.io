// Die Konfiguration eines Nodes als Laufzeitwert (WP-166a, ADR-0014, ADR-0024).
//
// **Warum das hier steht und nicht in include/node_config.h.** Bisher waren Kennungen,
// Verdrahtung und Zugangsdaten Makros: jeder Node war damit ein eigener Build, und ein
// generisch gebautes Binary — die Voraussetzung fuer „flashen ohne Toolchain" — gab es
// nicht. Hier stehen dieselben Werte als Struktur, ohne Arduino-Abhaengigkeit, also nativ
// pruefbar. Die Kopfdateien bleiben als **Vorgabewerte** fuer den Entwicklerweg
// (src/config_defaults.h); zur Laufzeit gilt, was im NVS steht.
//
// **Die Pruefungen sind der eigentliche Ertrag dieser Datei.** Ein Analogsensor an einem
// ADC2-Pin misst am Schreibtisch und schweigt im Betrieb; ein Relais an GPIO34 schaltet nie.
// Beides sieht nach defekter Hardware aus. Hier faellt es beim Eintragen auf, nicht im Zelt.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace motherplant {

// Obergrenze, nicht feste Groesse. **Null Kanaele sind ein gueltiger Zustand** (WP-166a.5):
// ein reiner Sensor-Node (Atom Lite am Grove-Stecker) hat keine Aktoren, und der Fail-Safe
// hat dann schlicht nichts zu schalten.
inline constexpr std::size_t kMaxActuatorChannels = 8;

// Unkomprimierter P-256-Punkt (0x04||X||Y), wie in include/node_config.h.example beschrieben.
inline constexpr std::size_t kFirmwarePublicKeySize = 65;

// Ein Aktor-Kanal. Entspricht einem in der Device Registry angelegten Geraet (Spec §10) —
// `device_id` muss mit der ID im Backend uebereinstimmen, sonst veroeffentlicht der Node
// unter einem Topic, das niemand abonniert hat.
struct ActuatorChannelConfig {
  enum class Kind { kRelay, kPwm, kAnalog10V };

  std::string device_id;
  Kind kind = Kind::kRelay;
  int pin = -1;
  int ledc_channel = -1;  // nur fuer kPwm/kAnalog10V, sonst -1
  bool is_exhaust_role = false;
  bool is_circulation_role = false;
  bool is_light_role = false;
  bool is_irrigation_role = false;
};

// Alles, was einen Node von einem anderen unterscheidet. Die Vorgaben hier sind die
// unschaedlichen: kein WLAN, kein Broker, keine Sensoren, keine Aktoren. Ein Node in diesem
// Zustand laeuft los und sagt, was ihm fehlt (MissingConfig), statt stumm zu bleiben.
struct NodeConfig {
  std::string wifi_ssid;
  std::string wifi_password;

  std::string mqtt_host;
  int mqtt_port = 1883;
  bool mqtt_use_tls = false;
  std::string mqtt_username;
  std::string mqtt_password;
  std::string mqtt_ca_cert;

  // ── Der Weg in eine Cloud-Instanz (WP-186a, ADR-0026) ────────────────────────────
  //
  // **Form B spricht HTTPS statt MQTT.** Ein Kunde ohne Hub schickt seine Werte an
  // `POST /api/v1/measurements` der eigenen Instanz; der Broker steht dort gar nicht zur
  // Verfuegung. Welcher der beiden Wege laeuft, entscheidet allein, ob `api_host` gesetzt
  // ist — **nie beide**: ein Node, der doppelt liefert, ist schlimmer als einer, der
  // schweigt.
  //
  // Der Vertrauensanker ist der **oeffentliche Let's-Encrypt-Root**, nicht die Haus-CA und
  // **nicht** das konkrete Zertifikat: das wird alle 90 Tage erneuert, und wer es festnagelt,
  // hat alle drei Monate stumme Nodes (WP-186a, Auflage).

  std::string api_host;
  /// Nur der Hostname, ohne Schema und ohne Pfad — z. B. `site-001.motherplant.io`.

  std::string node_token;
  /// Das Geheimnis fuer `X-Node-Token` (ADR-0008). Wird wie das Broker-Passwort maskiert
  /// zurueckgelesen; die Firmware gibt es nicht heraus.

  std::string node_id;
  std::string grow_id;
  std::string sensor_source;

  std::uint32_t measurement_interval_ms = 10000;
  std::uint32_t status_interval_ms = 30000;

  std::uint32_t failsafe_timeout_s = 60;
  std::uint32_t fallback_light_on_s = 6UL * 3600UL;
  std::uint32_t fallback_light_off_s = 22UL * 3600UL;
  std::uint32_t local_utc_offset_s = 0;

  bool dht_enabled = false;
  int dht_pin = 4;

  // ── SHT3x am I2C-Bus (WP-220) ───────────────────────────────────────────────────
  //
  // **Der zweite Klimasensor, und der erste am Bus.** In der M5Stack-ENV-III-Einheit sitzt
  // ein SHT30; sie steckt am Grove-Stecker des Atom Lite, ohne Loeten. Der DHT22 bleibt
  // daneben stehen — er haengt an einer einzelnen Datenleitung und ist ein anderes
  // Bauteil, kein aelteres.
  //
  // **Die Vorgaben sind die Grove-Pins des Atom Lite:** SDA an GPIO26, SCL an GPIO32.
  // Ausgerechnet GPIO26 ist als **Analog**eingang unbenutzbar (ADC2, belegt solange WLAN
  // laeuft, siehe IsAdc1Pin) — als I2C-Leitung ist er einwandfrei. Dieselben zwei Pins
  // sind auch die Vorgabe der Waage; beides gleichzeitig geht am Grove-Stecker nicht, und
  // `ValidateConfig` sagt das, statt es geschehen zu lassen.
  bool sht_enabled = false;
  int sht_sda_pin = 26;
  int sht_scl_pin = 32;

  // ── MLX90640 Thermalkamera am I2C-Bus (WP-248) ──────────────────────────────────
  //
  // **Derselbe Bus wie SHT3x, andere Chipgeneration.** I2C traegt mehrere Geraete auf
  // denselben zwei Leitungen (unterschiedliche Busadressen) — anders als bei SHT3x/Waage
  // am Atom Lite ist das hier also **kein** Konfliktfall wie GPIO-Ueberschneidung, sondern
  // der Normalfall des Busses. `ValidateConfig` verlangt trotzdem dieselben Pins fuer
  // beide, wenn beide eingeschaltet sind — zwei verschiedene Angaben fuer denselben
  // physischen Draht waeren eine Behauptung, keine Konfiguration.
  //
  // **Die Vorgaben sind die Grove-Pins des AtomS3 Lite:** SDA an GPIO1 (G1), SCL an GPIO2
  // (G2) — M5Stack-Dokumentation, am 2026-09-09 noch nicht an echtem I2C-Sensor
  // gegengeprueft (WP-207, WP-248). Auf dem klassischen ESP32 (Atom Lite/NodeMCU) sind
  // das andere Pins, aber dort gibt es (noch) keine Thermalkamera, und
  // `GM_NO_DEFAULT_SENSORS` haelt `thermal_enabled` ohnehin auf `false`, bis der Benutzer
  // ausdruecklich einschaltet.
  bool thermal_enabled = false;
  int thermal_sda_pin = 1;
  int thermal_scl_pin = 2;

  std::uint32_t thermal_interval_ms = 60000;
  /// Eigener Takt, nicht `measurement_interval_ms`: eine Rohmatrix ist keine
  /// Messwert-Zeile, sondern rund 768 Fliesskommazahlen als JSON-Anfrage — dieselbe
  /// Begruendung wie bei `Settings.ingest_max_thermal_captures_per_minute` im Backend.
  /// Eine Pflanzenbeobachtung braucht keine Zehn-Sekunden-Aufloesung
  /// (`docs/PFLANZENINTELLIGENZ_PRODUKTKONZEPT.md`, PI-02).

  // ── M5Stack NCIR (MLX90614) am I2C-Bus (WP-240c) ────────────────────────────────
  //
  // **Der Punktsensor-Pfad zur Blatttemperatur.** Anders als die Thermalkamera (oben,
  // fuer den Matrix-Pfad zurueckgebaut, WP-274) liefert dieser Sensor keine Waermebild-
  // Matrix, sondern einen einzelnen Infrarot-Messwert dessen, worauf er zeigt — bei
  // diesem Node also ein Blatt statt der Luft. `leaf_temperature` existiert bereits als
  // generischer `SensorType` (`backend/core/seed.py`); dieser Treiber ist der erste
  // physische Weg, ihn tatsaechlich zu fuellen (WP-240b war der Matrix-Weg und ist mit
  // dem gesamten Thermal-Strang entfallen).
  //
  // **Derselbe Bus wie SHT3x/MLX90640** (Grove-Stecker, geteilte SDA/SCL-Leitungen).
  // `ValidateConfig` verlangt darum dieselben Pins bei allen aktiven I2C-Sensoren, und
  // `ApplyConfigToHardware()` (main.cpp) ruft `Wire.begin()` weiterhin nur einmal auf —
  // dieselbe Begruendung wie beim Thermal-Kommentar oben.
  //
  // **Die Vorgabe-Pins sind die Grove-Pins des Atom Lite** (SDA GPIO26, SCL GPIO32,
  // wie beim SHT3x) — der M5Stack-NCIR-Sensor wird ueblicherweise am selben,
  // loetfreien Grove-Stecker betrieben wie die ENV-III-Einheit. Auf einem AtomS3 Lite
  // mit Thermalkamera-Vorgabe (GPIO1/2) gilt wie beim SHT3x: `ValidateConfig` verlangt
  // uebereinstimmende Pins, sobald mehr als ein I2C-Sensor eingeschaltet ist — die
  // Vorgaben muessen dann von Hand aneinander angeglichen werden (SET sensor.ncir.sda/
  // .scl).
  bool ncir_enabled = false;
  int ncir_sda_pin = 26;
  int ncir_scl_pin = 32;
  // **Kein eigener Takt wie bei der Thermalkamera** — eine einzelne Objekttemperatur ist
  // eine gewoehnliche Messwert-Zeile, keine Rohmatrix; sie laeuft mit
  // `measurement_interval_ms` wie SHT3x, DHT22, Substratfeuchte und Waage.

  bool soil_enabled = false;
  int soil_pin = 34;
  int soil_raw_dry = 0;
  int soil_raw_wet = 0;
  int soil_samples = 16;

  // ── Waegezelle am HX711 (WP-175) ────────────────────────────────────────────────
  //
  // **Sie haengt nicht am ADC.** Der HX711 bringt seinen eigenen 24-Bit-Wandler mit und
  // spricht ueber zwei gewoehnliche Digitalpins. Die ADC1-Regel oben gilt hier also nicht —
  // dafuer braucht DOUT einen eingangs- und SCK einen ausgangsfaehigen Pin.
  //
  // Die Vorgaben 32 und 26 sind die beiden Pins am **Grove-Stecker des M5Stack Atom Lite**:
  // dort haengt ein HX711-Modul ohne Loeten dran, und beide taugen als Digital-Ein- und
  // -Ausgang.
  bool weight_enabled = false;
  int weight_dout_pin = 32;
  int weight_sck_pin = 26;

  // Nullpunkt (leere Waage) und ein Rohwert bei einem **bekannten** Gewicht. Anders als
  // beim Feuchtesensor sind das nicht zwei Stuetzstellen derselben Groesse.
  long weight_raw_zero = 0;
  long weight_raw_known = 0;
  double weight_known_kg = 0.0;
  // Wie viele Einzelmessungen in den **Median** gehen — nicht in einen Mittelwert: ein
  // einzelner Ausreisser (WLAN unterbricht den Lesevorgang) zieht einen Mittelwert mit.
  int weight_samples = 5;

  // **Pro Anlage verschieden** (scripts/firmware_key.sh, ADR-0018). Ein generisch gebautes
  // Binary ohne diesen Wert nimmt kein OTA-Update dieser Anlage an — der Node waere nach dem
  // ersten Update-Versuch stumm, und das saehe nicht nach einem Konfigurationsfehler aus.
  bool firmware_public_key_set = false;
  std::uint8_t firmware_public_key[kFirmwarePublicKeySize] = {};

  std::size_t actuator_count = 0;
  ActuatorChannelConfig actuators[kMaxActuatorChannels];
};

// ── Pin-Pruefungen ───────────────────────────────────────────────────────────────────────
//
// **Zwei Chipgenerationen seit dem AtomS3 Lite (WP-207), eine Quelldatei.** `core/` ist
// bewusst frei von Arduino-Abhaengigkeiten (ADR-0014) und baut unveraendert fuer ESP32 und
// ESP32-S3 — nur die Pin-Tabellen selbst sind verschieden, nicht der Code drumherum. Beide
// Fassungen bleiben unter eigenem Namen (`…Classic`/`…S3`) stehen, damit der native Test
// (der nie fuer S3 uebersetzt) trotzdem beide pruefen kann, statt eine Haelfte blind zu
// vertrauen.

// **ESP32 (NodeMCU, Atom Lite) — ADC1: GPIO32–39.** ADC2 ist nicht benutzbar, solange WLAN
// laeuft — der ESP32 belegt ihn dann selbst. Ein Analogsensor an GPIO0, 2, 4, 12–15 oder
// 25–27 funktioniert am Schreibtisch und schweigt im Betrieb (WP-160, WP-166a.1a).
constexpr bool IsAdc1PinClassic(int pin) { return pin >= 32 && pin <= 39; }

// **ESP32-S3 (AtomS3 Lite) — ADC1: GPIO1–10, ADC2: GPIO11–20.** Andere Silizium-Generation,
// andere Aufteilung (Espressif-Datenblatt ESP32-S3, Kapitel ADC) — dieselbe WLAN-Falle wie
// beim klassischen ESP32, nur an anderen Pins. Am 2026-09-09 vor dem ersten Board-Kontakt
// aus dem Datenblatt uebernommen, noch nicht an echter Hardware gegengeprueft (WP-207).
constexpr bool IsAdc1PinS3(int pin) { return pin >= 1 && pin <= 10; }

#if defined(CONFIG_IDF_TARGET_ESP32S3) && CONFIG_IDF_TARGET_ESP32S3
constexpr bool IsAdc1Pin(int pin) { return IsAdc1PinS3(pin); }
#else
constexpr bool IsAdc1Pin(int pin) { return IsAdc1PinClassic(pin); }
#endif

// **GPIO34–39 koennen beim klassischen ESP32 nicht ausgeben.** Sie sind reine Eingaenge ohne
// Treiberstufe; ein Relais daran schaltet nie. Dieselbe Klasse Fehler wie die ADC2-Falle,
// nur andersherum, und darum an derselben Stelle abgefangen. GPIO6–11 haengen am SPI-Flash
// und sind belegt.
//
// **GPIO16/17 sind chipabhaengig.** Auf dem ESP32-PICO-D4 (M5Stack Atom Lite) haengt der
// eingebaute Flash daran. Wer sie ansteuert, zieht dem Chip den Boden unter den Fuessen weg:
// am 2026-09-05 startete ein frisch beschriebenes Atom im Sekundentakt neu
// (`rst:0x8 (TG1WDT_SYS_RESET)`), weil die vorbelegte Aktortabelle des NodeMCU GPIO16 und 17
// benutzte. Von aussen sieht das aus wie eine kaputte Firmware.
//
// Die Sperre steht am Build, nicht an einer Laufzeiterkennung: welcher Chip auf dem Board
// sitzt, weiss die Toolchain sicher, und `esptool` erst nach dem Schreiben.
#if defined(GM_EMBEDDED_FLASH_PINS_16_17)
constexpr bool IsEmbeddedFlashPin(int pin) { return pin == 16 || pin == 17; }
#else
constexpr bool IsEmbeddedFlashPin(int) { return false; }
#endif

constexpr bool IsOutputCapablePinClassic(int pin) {
  return pin >= 0 && pin <= 33 && !(pin >= 6 && pin <= 11) && pin != 20 && pin != 24 &&
         !IsEmbeddedFlashPin(pin);
}

// Digitaler Eingang (DHT): alles ausser dem Flash-Bereich.
constexpr bool IsInputCapablePinClassic(int pin) {
  return pin >= 0 && pin <= 39 && !(pin >= 6 && pin <= 11) && pin != 20 && pin != 24 &&
         !IsEmbeddedFlashPin(pin);
}

// **ESP32-S3: GPIO22–25 existieren auf diesem Chip nicht** (Luecke in der Pinbelegung, kein
// Bestueckungsdetail des AtomS3 Lite). **GPIO26–32 haengen am eingebauten SPI-Flash** —
// dieselbe Fehlerklasse wie `IsEmbeddedFlashPin` beim Atom Lite, nur eine andere
// Chipgeneration mit anderen Pins. **GPIO19/20 sind D-/D+ des nativen USB**: das
// PlatformIO-Board-Profil `m5stack-atoms3.json` setzt `ARDUINO_USB_MODE=1` fest, damit die
// serielle Konsole ohne externen Adapter funktioniert (derselbe Weg wie beim Atom Lite,
// nur ueber `ttyACM` statt `ttyUSB`, siehe `drivers/esp32_serial.py`) — beide Pins sind
// darum in diesem Projekt dauerhaft belegt, nicht nur optional in Gebrauch.
//
// **Keine reinen Eingangspins mehr.** Anders als beim klassischen ESP32 (GPIO34–39) ist
// beim S3 jeder GPIO ueber die GPIO-Matrix ausgabefaehig — Espressif-Datenblatt, Kapitel
// GPIO. Input und Output teilen sich darum dieselbe Tabelle.
//
// **Wie bei `IsAdc1PinS3`: aus dem Datenblatt, am 2026-09-09 noch nicht an echter Hardware
// gegengeprueft** (WP-207) — insbesondere, ob der Grove-Stecker des AtomS3 Lite (G1/G2) mit
// dieser Tabelle zusammenpasst.
constexpr bool IsGpioUsableS3(int pin) {
  return ((pin >= 0 && pin <= 21) || (pin >= 26 && pin <= 48)) && !(pin >= 26 && pin <= 32) &&
         pin != 19 && pin != 20;
}

constexpr bool IsOutputCapablePinS3(int pin) { return IsGpioUsableS3(pin); }
constexpr bool IsInputCapablePinS3(int pin) { return IsGpioUsableS3(pin); }

#if defined(CONFIG_IDF_TARGET_ESP32S3) && CONFIG_IDF_TARGET_ESP32S3
constexpr bool IsOutputCapablePin(int pin) { return IsOutputCapablePinS3(pin); }
constexpr bool IsInputCapablePin(int pin) { return IsInputCapablePinS3(pin); }
#else
constexpr bool IsOutputCapablePin(int pin) { return IsOutputCapablePinClassic(pin); }
constexpr bool IsInputCapablePin(int pin) { return IsInputCapablePinClassic(pin); }
#endif

// ── Werte setzen und lesen ───────────────────────────────────────────────────────────────

enum class FieldKind { kString, kSecret, kInt, kBool };

// Ein Konfigurationsfeld — die eine Stelle, an der Protokollschluessel, NVS-Schluessel und
// Zugriff zusammenkommen. Ein Feld an nur einer Stelle nachzutragen ist damit nicht moeglich.
//
// **`nvs_key` ist nicht aus Bequemlichkeit kurz.** NVS erlaubt hoechstens 15 Zeichen je
// Schluessel; ein laengerer wird von `Preferences` stillschweigend abgeschnitten oder
// abgelehnt, je nach Kern-Version — und zwei Felder, die auf denselben Stumpf fallen,
// ueberschreiben sich gegenseitig. Der native Test prueft Laenge und Eindeutigkeit.
struct ConfigField {
  const char* key;
  const char* nvs_key;
  FieldKind kind;
  std::string (*get)(const NodeConfig&);
  bool (*set)(NodeConfig&, const std::string& value, std::string* error);
};

// Alle flachen Felder. Die Aktor-Kanaele stehen nicht darin — sie sind indiziert und werden
// ueber `SetIndexedField` / `GetIndexedField` angesprochen.
const std::vector<ConfigField>& ConfigFields();

// Findet ein Feld ueber seinen Protokollschluessel; nullptr, wenn es das nicht gibt.
const ConfigField* FindConfigField(const std::string& key);

// Setzt einen Wert ueber seinen Protokollschluessel — flach oder indiziert
// (`actuator.0.pin`). `false` mit gefuellter `error`-Meldung, wenn der Schluessel unbekannt
// oder der Wert unbrauchbar ist. **Nichts wird halb gesetzt:** schlaegt die Pruefung fehl,
// bleibt die Konfiguration unveraendert.
bool SetConfigValue(NodeConfig& config, const std::string& key, const std::string& value,
                    std::string* error);

// Liest einen Wert. Bei `kSecret` kommt nicht der Wert zurueck, sondern `<gesetzt>` bzw.
// `<leer>`: das Zurueckschreiben laesst sich damit pruefen, ohne dass ein Passwort ueber die
// serielle Leitung zurueckwandert (Spec §58).
bool GetConfigValue(const NodeConfig& config, const std::string& key, std::string* out,
                    std::string* error);

// Alle Schluessel mit ihren Werten, in stabiler Reihenfolge — flache Felder zuerst, danach
// die vorhandenen Aktor-Kanaele. Geheimnisse maskiert wie bei GetConfigValue.
std::vector<std::pair<std::string, std::string>> DumpConfig(const NodeConfig& config);

// ── Pruefungen ueber mehrere Felder ──────────────────────────────────────────────────────

// Harte Widersprueche: doppelte device_id, zwei Kanaele auf demselben ledc-Kanal, ein
// aktivierter Analogsensor an einem ADC2-Pin. Leer heisst brauchbar.
std::vector<std::string> ValidateConfig(const NodeConfig& config);

// Was fehlt, um ueberhaupt in Betrieb zu gehen — in Klartext, fuer die serielle Ausgabe.
// **Das ist kein Fehler, sondern eine Auskunft** (WP-166a.4, Haltung aus WP-160a): der Node
// laeuft trotzdem los und sagt, woran es liegt. Ein stummes Board ist von einem defekten
// nicht zu unterscheiden.
std::vector<std::string> MissingConfig(const NodeConfig& config);

// Dekodiert 130 Hex-Zeichen in die 65 Byte des Signierschluessels. `false` mit Meldung, wenn
// Laenge, Zeichen oder das fuehrende 0x04 nicht stimmen.
bool ParseFirmwarePublicKey(const std::string& hex, std::uint8_t* out, std::string* error);

// Hex-Darstellung des Schluessels (Kleinbuchstaben), leer wenn keiner gesetzt ist.
std::string FirmwarePublicKeyHex(const NodeConfig& config);

}  // namespace motherplant
