// Das Zeilenprotokoll, mit dem ein Node ueber die serielle Leitung eingerichtet wird
// (WP-166a.3, ADR-0024).
//
// **Warum ein Protokoll und kein Menue.** Es wird nicht von einem Menschen bedient, sondern
// vom Hub (WP-166b): Kabel dran, Werte schreiben, zurueckliesen, speichern, neu starten. Ein
// Mensch kann es trotzdem tippen — das ist der Ersatz fuer die serielle Konsole, die es
// bisher fuer die Kalibrierung brauchte.
//
// **Jede Antwortzeile beginnt mit `cfg> `.** Auf derselben Leitung laufen die
// Log-Ausgaben des Nodes mit; ohne Kennzeichnung muesste der Hub raten, was Antwort ist und
// was Messwertgeplauder. Der Praefix ist der ganze Unterschied zwischen „parsebar" und
// „meistens richtig".
//
// Nichts hier kennt Arduino: der Parser ist nativ getestet (ADR-0014), die Nebenwirkungen
// (NVS schreiben, neu starten) fuehrt der Aufrufer aus.
#pragma once

#include <string>
#include <vector>

#include "core/node_config.h"

namespace motherplant {

// Was der Aufrufer nach der Antwort noch zu tun hat. Der Parser selbst fasst weder NVS noch
// Neustart an — beides gibt es nativ nicht, und beides waere damit ungetestet.
enum class ConfigEffect {
  kNone,
  kSave,    // Konfiguration ins NVS schreiben
  kErase,   // NVS loeschen (Node auf Werkszustand)
  kReboot,  // Neustart
};

struct ConfigResponse {
  std::vector<std::string> lines;  // je Zeile bereits mit "cfg> " davor
  ConfigEffect effect = ConfigEffect::kNone;
  bool changed = false;  // ob `config` veraendert wurde (fuer „ungespeicherte Aenderungen")
};

// Das Praefix jeder Antwortzeile.
inline constexpr const char* kConfigResponsePrefix = "cfg> ";

// Fuehrt eine Zeile aus. Bekannte Befehle (Gross-/Kleinschreibung egal beim Befehl selbst,
// **nicht** beim Wert):
//
//   HELP                     Befehlsuebersicht
//   LIST                     alle Schluessel mit Werten, Geheimnisse maskiert
//   GET <key>                einen Wert
//   SET <key> <value>        einen Wert setzen; der Wert reicht bis zum Zeilenende
//   UNSET <key>              auf den leeren Wert setzen (nur Textfelder)
//   CHECK                    Widersprueche und was zum Betrieb fehlt
//   SAVE                     ins NVS schreiben
//   ERASE                    NVS loeschen
//   REBOOT                   neu starten
//
// Eine leere Zeile ist kein Fehler und erzeugt keine Antwort — beim Tippen entsteht sie
// staendig, und eine Fehlermeldung darauf verdeckt die echte.
ConfigResponse ExecuteConfigCommand(const std::string& line, NodeConfig* config);

}  // namespace motherplant
