// Nativer Test der Node-Konfiguration (WP-166a, ADR-0014).
//
// Geprueft wird vor allem, was **stillschweigend** falsch laufen wuerde: ein Analogsensor an
// ADC2, ein Relais an einem reinen Eingang, ein doppelt vergebener ledc-Kanal, ein
// abgeschnittener NVS-Schluessel. Jeder dieser Faelle sieht an echter Hardware nach defekter
// Hardware aus.
#include "core/node_config.h"
#include "test_framework.h"

#include <set>
#include <string>

using motherplant::ActuatorChannelConfig;
using motherplant::ConfigFields;
using motherplant::DumpConfig;
using motherplant::FieldKind;
using motherplant::FirmwarePublicKeyHex;
using motherplant::GetConfigValue;
using motherplant::IsAdc1Pin;
using motherplant::IsAdc1PinS3;
using motherplant::IsInputCapablePinS3;
using motherplant::IsOutputCapablePin;
using motherplant::IsOutputCapablePinS3;
using motherplant::kFirmwarePublicKeySize;
using motherplant::kMaxActuatorChannels;
using motherplant::MissingConfig;
using motherplant::NodeConfig;
using motherplant::ParseFirmwarePublicKey;
using motherplant::SetConfigValue;
using motherplant::ValidateConfig;

namespace {

bool Set(NodeConfig& config, const std::string& key, const std::string& value) {
  std::string fehler;
  return SetConfigValue(config, key, value, &fehler);
}

std::string Get(const NodeConfig& config, const std::string& key) {
  std::string wert;
  std::string fehler;
  if (!GetConfigValue(config, key, &wert, &fehler)) return "<unbekannt>";
  return wert;
}

// Ein Node, der laufen wuerde — Ausgangspunkt fuer die Tests, die eine Sache kaputtmachen.
NodeConfig VollstaendigerNode() {
  NodeConfig config;
  GM_CHECK(Set(config, "node.id", "node-zelt-a"));
  GM_CHECK(Set(config, "node.grow", "001"));
  GM_CHECK(Set(config, "node.source", "canopy"));
  GM_CHECK(Set(config, "wifi.ssid", "grow-2g"));
  GM_CHECK(Set(config, "wifi.password", "geheim-genug"));
  GM_CHECK(Set(config, "mqtt.host", "192.168.1.50"));
  GM_CHECK(Set(config, "sensor.dht.enabled", "1"));
  GM_CHECK(Set(config, "ota.public_key", std::string("04") + std::string(128, 'a')));
  return config;
}

void EinAnalogsensorAufAdc2WirdAbgewiesen() {
  // **WP-166a.1a.** GPIO26 liegt am Grove-Stecker des Atom Lite direkt neben GPIO32 — genau
  // die Verwechslung, die am Schreibtisch funktioniert und im Betrieb schweigt.
  NodeConfig config;
  std::string fehler;
  GM_CHECK(!SetConfigValue(config, "sensor.soil.pin", "26", &fehler));
  GM_CHECK(fehler.find("ADC2") != std::string::npos);
  GM_CHECK(fehler.find("GPIO32") != std::string::npos);
  // Und der Wert bleibt unveraendert — nichts wird halb gesetzt.
  GM_CHECK(Get(config, "sensor.soil.pin") == "34");

  GM_CHECK(Set(config, "sensor.soil.pin", "32"));
  GM_CHECK(Set(config, "sensor.soil.pin", "39"));
  GM_CHECK(!Set(config, "sensor.soil.pin", "4"));
  GM_CHECK(!Set(config, "sensor.soil.pin", "25"));
  GM_CHECK(IsAdc1Pin(32) && IsAdc1Pin(39));
  GM_CHECK(!IsAdc1Pin(31) && !IsAdc1Pin(40));
}

void EinschaltenAnEinemAdc2PinGehtAuchNicht() {
  // Der Umweg: erst einschalten, dann den Pin setzen — die Pruefung muss beide Reihenfolgen
  // abfangen, sonst ist sie nur eine Empfehlung.
  NodeConfig config;
  config.soil_pin = 26;  // wie es aus einem alten NVS-Stand kommen koennte
  std::string fehler;
  GM_CHECK(!SetConfigValue(config, "sensor.soil.enabled", "1", &fehler));
  GM_CHECK(fehler.find("ADC1") != std::string::npos);
  GM_CHECK(!config.soil_enabled);
}

void EinRelaisAufEinemReinenEingangWirdAbgewiesen() {
  // Gegenstueck zur ADC2-Falle: GPIO34–39 koennen nicht ausgeben, ein Relais daran schaltet
  // nie — und das sieht aus wie ein defektes Relais.
  NodeConfig config;
  std::string fehler;
  GM_CHECK(!SetConfigValue(config, "actuator.0.pin", "34", &fehler));
  GM_CHECK(fehler.find("Eing") != std::string::npos);
  GM_CHECK(!Set(config, "actuator.0.pin", "7"));  // SPI-Flash
  GM_CHECK(Set(config, "actuator.0.pin", "16"));
  GM_CHECK(IsOutputCapablePin(16) && !IsOutputCapablePin(34) && !IsOutputCapablePin(9));
}

// ── ESP32-S3-Pin-Tabelle (WP-207) ────────────────────────────────────────────────────
//
// `IsAdc1Pin`/`IsOutputCapablePin`/`IsInputCapablePin` waehlen ueber `CONFIG_IDF_TARGET_ESP32S3`
// zwischen den Klassik- und den S3-Tabellen — der native Test uebersetzt nie fuer S3 und
// wuerde die S3-Haelfte darum nie ausfuehren, riefe er nur die ausgewaehlten Namen auf. Die
// `…S3`-Funktionen bleiben deshalb unter eigenem Namen direkt erreichbar.
void DieAdc1S3PinsSindAndereAlsBeimKlassischenEsp32() {
  // ESP32-S3: ADC1 liegt auf GPIO1-10, nicht auf GPIO32-39 wie beim klassischen ESP32.
  GM_CHECK(IsAdc1PinS3(1) && IsAdc1PinS3(10));
  GM_CHECK(!IsAdc1PinS3(0) && !IsAdc1PinS3(11));
  // GPIO11-20 ist dort ADC2 (WLAN-Falle) — auf ADC1 der Klassik-Tabelle waeren sie es nicht.
  GM_CHECK(!IsAdc1PinS3(11) && !IsAdc1PinS3(20));
  GM_CHECK(!IsAdc1PinS3(32) && !IsAdc1PinS3(39));
}

void DerFlashUndDasNativeUsbSindAufDemS3Gesperrt() {
  // GPIO26-32: eingebauter SPI-Flash. GPIO19/20: D-/D+ des nativen USB (ARDUINO_USB_MODE=1
  // im Board-Profil m5stack-atoms3.json) — beide Bereiche duerfen weder Ein- noch Ausgang
  // sein, sonst sieht ein beschriebenes Board aus wie ein defektes (dieselbe Fehlerklasse
  // wie GPIO16/17 beim Atom Lite).
  for (int pin = 26; pin <= 32; ++pin) {
    GM_CHECK(!IsOutputCapablePinS3(pin));
    GM_CHECK(!IsInputCapablePinS3(pin));
  }
  GM_CHECK(!IsOutputCapablePinS3(19) && !IsOutputCapablePinS3(20));
  GM_CHECK(!IsInputCapablePinS3(19) && !IsInputCapablePinS3(20));
  // GPIO22-25 existieren auf diesem Chip nicht.
  for (int pin = 22; pin <= 25; ++pin) {
    GM_CHECK(!IsOutputCapablePinS3(pin));
    GM_CHECK(!IsInputCapablePinS3(pin));
  }
  // Der Grove-Stecker des AtomS3 Lite: G1/G2 — beide brauchbar.
  GM_CHECK(IsOutputCapablePinS3(1) && IsInputCapablePinS3(1));
  GM_CHECK(IsOutputCapablePinS3(2) && IsInputCapablePinS3(2));
  // Anders als beim klassischen ESP32 gibt es keine reinen Eingangspins mehr: GPIO38 ist
  // ausgabefaehig, obwohl es beim klassischen ESP32 (GPIO34-39) keins waere.
  GM_CHECK(IsOutputCapablePinS3(38));
}

void NullAktorkanaeleSindGueltig() {
  // **WP-166a.5.** Ein reiner Sensor-Node (Atom Lite am Grove-Stecker) hat keine Aktoren; das
  // war mit dem festen Array zur Bauzeit nicht vorgesehen.
  NodeConfig config = VollstaendigerNode();
  GM_CHECK(config.actuator_count == 0);
  GM_CHECK(ValidateConfig(config).empty());
  GM_CHECK(Set(config, "actuator.count", "0"));
  GM_CHECK(config.actuator_count == 0);
}

void EinBeschriebenerKanalZaehltMit() {
  // Sonst muesste actuator.count vor den Kanaelen gesetzt werden, und ein vergessenes count
  // liesse den gerade eingetragenen Kanal wirkungslos — ohne Fehlermeldung.
  NodeConfig config;
  GM_CHECK(Set(config, "actuator.0.id", "exhaust-main"));
  GM_CHECK(config.actuator_count == 1);
  GM_CHECK(Set(config, "actuator.2.id", "light-main"));
  GM_CHECK(config.actuator_count == 3);
}

void DasHeruntersetzenLeertDieKanaele() {
  NodeConfig config;
  GM_CHECK(Set(config, "actuator.1.id", "light-main"));
  GM_CHECK(Set(config, "actuator.count", "1"));
  GM_CHECK(config.actuators[1].device_id.empty());
  // Wieder herauf: kein Rest des vorigen Nodes.
  GM_CHECK(Set(config, "actuator.count", "2"));
  GM_CHECK(config.actuators[1].device_id.empty());
}

void MehrKanaeleAlsErlaubtWerdenAbgewiesen() {
  NodeConfig config;
  GM_CHECK(!Set(config, "actuator.count", std::to_string(kMaxActuatorChannels + 1)));
  GM_CHECK(!Set(config, "actuator." + std::to_string(kMaxActuatorChannels) + ".id", "x"));
}

void WidersprueheWerdenGefunden() {
  NodeConfig config = VollstaendigerNode();
  GM_CHECK(Set(config, "actuator.0.id", "exhaust-main"));
  GM_CHECK(Set(config, "actuator.0.kind", "pwm"));
  GM_CHECK(Set(config, "actuator.0.pin", "16"));
  GM_CHECK(Set(config, "actuator.0.ledc", "0"));
  GM_CHECK(Set(config, "actuator.0.roles", "exhaust"));
  GM_CHECK(ValidateConfig(config).empty());

  // Zwei Kanaele auf demselben ledc-Kanal teilen sich einen Tastgrad — das Geraet springt
  // scheinbar von selbst um.
  GM_CHECK(Set(config, "actuator.1.id", "circulation-main"));
  GM_CHECK(Set(config, "actuator.1.kind", "pwm"));
  GM_CHECK(Set(config, "actuator.1.pin", "17"));
  GM_CHECK(Set(config, "actuator.1.ledc", "0"));
  GM_CHECK(!ValidateConfig(config).empty());
  GM_CHECK(Set(config, "actuator.1.ledc", "1"));
  GM_CHECK(ValidateConfig(config).empty());

  // Dieselbe device_id zweimal: beide Kanaele hoeren auf dasselbe .../set.
  GM_CHECK(Set(config, "actuator.1.id", "exhaust-main"));
  GM_CHECK(!ValidateConfig(config).empty());
  GM_CHECK(Set(config, "actuator.1.id", "circulation-main"));

  // PWM ohne ledc-Kanal.
  GM_CHECK(Set(config, "actuator.1.ledc", "-1"));
  GM_CHECK(!ValidateConfig(config).empty());
}

void EineUnbekannteRolleWirdAbgewiesen() {
  // Ein Kanal ohne erkannte Rolle bleibt im Fail-Safe unangetastet (Spec §36) — ein Tippfehler
  // wuerde also genau die Abluft aus dem Rueckfall nehmen, lautlos.
  NodeConfig config;
  GM_CHECK(!Set(config, "actuator.0.roles", "exhaus"));
  GM_CHECK(Set(config, "actuator.0.roles", "exhaust,light"));
  GM_CHECK(config.actuators[0].is_exhaust_role);
  GM_CHECK(config.actuators[0].is_light_role);
  GM_CHECK(!config.actuators[0].is_circulation_role);
  GM_CHECK(Get(config, "actuator.0.roles") == "exhaust,light");
  // '-' ist die ausdrueckliche Form fuer „keine Rolle".
  GM_CHECK(Set(config, "actuator.0.roles", "-"));
  GM_CHECK(!config.actuators[0].is_exhaust_role);
  GM_CHECK(Get(config, "actuator.0.roles") == "-");
}

void DieWaegezelleHaengtNichtAmAdc() {
  // **Der HX711 bringt seinen eigenen Wandler mit.** DOUT ist ein gewoehnlicher
  // Digitaleingang und darf deshalb auch auf GPIO34–39 liegen — die ADC1-Regel des
  // Feuchtesensors gilt hier nicht, und sie hier anzuwenden haette einen gueltigen Aufbau
  // abgewiesen.
  NodeConfig config;
  GM_CHECK(Set(config, "sensor.weight.dout", "34"));
  GM_CHECK(Set(config, "sensor.weight.dout", "26"));
  GM_CHECK(!Set(config, "sensor.weight.dout", "7"));  // SPI-Flash
}

void DerTaktMussAusgebenKoennen() {
  // GPIO34–39 sind reine Eingaenge; der Takt kaeme dort nie am HX711 an, und der liefert
  // dann dauerhaft einen Anschlagwert — was wie eine defekte Zelle aussieht.
  NodeConfig config;
  std::string fehler;
  GM_CHECK(!SetConfigValue(config, "sensor.weight.sck", "34", &fehler));
  GM_CHECK(fehler.find("Eing") != std::string::npos);
  GM_CHECK(Set(config, "sensor.weight.sck", "26"));
}

void ZweiPinsFuerDenHx711() {
  NodeConfig config;
  GM_CHECK(Set(config, "sensor.weight.dout", "32"));
  GM_CHECK(Set(config, "sensor.weight.sck", "32"));
  std::string fehler;
  GM_CHECK(!SetConfigValue(config, "sensor.weight.enabled", "1", &fehler));
  GM_CHECK(fehler.find("zwei") != std::string::npos);
  GM_CHECK(Set(config, "sensor.weight.sck", "26"));
  GM_CHECK(Set(config, "sensor.weight.enabled", "1"));
}

void EinDoppeltBelegterPinFaelltAuf() {
  // Zwei Sensoren auf demselben Pin messen beide Unsinn, und keiner meldet einen Fehler.
  NodeConfig config = VollstaendigerNode();
  GM_CHECK(Set(config, "sensor.weight.dout", "32"));
  GM_CHECK(Set(config, "sensor.weight.sck", "26"));
  GM_CHECK(Set(config, "sensor.weight.enabled", "1"));
  GM_CHECK(Set(config, "sensor.dht.pin", "32"));
  GM_CHECK(!ValidateConfig(config).empty());
  GM_CHECK(Set(config, "sensor.dht.pin", "4"));
  GM_CHECK(ValidateConfig(config).empty());
}

void DasBekannteGewichtKommtSoZurueckWieEsHineinging() {
  // `std::to_string(double)` haengt sechs Nullen an; wer „2.5" setzt und „2.500000" liest,
  // glaubt beim naechsten Blick, es sei etwas passiert.
  NodeConfig config;
  GM_CHECK(Set(config, "sensor.weight.known_kg", "2.5"));
  GM_CHECK(Get(config, "sensor.weight.known_kg") == "2.5");
  GM_CHECK(Set(config, "sensor.weight.known_kg", "10"));
  GM_CHECK(Get(config, "sensor.weight.known_kg") == "10");
  GM_CHECK(!Set(config, "sensor.weight.known_kg", "zehn"));
  GM_CHECK(!Set(config, "sensor.weight.known_kg", "5000"));
}

void EineUntarierteWaageGiltAlsUnvollstaendig() {
  NodeConfig config = VollstaendigerNode();
  GM_CHECK(Set(config, "sensor.weight.enabled", "1"));
  GM_CHECK(!MissingConfig(config).empty());
  GM_CHECK(Set(config, "sensor.weight.raw_zero", "120000"));
  GM_CHECK(Set(config, "sensor.weight.raw_known", "320000"));
  GM_CHECK(Set(config, "sensor.weight.known_kg", "10"));
  GM_CHECK(MissingConfig(config).empty());
}

void EineWaageAlleinIstAuchEinSensor() {
  // Ein reiner Waage-Knoten meldet nicht „kein Sensor aktiviert".
  NodeConfig config = VollstaendigerNode();
  GM_CHECK(Set(config, "sensor.dht.enabled", "0"));
  GM_CHECK(!MissingConfig(config).empty());
  GM_CHECK(Set(config, "sensor.weight.enabled", "1"));
  GM_CHECK(Set(config, "sensor.weight.raw_zero", "120000"));
  GM_CHECK(Set(config, "sensor.weight.raw_known", "320000"));
  GM_CHECK(Set(config, "sensor.weight.known_kg", "10"));
  GM_CHECK(MissingConfig(config).empty());
}

void DerSignierschluesselWirdGeprueft() {
  // **WP-166a.2.** Ohne diesen Wert nimmt der Node kein OTA-Update dieser Anlage an — und das
  // faellt erst Monate spaeter auf.
  std::uint8_t schluessel[kFirmwarePublicKeySize] = {};
  std::string fehler;
  GM_CHECK(!ParseFirmwarePublicKey("", schluessel, &fehler));
  GM_CHECK(!ParseFirmwarePublicKey(std::string(130, 'z'), schluessel, &fehler));
  GM_CHECK(!ParseFirmwarePublicKey(std::string(129, 'a'), schluessel, &fehler));
  // Ein komprimierter Punkt (0x02) — mbedtls wuerde ihn ablehnen, aber erst beim ersten
  // OTA-Versuch.
  GM_CHECK(!ParseFirmwarePublicKey("02" + std::string(128, 'a'), schluessel, &fehler));
  GM_CHECK(ParseFirmwarePublicKey("04" + std::string(128, 'A'), schluessel, &fehler));
  GM_CHECK_EQ(static_cast<int>(schluessel[0]), 4);
  GM_CHECK_EQ(static_cast<int>(schluessel[1]), 0xAA);

  NodeConfig config;
  GM_CHECK(!config.firmware_public_key_set);
  GM_CHECK(FirmwarePublicKeyHex(config).empty());
  GM_CHECK(Set(config, "ota.public_key", "04" + std::string(128, 'A')));
  GM_CHECK(config.firmware_public_key_set);
  // Hex kommt in Kleinbuchstaben zurueck, der Inhalt ist derselbe.
  GM_CHECK(FirmwarePublicKeyHex(config) == "04" + std::string(128, 'a'));
  GM_CHECK(Set(config, "ota.public_key", ""));
  GM_CHECK(!config.firmware_public_key_set);
}

void EinNodeOhneKonfigurationSagtWasIhmFehlt() {
  // **WP-166a.4**, Haltung aus WP-160a: kein stummes Board.
  NodeConfig leer;
  const auto fehlt = MissingConfig(leer);
  GM_CHECK(fehlt.size() >= 6);
  bool nennt_schluessel = false;
  for (const std::string& eintrag : fehlt) {
    if (eintrag.find("ota.public_key") != std::string::npos) nennt_schluessel = true;
  }
  GM_CHECK(nennt_schluessel);
  // Und ein vollstaendiger Node meldet nichts.
  GM_CHECK(MissingConfig(VollstaendigerNode()).empty());
}

void EinUnkalibrierterFeuchtesensorGiltAlsUnvollstaendig() {
  NodeConfig config = VollstaendigerNode();
  GM_CHECK(Set(config, "sensor.soil.pin", "34"));
  GM_CHECK(Set(config, "sensor.soil.enabled", "1"));
  GM_CHECK(!MissingConfig(config).empty());  // raw_dry == raw_wet
  GM_CHECK(Set(config, "sensor.soil.raw_dry", "3000"));
  GM_CHECK(Set(config, "sensor.soil.raw_wet", "1300"));
  GM_CHECK(MissingConfig(config).empty());
}

void DieCaPasstInEineZeile() {
  // Ein PEM hat Zeilenumbrueche, ein Zeilenprotokoll kennt keine. Ohne Ersatzschreibweise
  // waere die CA der einzige Wert, der sich seriell nicht setzen liesse — und TLS bliebe an
  // den Entwicklerweg gebunden.
  NodeConfig config;
  const std::string eine_zeile =
      "-----BEGIN CERTIFICATE-----\\nMIIB\\n-----END CERTIFICATE-----\\n";
  GM_CHECK(Set(config, "mqtt.ca", eine_zeile));
  GM_CHECK(config.mqtt_ca_cert.find('\n') != std::string::npos);
  GM_CHECK(config.mqtt_ca_cert.find("\\n") == std::string::npos);
  // Und zurueck kommt wieder die eine Zeile.
  GM_CHECK(Get(config, "mqtt.ca") == eine_zeile);
  GM_CHECK(!Set(config, "mqtt.ca", "kein zertifikat"));
}

void GeheimnisseKommenNichtZurueck() {
  // Spec §58: der Wert laesst sich pruefen, ohne dass er ueber die Leitung zurueckwandert.
  NodeConfig config;
  GM_CHECK(Get(config, "wifi.password") == "<leer>");
  GM_CHECK(Set(config, "wifi.password", "geheim-genug"));
  GM_CHECK(Get(config, "wifi.password") == "<gesetzt>");
  for (const auto& [schluessel, wert] : DumpConfig(config)) {
    if (schluessel == "wifi.password") GM_CHECK(wert == "<gesetzt>");
  }
}

void KennungenBleibenTopicTauglich() {
  // Eine node.id mit '/' baut stillschweigend eine zusaetzliche Topic-Ebene, und der Node
  // abonniert Topics, die niemand bedient (docs/MQTT.md).
  NodeConfig config;
  GM_CHECK(!Set(config, "node.id", "zelt/a"));
  GM_CHECK(!Set(config, "node.id", "zelt a"));
  GM_CHECK(!Set(config, "node.id", "#"));
  GM_CHECK(!Set(config, "node.id", ""));
  GM_CHECK(Set(config, "node.id", "node-zelt-a"));
}

void UnbrauchbareWerteWerdenAbgewiesen() {
  NodeConfig config;
  GM_CHECK(!Set(config, "mqtt.port", "0"));
  GM_CHECK(!Set(config, "mqtt.port", "65536"));
  GM_CHECK(!Set(config, "mqtt.port", "1883x"));
  GM_CHECK(Set(config, "mqtt.port", "8883"));
  GM_CHECK(!Set(config, "mqtt.tls", "ja"));
  GM_CHECK(Set(config, "mqtt.tls", "true"));
  GM_CHECK(!Set(config, "wifi.password", "kurz"));
  GM_CHECK(Set(config, "wifi.password", ""));  // offenes Netz
  GM_CHECK(!Set(config, "mqtt.ca", "irgendwas"));
  GM_CHECK(!Set(config, "gibtsnicht", "1"));
  GM_CHECK(!Set(config, "interval.measurement_ms", "10"));
}

void DieNvsSchluesselPassenInsNvs() {
  // **NVS erlaubt hoechstens 15 Zeichen je Schluessel.** Ein laengerer wird abgeschnitten oder
  // abgelehnt, je nach Kern-Version — und zwei Felder auf demselben Stumpf ueberschreiben sich
  // gegenseitig. Das faellt sonst erst am Geraet auf, als „der Wert bleibt nicht stehen".
  std::set<std::string> gesehen_key;
  std::set<std::string> gesehen_nvs;
  for (const auto& feld : ConfigFields()) {
    const std::string nvs = feld.nvs_key;
    GM_CHECK(!nvs.empty());
    GM_CHECK(nvs.size() <= 15);
    GM_CHECK(gesehen_nvs.insert(nvs).second);
    GM_CHECK(gesehen_key.insert(feld.key).second);
    // Jedes Feld muss lesbar sein — ein get, das den falschen Wert liefert, faellt bei den
    // Feldtests auf, ein fehlendes hier.
    NodeConfig config;
    GM_CHECK(feld.get(config).size() < 4096);
    (void)FieldKind::kString;
  }
  // Auch die Aktor-Schluessel muessen ins NVS passen: "a7.roles" ist der laengste.
  for (std::size_t i = 0; i < kMaxActuatorChannels; ++i) {
    const std::string nvs = "a" + std::to_string(i) + ".roles";
    GM_CHECK(nvs.size() <= 15);
  }
}

// ── SHT3x am I2C-Bus (WP-220) ─────────────────────────────────────────────────────────

void EinSht3xIstEinSensorUndReichtAllein() {
  NodeConfig config;
  GM_CHECK(Set(config, "node.id", "node-klima-a"));
  GM_CHECK(Set(config, "node.grow", "001"));
  GM_CHECK(Set(config, "node.source", "canopy"));
  GM_CHECK(Set(config, "wifi.ssid", "grow-2g"));
  GM_CHECK(Set(config, "mqtt.host", "192.168.1.50"));
  GM_CHECK(Set(config, "ota.public_key", std::string("04") + std::string(128, 'a')));
  GM_CHECK(Set(config, "sensor.sht.enabled", "1"));

  // **Der Punkt des Tests:** vorher zaehlten nur DHT, Substratfeuchte und Waage als
  // Sensor. Ein Node mit einer ENV-III-Einheit haette „kein Sensor aktiviert" gemeldet,
  // obwohl er messen kann.
  for (const std::string& eintrag : MissingConfig(config)) {
    GM_CHECK(eintrag.find("kein Sensor") == std::string::npos);
  }
  GM_CHECK(ValidateConfig(config).empty());
}

void DieVorgabeIstDerGroveSteckerDesAtom() {
  const NodeConfig config;
  GM_CHECK(Get(config, "sensor.sht.enabled") == "0");
  GM_CHECK(Get(config, "sensor.sht.sda") == "26");
  GM_CHECK(Get(config, "sensor.sht.scl") == "32");
}

void EineI2cLeitungMussAusgebenKoennen() {
  NodeConfig config;
  // GPIO35 ist ein reiner Eingang. I2C ist Open Drain: der Bus kaeme nie zustande, und
  // das saehe aus wie ein nicht angeschlossener Sensor.
  GM_CHECK(!Set(config, "sensor.sht.sda", "35"));
  GM_CHECK(!Set(config, "sensor.sht.scl", "39"));
  GM_CHECK(Set(config, "sensor.sht.sda", "26"));
}

void ZweiLeitungenFuerDenBus() {
  NodeConfig config;
  GM_CHECK(!Set(config, "sensor.sht.sda", "32"));  // gleich SCL
  GM_CHECK(Set(config, "sensor.sht.scl", "25"));
  GM_CHECK(!Set(config, "sensor.sht.sda", "25"));
}

void DerBusUndDieWaageStreitenUmDenGroveStecker() {
  NodeConfig config;
  GM_CHECK(Set(config, "sensor.sht.enabled", "1"));
  GM_CHECK(Set(config, "sensor.weight.enabled", "1"));
  // Vorgaben: SHT auf 26/32, Waage auf DOUT 32 / SCK 26 — dieselben zwei Pins.
  bool nennt_doppelbelegung = false;
  for (const std::string& eintrag : ValidateConfig(config)) {
    if (eintrag.find("doppelt belegt") != std::string::npos) nennt_doppelbelegung = true;
  }
  GM_CHECK(nennt_doppelbelegung);
}

void ZweiKlimasensorenGleichzeitigSindEinWiderspruch() {
  NodeConfig config;
  GM_CHECK(Set(config, "sensor.sht.enabled", "1"));
  GM_CHECK(Set(config, "sensor.dht.enabled", "1"));
  bool nennt_beide = false;
  for (const std::string& eintrag : ValidateConfig(config)) {
    if (eintrag.find("DHT22 und SHT3x") != std::string::npos) nennt_beide = true;
  }
  GM_CHECK(nennt_beide);
}

// ── MLX90640 am I2C-Bus (WP-248) ──────────────────────────────────────────────────────

void DieVorgabeIstDerGroveSteckerDesAtomS3() {
  const NodeConfig config;
  GM_CHECK(Get(config, "sensor.thermal.enabled") == "0");
  GM_CHECK(Get(config, "sensor.thermal.sda") == "1");
  GM_CHECK(Get(config, "sensor.thermal.scl") == "2");
  GM_CHECK(Get(config, "sensor.thermal.interval_ms") == "60000");
}

void DieThermalLeitungMussAusgebenKoennen() {
  NodeConfig config;
  // GPIO35 ist beim klassischen ESP32 ein reiner Eingang — die S3-Tabelle gilt hier nicht
  // (der native Test uebersetzt nie fuer S3), aber die Pruefung selbst ist chip-uebergreifend
  // dieselbe Funktion (`IsOutputCapablePin`).
  GM_CHECK(!Set(config, "sensor.thermal.sda", "35"));
  GM_CHECK(Set(config, "sensor.thermal.sda", "4"));
}

void ZweiLeitungenFuerDenThermalBus() {
  NodeConfig config;
  GM_CHECK(!Set(config, "sensor.thermal.sda", "2"));  // gleich SCL-Vorgabe
  GM_CHECK(Set(config, "sensor.thermal.scl", "5"));
  GM_CHECK(!Set(config, "sensor.thermal.sda", "5"));
}

void ShtUndThermalMuessenDenselbenBusTeilen() {
  // **Kein GPIO-Konflikt wie bei SHT3x/Waage** — I2C traegt mehrere Geraete auf einem
  // Draht. Ein Fehler ist es erst, wenn beide Sensoren *unterschiedliche* Pins fuer
  // denselben physischen Bus angeben (`ApplyConfigToHardware()` kann `Wire.begin()` nur
  // einmal aufrufen).
  NodeConfig config;
  GM_CHECK(Set(config, "sensor.sht.enabled", "1"));    // Vorgabe: GPIO26/32
  GM_CHECK(Set(config, "sensor.thermal.enabled", "1"));  // Vorgabe: GPIO1/2 — andere Pins
  bool nennt_verschiedene_pins = false;
  for (const std::string& eintrag : ValidateConfig(config)) {
    if (eintrag.find("physisch ist es aber derselbe I2C-Bus") != std::string::npos) {
      nennt_verschiedene_pins = true;
    }
  }
  GM_CHECK(nennt_verschiedene_pins);

  // Dieselben Pins gesetzt: der Widerspruch verschwindet.
  GM_CHECK(Set(config, "sensor.thermal.sda", "26"));
  GM_CHECK(Set(config, "sensor.thermal.scl", "32"));
  for (const std::string& eintrag : ValidateConfig(config)) {
    GM_CHECK(eintrag.find("physisch ist es aber derselbe I2C-Bus") == std::string::npos);
  }
}

void DieThermalkameraZaehltAlsSensor() {
  NodeConfig config = VollstaendigerNode();
  GM_CHECK(Set(config, "sensor.dht.enabled", "0"));  // sonst zaehlt der DHT schon
  GM_CHECK(Set(config, "sensor.thermal.enabled", "1"));
  for (const std::string& eintrag : MissingConfig(config)) {
    GM_CHECK(eintrag.find("kein Sensor") == std::string::npos);
  }
}

void EinZuKurzerThermalTaktWirdAbgewiesen() {
  NodeConfig config;
  // Unter 5000 ms: schneller ist am Sensor selbst nicht sinnvoll und wuerde die
  // Backend-Drossel sofort reissen.
  GM_CHECK(!Set(config, "sensor.thermal.interval_ms", "1000"));
  GM_CHECK(Set(config, "sensor.thermal.interval_ms", "30000"));
}

// ── M5Stack NCIR (MLX90614) am I2C-Bus (WP-240c) ────────────────────────────────────────

void DieVorgabeDesNcirIstDerGroveSteckerDesAtom() {
  const NodeConfig config;
  GM_CHECK(Get(config, "sensor.ncir.enabled") == "0");
  GM_CHECK(Get(config, "sensor.ncir.sda") == "26");
  GM_CHECK(Get(config, "sensor.ncir.scl") == "32");
}

void DasNcirIstEinSensorUndReichtAllein() {
  NodeConfig config = VollstaendigerNode();
  GM_CHECK(Set(config, "sensor.dht.enabled", "0"));  // sonst zaehlt der DHT schon
  GM_CHECK(Set(config, "sensor.ncir.enabled", "1"));
  for (const std::string& eintrag : MissingConfig(config)) {
    GM_CHECK(eintrag.find("kein Sensor") == std::string::npos);
  }
  GM_CHECK(ValidateConfig(config).empty());
}

void DieNcirLeitungMussAusgebenKoennen() {
  NodeConfig config;
  GM_CHECK(!Set(config, "sensor.ncir.sda", "35"));
  GM_CHECK(!Set(config, "sensor.ncir.scl", "39"));
  GM_CHECK(Set(config, "sensor.ncir.sda", "26"));
}

void ZweiLeitungenFuerDenNcirBus() {
  NodeConfig config;
  GM_CHECK(!Set(config, "sensor.ncir.sda", "32"));  // gleich SCL-Vorgabe
  GM_CHECK(Set(config, "sensor.ncir.scl", "25"));
  GM_CHECK(!Set(config, "sensor.ncir.sda", "25"));
}

void ShtUndNcirMuessenDenselbenBusTeilen() {
  // **Kein GPIO-Konflikt wie bei SHT3x/Waage** — I2C traegt mehrere Geraete auf einem
  // Draht, solange sich die Busadressen unterscheiden (0x44 gegenueber 0x5A). Ein Fehler
  // ist es erst, wenn beide Sensoren *unterschiedliche* Pins fuer denselben physischen
  // Bus angeben (`ApplyConfigToHardware()` kann `Wire.begin()` nur einmal aufrufen).
  NodeConfig config;
  GM_CHECK(Set(config, "sensor.sht.enabled", "1"));   // Vorgabe: GPIO26/32
  GM_CHECK(Set(config, "sensor.thermal.sda", "26"));  // Thermal auf dieselben Pins, sonst
  GM_CHECK(Set(config, "sensor.thermal.scl", "32"));  // meldet sie selbst schon einen Konflikt
  GM_CHECK(Set(config, "sensor.ncir.enabled", "1"));  // Vorgabe: GPIO26/32 — dieselben Pins
  GM_CHECK(ValidateConfig(config).empty());

  GM_CHECK(Set(config, "sensor.ncir.sda", "4"));
  GM_CHECK(Set(config, "sensor.ncir.scl", "5"));
  bool nennt_verschiedene_pins = false;
  for (const std::string& eintrag : ValidateConfig(config)) {
    if (eintrag.find("physisch ist es aber derselbe I2C-Bus") != std::string::npos) {
      nennt_verschiedene_pins = true;
    }
  }
  GM_CHECK(nennt_verschiedene_pins);
}

void DerBusUndDieWaageStreitenUmDenGroveSteckerAuchBeimNcir() {
  NodeConfig config;
  GM_CHECK(Set(config, "sensor.ncir.enabled", "1"));
  GM_CHECK(Set(config, "sensor.weight.enabled", "1"));
  // Vorgaben: NCIR auf 26/32, Waage auf DOUT 32 / SCK 26 — dieselben zwei Pins.
  bool nennt_doppelbelegung = false;
  for (const std::string& eintrag : ValidateConfig(config)) {
    if (eintrag.find("doppelt belegt") != std::string::npos) nennt_doppelbelegung = true;
  }
  GM_CHECK(nennt_doppelbelegung);
}

// ── Ein halbes Zertifikat ist keines (WP-223) ────────────────────────────────────────

// Ein vollstaendiges, formal brauchbares PEM — Inhalt beliebig, Form richtig.
std::string PemMitRumpf(std::size_t zeilen = 2) {
  std::string pem = "-----BEGIN CERTIFICATE-----\n";
  for (std::size_t i = 0; i < zeilen; ++i) pem += std::string(64, 'A') + "\n";
  pem += "-----END CERTIFICATE-----\n";
  return pem;
}

void EinVollstaendigesZertifikatWirdAngenommen() {
  NodeConfig config;
  GM_CHECK(Set(config, "mqtt.ca", PemMitRumpf()));
}

// **Der Fall, der wirklich vorkam.** Der Anfang kam ueber die Leitung, der Rest nicht —
// und weil die Pruefung nur die BEGIN-Zeile suchte, lag das Fragment danach im NVS.
void EinAbgeschnittenesZertifikatWirdAbgewiesen() {
  NodeConfig config;
  const std::string ganz = PemMitRumpf(4);
  GM_CHECK(!Set(config, "mqtt.ca", ganz.substr(0, ganz.size() / 2)));
  // **Und nichts wurde halb gesetzt**: der vorherige Zustand gilt weiter.
  GM_CHECK(Get(config, "mqtt.ca").empty());
}

void EinRumpfMitFremdenZeichenWirdAbgewiesen() {
  NodeConfig config;
  std::string pem = PemMitRumpf();
  pem[pem.find('A') + 3] = '!';
  GM_CHECK(!Set(config, "mqtt.ca", pem));
}

void ZweiMarkenUebereinanderSindKeinZertifikat() {
  NodeConfig config;
  GM_CHECK(!Set(config, "mqtt.ca", "-----BEGIN CERTIFICATE-----\n-----END CERTIFICATE-----\n"));
}

// Der Weg zurueck muss offen bleiben: `UNSET mqtt.ca` nimmt die eingebauten Wurzeln.
void LeerenGehtImmer() {
  NodeConfig config;
  GM_CHECK(Set(config, "mqtt.ca", PemMitRumpf()));
  GM_CHECK(Set(config, "mqtt.ca", ""));
  GM_CHECK(Get(config, "mqtt.ca").empty());
}

}  // namespace

// ── TLS ohne eigene CA ist gueltig (WP-211) ─────────────────────────────────────

void TlsOhneCaIstVollstaendig() {
  // **Der Fall einer Cloud-Instanz.** Sie hat keine Haus-CA, sondern ein
  // Let's-Encrypt-Zertifikat; der Node nimmt dafuer die oeffentlichen Wurzeln aus dem
  // Abbild (`src/trust_roots.h`). Bis WP-211 verlangte `MissingConfig` hier `mqtt.ca` und
  // haette das Speichern einer gueltigen Konfiguration verhindert.
  //
  // **Andersherum geht es nicht:** ein PEM passt nicht durch `SET mqtt.ca` — die
  // Zeilengrenze des Protokolls sind 128 Byte, ein Wurzelzertifikat ist zehnmal so lang.
  NodeConfig config;
  GM_CHECK(Set(config, "node.id", "node-t"));
  GM_CHECK(Set(config, "node.source", "canopy"));
  GM_CHECK(Set(config, "wifi.ssid", "netz"));
  GM_CHECK(Set(config, "mqtt.host", "site-001.example.org"));
  GM_CHECK(Set(config, "mqtt.port", "8883"));
  GM_CHECK(Set(config, "mqtt.tls", "true"));
  config.firmware_public_key_set = true;

  for (const std::string& eintrag : MissingConfig(config)) {
    GM_CHECK(eintrag.find("mqtt.ca") == std::string::npos);
  }
}

void RunNodeConfigTests() {
  GM_RUN(EinVollstaendigesZertifikatWirdAngenommen);
  GM_RUN(EinAbgeschnittenesZertifikatWirdAbgewiesen);
  GM_RUN(EinRumpfMitFremdenZeichenWirdAbgewiesen);
  GM_RUN(ZweiMarkenUebereinanderSindKeinZertifikat);
  GM_RUN(LeerenGehtImmer);
  GM_RUN(EinSht3xIstEinSensorUndReichtAllein);
  GM_RUN(DieVorgabeIstDerGroveSteckerDesAtom);
  GM_RUN(EineI2cLeitungMussAusgebenKoennen);
  GM_RUN(ZweiLeitungenFuerDenBus);
  GM_RUN(DerBusUndDieWaageStreitenUmDenGroveStecker);
  GM_RUN(ZweiKlimasensorenGleichzeitigSindEinWiderspruch);
  GM_RUN(DieVorgabeIstDerGroveSteckerDesAtomS3);
  GM_RUN(DieThermalLeitungMussAusgebenKoennen);
  GM_RUN(ZweiLeitungenFuerDenThermalBus);
  GM_RUN(ShtUndThermalMuessenDenselbenBusTeilen);
  GM_RUN(DieThermalkameraZaehltAlsSensor);
  GM_RUN(EinZuKurzerThermalTaktWirdAbgewiesen);
  GM_RUN(DieVorgabeDesNcirIstDerGroveSteckerDesAtom);
  GM_RUN(DasNcirIstEinSensorUndReichtAllein);
  GM_RUN(DieNcirLeitungMussAusgebenKoennen);
  GM_RUN(ZweiLeitungenFuerDenNcirBus);
  GM_RUN(ShtUndNcirMuessenDenselbenBusTeilen);
  GM_RUN(DerBusUndDieWaageStreitenUmDenGroveSteckerAuchBeimNcir);
  GM_RUN(EinAnalogsensorAufAdc2WirdAbgewiesen);
  GM_RUN(EinschaltenAnEinemAdc2PinGehtAuchNicht);
  GM_RUN(EinRelaisAufEinemReinenEingangWirdAbgewiesen);
  GM_RUN(DieAdc1S3PinsSindAndereAlsBeimKlassischenEsp32);
  GM_RUN(DerFlashUndDasNativeUsbSindAufDemS3Gesperrt);
  GM_RUN(NullAktorkanaeleSindGueltig);
  GM_RUN(EinBeschriebenerKanalZaehltMit);
  GM_RUN(DasHeruntersetzenLeertDieKanaele);
  GM_RUN(MehrKanaeleAlsErlaubtWerdenAbgewiesen);
  GM_RUN(WidersprueheWerdenGefunden);
  GM_RUN(EineUnbekannteRolleWirdAbgewiesen);
  GM_RUN(DieWaegezelleHaengtNichtAmAdc);
  GM_RUN(DerTaktMussAusgebenKoennen);
  GM_RUN(ZweiPinsFuerDenHx711);
  GM_RUN(EinDoppeltBelegterPinFaelltAuf);
  GM_RUN(DasBekannteGewichtKommtSoZurueckWieEsHineinging);
  GM_RUN(EineUntarierteWaageGiltAlsUnvollstaendig);
  GM_RUN(EineWaageAlleinIstAuchEinSensor);
  GM_RUN(DerSignierschluesselWirdGeprueft);
  GM_RUN(EinNodeOhneKonfigurationSagtWasIhmFehlt);
  GM_RUN(EinUnkalibrierterFeuchtesensorGiltAlsUnvollstaendig);
  GM_RUN(DieCaPasstInEineZeile);
  GM_RUN(GeheimnisseKommenNichtZurueck);
  GM_RUN(KennungenBleibenTopicTauglich);
  GM_RUN(UnbrauchbareWerteWerdenAbgewiesen);

  GM_RUN(DieNvsSchluesselPassenInsNvs);
  GM_RUN(TlsOhneCaIstVollstaendig);
}
