#include "core/load_cell.h"

#include <algorithm>

namespace motherplant {

long MedianRawReading(long* values, std::size_t count) {
  if (values == nullptr || count == 0) return 0;
  // `nth_element` statt `sort`: es genügt, das mittlere Element an seinen Platz zu bringen.
  std::nth_element(values, values + count / 2, values + count);
  return values[count / 2];
}

bool WeightKilograms(long raw, const LoadCellCalibration& calibration, double* kilograms) {
  if (kilograms == nullptr || !IsPlausibleLoadCellReading(raw)) {
    return false;
  }
  if (!IsCalibrated(calibration)) {
    // Untariert oder ohne bekanntes Gewicht. Ohne beides gibt es keine Umrechnung — und
    // eine Vorgabe zu erfinden hiesse, eine Zahl auszugeben, die niemand gemessen hat.
    return false;
  }
  const double spanne = static_cast<double>(calibration.raw_known - calibration.raw_zero);
  const double anteil = static_cast<double>(raw - calibration.raw_zero) / spanne;
  *kilograms = anteil * calibration.known_kg;
  return true;
}

}  // namespace motherplant
