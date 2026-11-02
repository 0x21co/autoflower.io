// Die Vorbelegung aus include/secrets.h und include/node_config.h — der Entwicklerweg
// (WP-166a, ADR-0024).
//
// **Beide Kopfdateien sind optional.** Fehlen sie, baut die Firmware trotzdem, und genau das
// ist der Punkt: ein Binary ohne eingebackene Kennungen und Zugangsdaten passt auf jeden
// Node und laesst sich vom Hub generisch flashen (WP-166b). Wer am Schreibtisch entwickelt,
// legt die Kopien an und spart sich das Einrichten ueber die serielle Leitung.
//
// Was im NVS steht, hat immer Vorrang (src/config_store.h).
#pragma once

#include "core/node_config.h"

namespace motherplant {

// Die Vorbelegung. Ohne die beiden Kopfdateien ist das ein leerer NodeConfig — ein Node, der
// laeuft und sagt, was ihm fehlt.
NodeConfig DefaultNodeConfig();

// Ob ueberhaupt eine Vorbelegung einkompiliert ist. Der Banner sagt es beim Start: ein Node,
// der sich „von selbst" mit einem fremden WLAN verbindet, ist sonst schwer zu erklaeren.
bool HasCompiledDefaults();

}  // namespace motherplant
