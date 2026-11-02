#include "core/sht3x.h"

namespace motherplant {

std::uint8_t Sht3xCrc8(const std::uint8_t* data, std::size_t length) {
  std::uint8_t crc = 0xFF;
  for (std::size_t i = 0; i < length; ++i) {
    crc = static_cast<std::uint8_t>(crc ^ data[i]);
    for (int bit = 0; bit < 8; ++bit) {
      crc = static_cast<std::uint8_t>((crc & 0x80) != 0 ? ((crc << 1) ^ 0x31) : (crc << 1));
    }
  }
  return crc;
}

bool DecodeSht3xMeasurement(const std::uint8_t* frame, std::size_t length, Sht3xReading* out,
                            Sht3xError* error) {
  const auto scheitern = [error](Sht3xError grund) {
    if (error != nullptr) *error = grund;
    return false;
  };
  if (frame == nullptr || out == nullptr || length != kSht3xFrameSize) {
    return scheitern(Sht3xError::kChecksum);
  }
  if (Sht3xCrc8(frame, 2) != frame[2]) return scheitern(Sht3xError::kChecksum);
  if (Sht3xCrc8(frame + 3, 2) != frame[5]) return scheitern(Sht3xError::kChecksum);

  const std::uint16_t roh_temperatur =
      static_cast<std::uint16_t>((static_cast<std::uint16_t>(frame[0]) << 8) | frame[1]);
  const std::uint16_t roh_feuchte =
      static_cast<std::uint16_t>((static_cast<std::uint16_t>(frame[3]) << 8) | frame[4]);

  // Die beiden Formeln aus dem Datenblatt (4.13). 65535, nicht 65536 — der Endwert des
  // Wandlers gehoert zum Bereich.
  const double temperatur = -45.0 + 175.0 * (static_cast<double>(roh_temperatur) / 65535.0);
  double feuchte = 100.0 * (static_cast<double>(roh_feuchte) / 65535.0);

  if (temperatur < kSht3xMinTemperatureC || temperatur > kSht3xMaxTemperatureC) {
    return scheitern(Sht3xError::kOutOfRange);
  }
  // **Die Feuchte wird begrenzt, nicht verworfen.** Der Wandler kann bei gesaettigter Luft
  // rechnerisch ueber 100 % kommen; das ist eine Eigenschaft der Formel und kein Defekt.
  // Eine Messung wegzuwerfen, weil sie 100,3 % ergibt, hiesse den Node im Zelt genau dann
  // verstummen zu lassen, wenn die Feuchte interessant wird.
  if (feuchte < 0.0) feuchte = 0.0;
  if (feuchte > 100.0) feuchte = 100.0;

  out->temperature_c = temperatur;
  out->humidity_pct = feuchte;
  if (error != nullptr) *error = Sht3xError::kNone;
  return true;
}

}  // namespace motherplant
