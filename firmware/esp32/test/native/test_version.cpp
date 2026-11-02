// Nativer Test fuer die Firmware-Version (WP-193).
//
// **Er prueft ein Format, nicht eine Zahl.** Welche Version darauf steht, entscheidet der
// Commit; dass `scripts/firmware_seed.sh` sie findet, entscheidet dieses Muster. Ein `v`
// davor oder ein `-rc1` dahinter liesse das Skript mit „keine Firmware-Version gefunden"
// abbrechen — hier faellt es beim Bauen auf, nicht beim Ausrollen.
#include "core/version.h"

#include <cstddef>
#include <string>

#include "test_framework.h"

namespace {

void FirmwareVersionHatSemverForm() {
  const std::string version = motherplant::kFirmwareVersion;
  GM_CHECK(!version.empty());

  // Genau drei Gruppen aus Ziffern, getrennt durch zwei Punkte. Von Hand geprueft und
  // nicht mit <regex>: die Bibliothek zieht rund 100 kB in ein Testbinary, das sonst
  // ohne auskommt.
  std::size_t gruppen = 1;
  std::size_t ziffern_in_gruppe = 0;
  for (const char c : version) {
    if (c == '.') {
      GM_CHECK(ziffern_in_gruppe > 0);
      ziffern_in_gruppe = 0;
      ++gruppen;
    } else {
      GM_CHECK(c >= '0' && c <= '9');
      ++ziffern_in_gruppe;
    }
  }
  GM_CHECK(ziffern_in_gruppe > 0);
  GM_CHECK(gruppen == 3);
}

}  // namespace

void RunVersionTests() { GM_RUN(FirmwareVersionHatSemverForm); }
