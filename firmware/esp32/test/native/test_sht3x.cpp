// Nativer Test fuer den SHT3x-Treiber (WP-220).
//
// **Die Rahmen sind gerechnet, nicht abgeschrieben.** Die Pruefsummen unten stammen aus
// derselben Funktion, die der Treiber benutzt — das prueft die Umrechnung, nicht das CRC.
// Deshalb steht davor ein Rahmen aus dem Datenblatt mit **dort abgedruckter** Pruefsumme:
// er ist der Beleg, dass die CRC-Implementierung selbst stimmt.
#include "core/sht3x.h"

#include <cmath>
#include <cstdint>

#include "test_framework.h"

using motherplant::DecodeSht3xMeasurement;
using motherplant::kSht3xFrameSize;
using motherplant::Sht3xCrc8;
using motherplant::Sht3xError;
using motherplant::Sht3xReading;

namespace {

bool NahBei(double a, double b, double toleranz = 0.05) { return std::fabs(a - b) <= toleranz; }

// Baut einen Rahmen aus zwei Rohwoertern und rechnet die Pruefsummen dazu.
void Rahmen(std::uint16_t temperatur, std::uint16_t feuchte, std::uint8_t* aus) {
  aus[0] = static_cast<std::uint8_t>(temperatur >> 8);
  aus[1] = static_cast<std::uint8_t>(temperatur & 0xFF);
  aus[2] = Sht3xCrc8(aus, 2);
  aus[3] = static_cast<std::uint8_t>(feuchte >> 8);
  aus[4] = static_cast<std::uint8_t>(feuchte & 0xFF);
  aus[5] = Sht3xCrc8(aus + 3, 2);
}

void CrcStimmtMitDemDatenblattUeberein() {
  // Datenblatt 4.4: die Bytes 0xBE 0xEF ergeben die Pruefsumme 0x92.
  const std::uint8_t beispiel[2] = {0xBE, 0xEF};
  GM_CHECK(Sht3xCrc8(beispiel, 2) == 0x92);
}

void RechnetDieBeidenFormelnDesDatenblatts() {
  // Halber Wandlerbereich: -45 + 175/2 = 42,5 °C und 50 % Feuchte.
  std::uint8_t rahmen[kSht3xFrameSize];
  Rahmen(0x7FFF, 0x7FFF, rahmen);
  Sht3xReading messung;
  Sht3xError grund = Sht3xError::kChecksum;
  GM_CHECK(DecodeSht3xMeasurement(rahmen, kSht3xFrameSize, &messung, &grund));
  GM_CHECK(grund == Sht3xError::kNone);
  GM_CHECK(NahBei(messung.temperature_c, 42.5));
  GM_CHECK(NahBei(messung.humidity_pct, 50.0));
}

void EinRealistischerRaumwert() {
  // 22,0 °C und 55,0 % rueckwaerts gerechnet: roh = (T+45)/175 * 65535 bzw. RH/100 * 65535.
  std::uint8_t rahmen[kSht3xFrameSize];
  Rahmen(static_cast<std::uint16_t>((22.0 + 45.0) / 175.0 * 65535.0),
         static_cast<std::uint16_t>(55.0 / 100.0 * 65535.0), rahmen);
  Sht3xReading messung;
  GM_CHECK(DecodeSht3xMeasurement(rahmen, kSht3xFrameSize, &messung, nullptr));
  GM_CHECK(NahBei(messung.temperature_c, 22.0));
  GM_CHECK(NahBei(messung.humidity_pct, 55.0));
}

void EineFalschePruefsummeVeroeffentlichtNichts() {
  std::uint8_t rahmen[kSht3xFrameSize];
  Rahmen(0x7FFF, 0x7FFF, rahmen);
  rahmen[2] = static_cast<std::uint8_t>(rahmen[2] ^ 0x01);
  Sht3xReading messung;
  Sht3xError grund = Sht3xError::kNone;
  GM_CHECK(!DecodeSht3xMeasurement(rahmen, kSht3xFrameSize, &messung, &grund));
  GM_CHECK(grund == Sht3xError::kChecksum);
}

// **Die zweite Pruefsumme wird wirklich geprueft.** Sonst stuende eine geprueft richtige
// Temperatur neben einer ungeprueften Feuchte, und das faellt niemandem auf.
void AuchDieZweitePruefsummeZaehlt() {
  std::uint8_t rahmen[kSht3xFrameSize];
  Rahmen(0x7FFF, 0x7FFF, rahmen);
  rahmen[5] = static_cast<std::uint8_t>(rahmen[5] ^ 0xFF);
  Sht3xReading messung;
  Sht3xError grund = Sht3xError::kNone;
  GM_CHECK(!DecodeSht3xMeasurement(rahmen, kSht3xFrameSize, &messung, &grund));
  GM_CHECK(grund == Sht3xError::kChecksum);
}

void EinLeererBusGiltNichtAlsMessung() {
  // Ein Bus ohne Sensor liest 0xFF; die Pruefsummen passen dann nicht.
  std::uint8_t rahmen[kSht3xFrameSize] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};
  Sht3xReading messung;
  GM_CHECK(!DecodeSht3xMeasurement(rahmen, kSht3xFrameSize, &messung, nullptr));
}

void EinUnvollstaendigerRahmenWirdAbgewiesen() {
  std::uint8_t rahmen[kSht3xFrameSize];
  Rahmen(0x7FFF, 0x7FFF, rahmen);
  Sht3xReading messung;
  GM_CHECK(!DecodeSht3xMeasurement(rahmen, 4, &messung, nullptr));
}

// Gesaettigte Luft: die Formel kann rechnerisch ueber 100 % kommen. Das ist kein Defekt,
// und der Node darf dabei nicht verstummen.
void UeberSaettigungWirdBegrenztNichtVerworfen() {
  std::uint8_t rahmen[kSht3xFrameSize];
  Rahmen(static_cast<std::uint16_t>((22.0 + 45.0) / 175.0 * 65535.0), 0xFFFF, rahmen);
  Sht3xReading messung;
  GM_CHECK(DecodeSht3xMeasurement(rahmen, kSht3xFrameSize, &messung, nullptr));
  GM_CHECK(NahBei(messung.humidity_pct, 100.0));
}

}  // namespace

void RunSht3xTests() {
  GM_RUN(CrcStimmtMitDemDatenblattUeberein);
  GM_RUN(RechnetDieBeidenFormelnDesDatenblatts);
  GM_RUN(EinRealistischerRaumwert);
  GM_RUN(EineFalschePruefsummeVeroeffentlichtNichts);
  GM_RUN(AuchDieZweitePruefsummeZaehlt);
  GM_RUN(EinLeererBusGiltNichtAlsMessung);
  GM_RUN(EinUnvollstaendigerRahmenWirdAbgewiesen);
  GM_RUN(UeberSaettigungWirdBegrenztNichtVerworfen);
}
