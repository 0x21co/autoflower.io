#ifndef MOTHERPLANT_CORE_VERSION_H
#define MOTHERPLANT_CORE_VERSION_H

// Die Version dieser Firmware — **an einer Stelle** (WP-193).
//
// **Warum das eine eigene Datei ist.** Der Node meldet seine Version, und die Anlage
// vergleicht sie mit dem Katalog, um zu entscheiden, ob ein Release ein Update ist
// (`devices/firmware.py`). Weichen die beiden Zahlen ab, ist die Entscheidung falsch — und
// niemand sieht es, weil jede Zahl fuer sich plausibel ist. Vorher stand sie als Literal
// mitten in `PublishStatus()`, und `scripts/firmware_seed.sh` fischte sie mit einem
// zweistufigen `grep` aus dem Funktionsaufruf heraus. Das hat gehalten, solange niemand
// die Zeilen umbrach.
//
// **Wer sie liest:** `src/main.cpp` (Statusmeldung, beide Transportwege) und
// `scripts/firmware_seed.sh` (die Version des Releases im Katalog). Beide leiten sie von
// hier ab; eine beim Aufruf getippte Nummer waere eine zweite Wahrheit.
//
// **Das Format ist Teil der Zusage:** drei Zahlen mit Punkten, ohne Vorsilbe und ohne
// Zusatz. Der Vergleich im Backend ist ein Semver-Vergleich, und `firmware_seed.sh` sucht
// genau dieses Muster — ein `v` davor oder ein `-rc1` dahinter faellt dort als „keine
// Version gefunden" auf, nicht als falscher Vergleich. Der native Test
// `FirmwareVersionHatSemverForm` haelt es fest.

namespace motherplant {

inline constexpr const char* kFirmwareVersion = "0.5.8";

}  // namespace motherplant

#endif  // MOTHERPLANT_CORE_VERSION_H
