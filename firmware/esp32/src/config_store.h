// Die Konfiguration im NVS — der Ort, an dem ein Node sich merkt, wer er ist (WP-166a,
// ADR-0024).
//
// Nur die Persistenz steht hier, keine Logik: welche Schluessel es gibt, was gueltig ist und
// wie ein Wert gelesen wird, steht in core/node_config.h und ist nativ getestet (ADR-0014).
// Diese Datei uebersetzt lediglich zwischen dieser Feldtabelle und `Preferences`.
#pragma once

#include "core/node_config.h"

namespace motherplant::nvs {

// Legt die im NVS gespeicherten Werte ueber `config`. Was nicht gespeichert ist, bleibt
// stehen — so gilt die einkompilierte Vorbelegung genau dort, wo das NVS nichts sagt.
// Rueckgabe: ob ueberhaupt etwas gespeichert war.
//
// Ein gespeicherter Wert, der die Pruefung nicht besteht (etwa ein Sensor-Pin aus einer
// aelteren Fassung, die ADC2 noch zuliess), wird uebergangen und auf der Konsole gemeldet —
// nicht stillschweigend uebernommen und nicht zum Startabbruch erhoben.
bool Load(NodeConfig* config);

// Schreibt die vollstaendige Konfiguration. Der Namensraum wird vorher geleert, damit
// Schluessel eines frueheren Zustands (etwa ein weggefallener Aktorkanal) nicht
// zurueckbleiben und beim naechsten Laden wieder auftauchen.
bool Save(const NodeConfig& config);

// Loescht den Namensraum — der Node startet danach mit der einkompilierten Vorbelegung.
bool Erase();

}  // namespace motherplant::nvs
