// Nativer Test des seriellen Einrichtungsprotokolls (WP-166a.3, ADR-0014).
//
// Der Gegenpart dazu sitzt spaeter im Hub (WP-166b) und liest diese Zeilen maschinell. Was
// hier geprueft wird, ist deshalb nicht „sieht gut aus", sondern „laesst sich eindeutig
// lesen": Praefix, OK/ERR, und dass ein gesetzter Wert zurueckkommt.
#include "core/config_protocol.h"
#include "test_framework.h"

#include <string>
#include <vector>

using motherplant::ConfigEffect;
using motherplant::ConfigResponse;
using motherplant::ExecuteConfigCommand;
using motherplant::NodeConfig;

namespace {

ConfigResponse Run(NodeConfig& config, const std::string& line) {
  return ExecuteConfigCommand(line, &config);
}

bool EnthaeltZeileMit(const ConfigResponse& antwort, const std::string& teil) {
  for (const std::string& zeile : antwort.lines) {
    if (zeile.find(teil) != std::string::npos) return true;
  }
  return false;
}

bool IstOk(const ConfigResponse& antwort) {
  return !antwort.lines.empty() && EnthaeltZeileMit(antwort, "cfg> OK ");
}

bool IstFehler(const ConfigResponse& antwort) { return EnthaeltZeileMit(antwort, "cfg> ERR "); }

void JedeZeileTraegtDenPraefix() {
  // Auf derselben Leitung laufen die Log-Ausgaben mit. Ohne Kennzeichnung muesste der Hub
  // raten, was Antwort ist und was Messwertgeplauder.
  NodeConfig config;
  const ConfigResponse antwort = Run(config, "LIST");
  GM_CHECK(!antwort.lines.empty());
  for (const std::string& zeile : antwort.lines) {
    GM_CHECK(zeile.rfind("cfg> ", 0) == 0);
  }
}

void EineLeereZeileIstKeinFehler() {
  // Beim Tippen entsteht sie staendig; eine Fehlermeldung darauf verdeckt die echte.
  NodeConfig config;
  GM_CHECK(Run(config, "").lines.empty());
  GM_CHECK(Run(config, "   \r").lines.empty());
}

void SetzenUndZuruecklesen() {
  NodeConfig config;
  const ConfigResponse gesetzt = Run(config, "SET node.id node-zelt-a");
  GM_CHECK(IstOk(gesetzt));
  GM_CHECK(gesetzt.changed);
  // Der gesetzte Wert kommt sofort zurueck — das ist die Bestaetigung, nicht das „OK".
  GM_CHECK(EnthaeltZeileMit(gesetzt, "node.id=node-zelt-a"));

  const ConfigResponse gelesen = Run(config, "GET node.id");
  GM_CHECK(IstOk(gelesen));
  GM_CHECK(EnthaeltZeileMit(gelesen, "node.id=node-zelt-a"));
}

void DerBefehlIstUnabhaengigVonDerSchreibweiseDerWertNicht() {
  NodeConfig config;
  GM_CHECK(IstOk(Run(config, "set node.id Node-A")));
  GM_CHECK(EnthaeltZeileMit(Run(config, "Get node.id"), "node.id=Node-A"));
}

void EinWertDarfLeerzeichenEnthalten() {
  // Ein WLAN-Passwort mit Leerzeichen ist gewoehnlich. Ein Wert, der am ersten Leerzeichen
  // abgeschnitten wird, ergibt einen Node, der sich nicht verbindet — ohne dass beim
  // Einrichten etwas fehlschlaegt.
  NodeConfig config;
  GM_CHECK(IstOk(Run(config, "SET wifi.ssid Grow Zelt A")));
  GM_CHECK(config.wifi_ssid == "Grow Zelt A");
  GM_CHECK(IstOk(Run(config, "SET wifi.password ein langes passwort")));
  GM_CHECK(config.wifi_password == "ein langes passwort");
  // Zurueck kommt es nicht (Spec §58).
  GM_CHECK(EnthaeltZeileMit(Run(config, "GET wifi.password"), "wifi.password=<gesetzt>"));
}

void UnsetLeertEinFeld() {
  NodeConfig config;
  GM_CHECK(IstOk(Run(config, "SET mqtt.user motherplant")));
  GM_CHECK(IstOk(Run(config, "UNSET mqtt.user")));
  GM_CHECK(config.mqtt_username.empty());
}

void EinAbgelehnterWertVeraendertNichts() {
  NodeConfig config;
  const ConfigResponse antwort = Run(config, "SET sensor.soil.pin 26");
  GM_CHECK(IstFehler(antwort));
  GM_CHECK(!antwort.changed);
  GM_CHECK(EnthaeltZeileMit(antwort, "ADC2"));
  GM_CHECK_EQ(config.soil_pin, 34);
}

void UnbekanntesWirdBenannt() {
  NodeConfig config;
  GM_CHECK(IstFehler(Run(config, "SET gibtsnicht 1")));
  GM_CHECK(IstFehler(Run(config, "GET gibtsnicht")));
  GM_CHECK(IstFehler(Run(config, "FLASH")));
  GM_CHECK(IstFehler(Run(config, "SET")));
  GM_CHECK(IstFehler(Run(config, "GET")));
}

void CheckMeldetEinenZustandKeinenAbbruch() {
  // Ein ERR hier liesse den Hub in WP-166b einen Abbruch sehen, wo eine Auskunft steht.
  NodeConfig config;
  const ConfigResponse leer = Run(config, "CHECK");
  GM_CHECK(IstOk(leer));
  GM_CHECK(!IstFehler(leer));
  GM_CHECK(EnthaeltZeileMit(leer, "? ota.public_key"));
  GM_CHECK(EnthaeltZeileMit(leer, "? wifi.ssid"));
}

void SaveSpeichertKeineWiderspruechlicheKonfiguration() {
  // Sonst startet der Node neu, verhaelt sich falsch, und der naechste sucht den Fehler in
  // der Hardware.
  NodeConfig config;
  GM_CHECK(IstOk(Run(config, "SET actuator.0.id exhaust-main")));
  GM_CHECK(IstOk(Run(config, "SET actuator.0.kind pwm")));
  GM_CHECK(IstOk(Run(config, "SET actuator.0.pin 16")));
  // ledc fehlt noch — pwm ohne ledc-Kanal ist ein Widerspruch.
  const ConfigResponse abgelehnt = Run(config, "SAVE");
  GM_CHECK(IstFehler(abgelehnt));
  GM_CHECK(abgelehnt.effect == ConfigEffect::kNone);

  GM_CHECK(IstOk(Run(config, "SET actuator.0.ledc 0")));
  const ConfigResponse gespeichert = Run(config, "SAVE");
  GM_CHECK(IstOk(gespeichert));
  GM_CHECK(gespeichert.effect == ConfigEffect::kSave);
}

void NebenwirkungenFuehrtDerAufruferAus() {
  // Der Parser fasst weder NVS noch Neustart an — beides gibt es nativ nicht, und beides
  // waere damit ungetestet (ADR-0014).
  NodeConfig config;
  GM_CHECK(Run(config, "ERASE").effect == ConfigEffect::kErase);
  GM_CHECK(Run(config, "REBOOT").effect == ConfigEffect::kReboot);
  GM_CHECK(Run(config, "LIST").effect == ConfigEffect::kNone);
  GM_CHECK(!Run(config, "LIST").changed);
}

void ListZeigtAlleSchluessel() {
  NodeConfig config;
  GM_CHECK(IstOk(Run(config, "SET actuator.0.id exhaust-main")));
  const ConfigResponse antwort = Run(config, "LIST");
  GM_CHECK(EnthaeltZeileMit(antwort, "node.id="));
  GM_CHECK(EnthaeltZeileMit(antwort, "mqtt.host="));
  GM_CHECK(EnthaeltZeileMit(antwort, "actuator.count=1"));
  GM_CHECK(EnthaeltZeileMit(antwort, "actuator.0.id=exhaust-main"));
  GM_CHECK(EnthaeltZeileMit(antwort, "wifi.password=<leer>"));
}

void HelpNenntJedenBefehl() {
  NodeConfig config;
  const ConfigResponse antwort = Run(config, "HELP");
  for (const char* befehl : {"LIST", "GET", "SET", "UNSET", "CHECK", "SAVE", "ERASE", "REBOOT"}) {
    GM_CHECK(EnthaeltZeileMit(antwort, befehl));
  }
}

}  // namespace

void RunConfigProtocolTests() {
  GM_RUN(JedeZeileTraegtDenPraefix);
  GM_RUN(EineLeereZeileIstKeinFehler);
  GM_RUN(SetzenUndZuruecklesen);
  GM_RUN(DerBefehlIstUnabhaengigVonDerSchreibweiseDerWertNicht);
  GM_RUN(EinWertDarfLeerzeichenEnthalten);
  GM_RUN(UnsetLeertEinFeld);
  GM_RUN(EinAbgelehnterWertVeraendertNichts);
  GM_RUN(UnbekanntesWirdBenannt);
  GM_RUN(CheckMeldetEinenZustandKeinenAbbruch);
  GM_RUN(SaveSpeichertKeineWiderspruechlicheKonfiguration);
  GM_RUN(NebenwirkungenFuehrtDerAufruferAus);
  GM_RUN(ListZeigtAlleSchluessel);
  GM_RUN(HelpNenntJedenBefehl);
}
