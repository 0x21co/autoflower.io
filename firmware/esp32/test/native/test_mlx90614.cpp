// Nativer Test fuer den MLX90614-Treiber hinter dem M5Stack-NCIR-Sensor (WP-240c).
#include "core/mlx90614.h"

#include <cmath>
#include <cstdint>

#include "test_framework.h"

using motherplant::DecodeMlx90614Measurement;
using motherplant::kMlx90614FrameSize;
using motherplant::Mlx90614Error;
using motherplant::Mlx90614Reading;

namespace {

bool NahBei(double a, double b, double toleranz = 0.05) { return std::fabs(a - b) <= toleranz; }

// Baut den Zwei-Byte-Rahmen (16 Bit, little-endian) aus einem Rohwort.
void Rahmen(std::uint16_t roh, std::uint8_t* aus) {
  aus[0] = static_cast<std::uint8_t>(roh & 0xFF);
  aus[1] = static_cast<std::uint8_t>(roh >> 8);
}

void RechnetDieFormelDesDatenblatts() {
  // 22,0 °C rueckwaerts gerechnet: roh = (T + 273,15) / 0,02.
  const std::uint16_t roh = static_cast<std::uint16_t>((22.0 + 273.15) / 0.02);
  std::uint8_t rahmen[kMlx90614FrameSize];
  Rahmen(roh, rahmen);
  Mlx90614Reading messung;
  Mlx90614Error grund = Mlx90614Error::kOutOfRange;
  GM_CHECK(DecodeMlx90614Measurement(rahmen, kMlx90614FrameSize, &messung, &grund));
  GM_CHECK(grund == Mlx90614Error::kNone);
  GM_CHECK(NahBei(messung.object_temperature_c, 22.0));
}

void EinRealistischerBlattwert() {
  // Ein Blatt in einem warmen Zelt, etwas kuehler als die Luft durch Transpiration.
  const std::uint16_t roh = static_cast<std::uint16_t>((24.5 + 273.15) / 0.02);
  std::uint8_t rahmen[kMlx90614FrameSize];
  Rahmen(roh, rahmen);
  Mlx90614Reading messung;
  GM_CHECK(DecodeMlx90614Measurement(rahmen, kMlx90614FrameSize, &messung, nullptr));
  GM_CHECK(NahBei(messung.object_temperature_c, 24.5));
}

void DasFehlerflagVeroeffentlichtNichts() {
  // Bit 15 gesetzt: der Sensor selbst meldet keinen gueltigen Wert (Datenblatt 8.3.1).
  std::uint8_t rahmen[kMlx90614FrameSize];
  Rahmen(0x8ABC, rahmen);
  Mlx90614Reading messung;
  Mlx90614Error grund = Mlx90614Error::kNone;
  GM_CHECK(!DecodeMlx90614Measurement(rahmen, kMlx90614FrameSize, &messung, &grund));
  GM_CHECK(grund == Mlx90614Error::kOutOfRange);
}

void EinWertAusserhalbDesPlausibilitaetsbereichsVeroeffentlichtNichts() {
  // 80 °C ist weit ausserhalb dessen, was ein Blatt in einem Zelt je erreicht.
  const std::uint16_t roh = static_cast<std::uint16_t>((80.0 + 273.15) / 0.02);
  std::uint8_t rahmen[kMlx90614FrameSize];
  Rahmen(roh, rahmen);
  Mlx90614Reading messung;
  Mlx90614Error grund = Mlx90614Error::kNone;
  GM_CHECK(!DecodeMlx90614Measurement(rahmen, kMlx90614FrameSize, &messung, &grund));
  GM_CHECK(grund == Mlx90614Error::kOutOfRange);
}

void EinKaelterWertAusserhalbDesPlausibilitaetsbereichsVeroeffentlichtNichts() {
  // -20 °C: kein laufendes Grow, sondern ein abgeschaltetes oder ein Verdrahtungsfehler.
  const std::uint16_t roh = static_cast<std::uint16_t>((-20.0 + 273.15) / 0.02);
  std::uint8_t rahmen[kMlx90614FrameSize];
  Rahmen(roh, rahmen);
  Mlx90614Reading messung;
  GM_CHECK(!DecodeMlx90614Measurement(rahmen, kMlx90614FrameSize, &messung, nullptr));
}

void EinUnvollstaendigerRahmenWirdAbgewiesen() {
  std::uint8_t rahmen[kMlx90614FrameSize];
  const std::uint16_t roh = static_cast<std::uint16_t>((22.0 + 273.15) / 0.02);
  Rahmen(roh, rahmen);
  Mlx90614Reading messung;
  GM_CHECK(!DecodeMlx90614Measurement(rahmen, 1, &messung, nullptr));
}

}  // namespace

void RunMlx90614Tests() {
  GM_RUN(RechnetDieFormelDesDatenblatts);
  GM_RUN(EinRealistischerBlattwert);
  GM_RUN(DasFehlerflagVeroeffentlichtNichts);
  GM_RUN(EinWertAusserhalbDesPlausibilitaetsbereichsVeroeffentlichtNichts);
  GM_RUN(EinKaelterWertAusserhalbDesPlausibilitaetsbereichsVeroeffentlichtNichts);
  GM_RUN(EinUnvollstaendigerRahmenWirdAbgewiesen);
}
