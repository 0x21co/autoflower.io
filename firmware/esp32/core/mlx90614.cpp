#include "core/mlx90614.h"

namespace motherplant {

bool DecodeMlx90614Measurement(const std::uint8_t* frame, std::size_t length,
                                Mlx90614Reading* out, Mlx90614Error* error) {
  const auto scheitern = [error](Mlx90614Error grund) {
    if (error != nullptr) *error = grund;
    return false;
  };
  if (frame == nullptr || out == nullptr || length != kMlx90614FrameSize) {
    return scheitern(Mlx90614Error::kOutOfRange);
  }

  const std::uint16_t roh =
      static_cast<std::uint16_t>((static_cast<std::uint16_t>(frame[1]) << 8) | frame[0]);

  // Bit 15: Fehlerflag des Sensors selbst (Datenblatt 8.3.1) — ein gesetztes Bit
  // bedeutet "kein gueltiger Wert", nicht "sehr heiss".
  if ((roh & 0x8000) != 0) {
    return scheitern(Mlx90614Error::kOutOfRange);
  }

  // Datenblatt-Formel: 0,02 K je LSB, Nullpunkt beim absoluten Nullpunkt.
  const double temperatur = static_cast<double>(roh) * 0.02 - 273.15;

  if (temperatur < kMlx90614MinLeafTemperatureC || temperatur > kMlx90614MaxLeafTemperatureC) {
    return scheitern(Mlx90614Error::kOutOfRange);
  }

  out->object_temperature_c = temperatur;
  if (error != nullptr) *error = Mlx90614Error::kNone;
  return true;
}

}  // namespace motherplant
