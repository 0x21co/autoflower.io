// Der HX711 am Draht (WP-175).
//
// Nur Kompilierbarkeit ist geprüft — Arduino.h macht den Header nativ nicht testbar
// (ADR-0014, wie hal_actuator.h). Die Logik hier ist bewusst so dünn wie möglich: was falsch
// sein kann (Umrechnung, Median, Anschlagerkennung), steht in `core/load_cell.h` und ist
// nativ getestet.
#pragma once

#include "core/node_config.h"

namespace motherplant::hal {

// Setzt die Pinmodi. Idempotent; tut nichts, wenn keine Waage konfiguriert ist.
void SetupLoadCell(const NodeConfig& config);

// Liest **einen** Rohwert. `false`, wenn der HX711 innerhalb der Frist nichts bereitstellt.
//
// **Mit Frist, und das ist keine Formalie.** Der HX711 meldet neue Daten, indem er DOUT auf
// Masse zieht; ist keiner angeschlossen, bleibt die Leitung durch den internen Pull-up hoch
// und ein Warten ohne Frist wäre eine Endlosschleife. Der Hardware-Watchdog würde den Node
// dann im Sekundentakt neu starten — und das sieht aus wie ein defektes Board, nicht wie ein
// nicht angeschlossener Sensor.
bool ReadLoadCellRaw(const NodeConfig& config, long* raw);

}  // namespace motherplant::hal
