#include "core/config_protocol.h"

#include <cctype>

namespace motherplant {
namespace {

std::string Trim(const std::string& text) {
  std::size_t start = 0;
  while (start < text.size() &&
         (text[start] == ' ' || text[start] == '\t' || text[start] == '\r')) {
    ++start;
  }
  std::size_t ende = text.size();
  while (ende > start &&
         (text[ende - 1] == ' ' || text[ende - 1] == '\t' || text[ende - 1] == '\r')) {
    --ende;
  }
  return text.substr(start, ende - start);
}

std::string Upper(const std::string& text) {
  std::string oben = text;
  for (char& c : oben) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
  return oben;
}

class Antwort {
 public:
  void Line(const std::string& text) { response_.lines.push_back(kConfigResponsePrefix + text); }
  void Ok(const std::string& text) { Line("OK " + text); }
  void Err(const std::string& text) { Line("ERR " + text); }
  ConfigResponse& Raw() { return response_; }

 private:
  ConfigResponse response_;
};

void Help(Antwort& antwort) {
  antwort.Line("# HELP                    diese Uebersicht");
  antwort.Line("# LIST                    alle Schluessel mit Werten");
  antwort.Line("# GET <key>               einen Wert lesen");
  antwort.Line("# SET <key> <value>       einen Wert setzen (Wert bis Zeilenende)");
  antwort.Line("# UNSET <key>             auf leer setzen");
  antwort.Line("# CHECK                   Widersprueche und Fehlendes");
  antwort.Line("# SAVE                    ins NVS schreiben");
  antwort.Line("# ERASE                   NVS loeschen (Werkszustand)");
  antwort.Line("# REBOOT                  neu starten");
  antwort.Ok("help");
}

}  // namespace

ConfigResponse ExecuteConfigCommand(const std::string& line, NodeConfig* config) {
  Antwort antwort;
  const std::string bereinigt = Trim(line);
  if (bereinigt.empty()) return antwort.Raw();

  if (config == nullptr) {
    antwort.Err("keine Konfiguration");
    return antwort.Raw();
  }

  const std::size_t erstes_leerzeichen = bereinigt.find(' ');
  const std::string befehl =
      Upper(bereinigt.substr(0, erstes_leerzeichen == std::string::npos ? bereinigt.size()
                                                                        : erstes_leerzeichen));
  const std::string rest =
      erstes_leerzeichen == std::string::npos ? "" : Trim(bereinigt.substr(erstes_leerzeichen + 1));

  if (befehl == "HELP" || befehl == "?") {
    Help(antwort);
  } else if (befehl == "LIST") {
    for (const auto& [schluessel, wert] : DumpConfig(*config)) {
      antwort.Line(schluessel + "=" + wert);
    }
    antwort.Ok("list");
  } else if (befehl == "GET") {
    std::string wert;
    std::string fehler;
    if (rest.empty()) {
      antwort.Err("GET braucht einen Schluessel");
    } else if (!GetConfigValue(*config, rest, &wert, &fehler)) {
      antwort.Err(fehler);
    } else {
      antwort.Line(rest + "=" + wert);
      antwort.Ok("get " + rest);
    }
  } else if (befehl == "SET" || befehl == "UNSET") {
    // **Der Wert reicht bis zum Zeilenende und wird nicht angefasst.** Ein WLAN-Passwort darf
    // Leerzeichen enthalten; ein Wert, der am ersten Leerzeichen abgeschnitten wird, ergibt
    // einen Node, der sich nicht verbindet, ohne dass beim Einrichten etwas fehlschlaegt.
    // Fuehrende und folgende Leerzeichen fallen trotzdem weg — sie kommen vom Tippen, und ein
    // Passwort, das mit einem Leerzeichen endet, ist seltener als ein versehentliches.
    const std::size_t trenner = rest.find(' ');
    const std::string schluessel =
        trenner == std::string::npos ? rest : rest.substr(0, trenner);
    const std::string wert =
        (befehl == "UNSET" || trenner == std::string::npos) ? "" : Trim(rest.substr(trenner + 1));
    std::string fehler;
    if (schluessel.empty()) {
      antwort.Err(befehl + " braucht einen Schluessel");
    } else if (!SetConfigValue(*config, schluessel, wert, &fehler)) {
      antwort.Err(fehler);
    } else {
      antwort.Raw().changed = true;
      // Zurueckgelesen statt bestaetigt: dass etwas angekommen ist, sagt der Wert selbst
      // besser als ein „OK" (WP-166a.3 — setzen **und** zuruecklesen).
      std::string gesetzt;
      std::string lesefehler;
      if (GetConfigValue(*config, schluessel, &gesetzt, &lesefehler)) {
        antwort.Line(schluessel + "=" + gesetzt);
      }
      antwort.Ok("set " + schluessel);
    }
  } else if (befehl == "CHECK") {
    const auto fehler = ValidateConfig(*config);
    for (const std::string& eintrag : fehler) antwort.Line("! " + eintrag);
    const auto fehlt = MissingConfig(*config);
    for (const std::string& eintrag : fehlt) antwort.Line("? " + eintrag);
    if (fehler.empty() && fehlt.empty()) {
      antwort.Ok("check — vollstaendig");
    } else {
      // **Auch das ist ein OK.** CHECK meldet einen Zustand, es scheitert nicht; ein `ERR`
      // hier wuerde den Hub in WP-166b einen Abbruch sehen lassen, wo eine Auskunft steht.
      antwort.Ok("check — " + std::to_string(fehler.size()) + " Widerspruch/Widersprueche, " +
                 std::to_string(fehlt.size()) + " fehlend");
    }
  } else if (befehl == "SAVE") {
    const auto fehler = ValidateConfig(*config);
    if (!fehler.empty()) {
      // Eine widerspruechliche Konfiguration wird nicht gespeichert. Sonst startet der Node
      // neu, verhaelt sich falsch, und der naechste, der hinschaut, sucht den Fehler in der
      // Hardware.
      for (const std::string& eintrag : fehler) antwort.Line("! " + eintrag);
      antwort.Err("nicht gespeichert — erst die Widersprueche oben beheben");
    } else {
      antwort.Raw().effect = ConfigEffect::kSave;
      antwort.Ok("save");
    }
  } else if (befehl == "ERASE") {
    antwort.Raw().effect = ConfigEffect::kErase;
    antwort.Ok("erase");
  } else if (befehl == "REBOOT") {
    antwort.Raw().effect = ConfigEffect::kReboot;
    antwort.Ok("reboot");
  } else {
    antwort.Err("unbekannter Befehl '" + befehl + "' — HELP zeigt die Uebersicht");
  }
  return antwort.Raw();
}

}  // namespace motherplant
