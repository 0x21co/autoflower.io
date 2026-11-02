// Rohwert einer Wägezelle am HX711 in Kilogramm (WP-175, Spec §7, §14).
//
// **Warum das hier steht und nicht in main.cpp.** Wie bei soil_moisture.h (ADR-0014): das
// ist die Logik, die falsch sein kann, und sie ist ohne Arduino nativ prüfbar. Eine falsche
// Kalibrierkurve fällt an echter Hardware erst auf, wenn jemand einer Zahl geglaubt hat —
// und bei einer Waage glaubt man ihr sofort, weil eine Zahl in Kilogramm plausibel aussieht,
// auch wenn sie es nicht ist.
//
// **Der HX711 hängt nicht am ADC des ESP32.** Er bringt seinen eigenen 24-Bit-Wandler mit
// und spricht über zwei gewöhnliche Digitalpins. Die ADC1-Regel aus WP-166a gilt hier also
// nicht — dafür braucht DOUT einen eingangs- und SCK einen ausgangsfähigen Pin.
#pragma once

#include <cstddef>
#include <cstdint>

namespace motherplant {

// Der Wertebereich des HX711: 24 Bit im Zweierkomplement.
inline constexpr long kHx711Min = -8388608L;  // 0x800000
inline constexpr long kHx711Max = 8388607L;   // 0x7FFFFF

// Wie viele Einzelmessungen höchstens in den Median gehen. Mehr als neun bringt nichts und
// kostet Zeit: eine Messung dauert rund 12 ms (HX711 bei 80 Hz).
inline constexpr std::size_t kMaxLoadCellSamples = 9;

// Die beiden gemessenen Punkte dieser Waage.
//
// **Anders als beim Feuchtesensor sind das nicht zwei Stützstellen derselben Grösse**,
// sondern ein Nullpunkt und ein bekanntes Gewicht: `raw_zero` ist der Rohwert der leeren
// Waage, `raw_known` der Rohwert mit `known_kg` darauf. Alles dazwischen und darüber wird
// linear gerechnet — eine Wägezelle ist im zulässigen Bereich linear, und ausserhalb hat
// sie ohnehin nichts verloren.
struct LoadCellCalibration {
  long raw_zero = 0;
  long raw_known = 0;
  double known_kg = 0.0;
};

// Ob ein Rohwert überhaupt von einer angeschlossenen Zelle stammen kann.
//
// **Die beiden Anschläge gelten als unplausibel**, und das ist keine Willkür: ein nicht
// angeschlossener HX711 liefert dauerhaft einen der beiden Ränder, ebenso einer, dessen
// Brücke unvollständig ist. Genau das passiert, wenn jemand **eine einzelne Halbbrücke**
// anschliesst statt vier zu einer vollen Brücke zu verschalten — und ein Anschlagwert ist
// dann die ehrlichere Auskunft als „0,0 kg".
constexpr bool IsPlausibleLoadCellReading(long raw) { return raw > kHx711Min && raw < kHx711Max; }

// Der Median von `count` Rohwerten. `values` wird dabei umsortiert.
//
// **Median, nicht Mittelwert, und das ist der Punkt.** Der HX711 wird per Bitbanging
// gelesen; hält SCK länger als 60 µs high, setzt sich der Chip zurück und liefert Unsinn.
// Auf einem ESP32 mit laufendem WLAN passiert das gelegentlich — ein einzelner Ausreisser
// zieht einen Mittelwert mit, einen Median nicht.
//
// Bei `count == 0` ist das Ergebnis 0; der Aufrufer prüft ohnehin auf Plausibilität.
long MedianRawReading(long* values, std::size_t count);

// Rechnet einen Rohwert in Kilogramm um. `false` heisst: dieser Wert wird nicht
// veröffentlicht.
//
// **Nicht veröffentlichen statt schätzen** — dieselbe Haltung wie beim DHT und beim
// Feuchtesensor: der Hub erkennt einen ausbleibenden Wert als Stille, eine erfundene Zahl
// erkennt er nicht.
//
// **Negative Werte werden nicht abgeschnitten.** Eine leicht negative Anzeige heisst, dass
// seit dem Tarieren etwas von der Waage genommen wurde oder die Zelle driftet — beides will
// man sehen. Auf 0 zu klemmen würde eine verstellte Waage wie eine leere aussehen lassen.
bool WeightKilograms(long raw, const LoadCellCalibration& calibration, double* kilograms);

// Ob die Kalibrierung überhaupt eine Umrechnung erlaubt.
constexpr bool IsCalibrated(const LoadCellCalibration& calibration) {
  return calibration.raw_known != calibration.raw_zero && calibration.known_kg > 0.0;
}

}  // namespace motherplant
