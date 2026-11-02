// Rohwert eines kapazitiven Substratfeuchte-Sensors in Prozent (WP-160, Spec §14).
//
// **Warum das hier steht und nicht in main.cpp.** Wie bei failsafe.h und light_timer.h
// (ADR-0014): das ist die Logik, die falsch sein kann, und sie ist ohne Arduino nativ
// prüfbar. In main.cpp bliebe sie ungetestet — und eine falsche Kalibrierkurve fällt an
// echter Hardware erst auf, wenn jemand einer Zahl geglaubt hat.
//
// **Ein kapazitiver Sensor misst verkehrt herum.** Trocken ist der Rohwert **hoch**
// (hohe Spannung), nass ist er niedrig. Deshalb rechnet die Umsetzung mit zwei
// Stützstellen statt mit einer Skala: welcher Wert grösser ist, entscheidet die
// Kalibrierung, nicht dieser Code.
#pragma once

#include <cstdint>

namespace motherplant {

// Die beiden gemessenen Stützstellen dieses Exemplars.
//
// **Sie gehören zum einzelnen Sensor, nicht zum Sensortyp.** Zwei Platinen derselben
// Charge liegen um mehrere hundert Zähler auseinander; eine Vorgabe im Code wäre für jedes
// Exemplar ausser einem falsch. Gemessen wird an der Luft (`raw_dry`) und im Wasser bis zur
// Markierung (`raw_wet`) — siehe docs/DEVELOPMENT.md.
struct SoilCalibration {
  int raw_dry = 0;
  int raw_wet = 0;
};

// Der Wertebereich des ESP32-ADC bei 12 Bit.
inline constexpr int kAdcMin = 0;
inline constexpr int kAdcMax = 4095;

// Ob ein Rohwert überhaupt von einem angeschlossenen Sensor stammen kann.
//
// **Genau die beiden Anschläge gelten als unplausibel**, und das ist keine Willkür: ein
// offener Analogeingang zieht auf einen der beiden Ränder, ein Kurzschluss nach GND oder
// 3V3 ebenfalls. Ein echter Sensor an 3,3 V bleibt zwischen etwa 1300 und 3000 Zählern und
// erreicht keinen Anschlag. Wer einen dieser Werte misst, hat kein trockenes Substrat,
// sondern ein Verdrahtungsproblem — und dann ist Schweigen richtiger als „0 %".
constexpr bool IsPlausibleRawReading(int raw) { return raw > kAdcMin && raw < kAdcMax; }

// Rechnet einen Rohwert in Prozent um. `false` heisst: dieser Wert wird nicht
// veröffentlicht.
//
// **Nicht veröffentlichen statt schätzen** — dieselbe Haltung wie beim DHT in main.cpp: der
// Hub erkennt einen ausbleibenden Wert als Stille, eine erfundene Zahl erkennt er nicht.
//
// Werte ausserhalb der Kalibrierung werden auf 0 bzw. 100 begrenzt, nicht verworfen:
// nasser als „im Wasser" und trockener als „an der Luft" gibt es nicht, und ein Rohwert
// knapp jenseits der Stützstelle ist Messrauschen, kein Fehler.
inline bool SoilMoisturePercent(int raw, const SoilCalibration& calibration, double* percent) {
  if (percent == nullptr || !IsPlausibleRawReading(raw)) {
    return false;
  }
  const int spanne = calibration.raw_dry - calibration.raw_wet;
  if (spanne == 0) {
    // Unkalibriert oder falsch abgeschrieben. Ohne Spanne gibt es keine Umrechnung — und
    // eine Vorgabe zu erfinden hiesse, eine Zahl auszugeben, die niemand gemessen hat.
    return false;
  }
  const double anteil = static_cast<double>(calibration.raw_dry - raw) / spanne;
  const double begrenzt = anteil < 0.0 ? 0.0 : (anteil > 1.0 ? 1.0 : anteil);
  *percent = begrenzt * 100.0;
  return true;
}

}  // namespace motherplant
