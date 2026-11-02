// Nativer Test der Waegezellen-Umrechnung (WP-175, Spec §7, §14).
//
// Geprueft wird vor allem, was **stillschweigend** falsch waere: eine untarierte Waage, die
// trotzdem eine Zahl ausgibt, ein einzelner Ausreisser, der den Wert mitzieht, und ein
// Anschlagwert, der wie „nichts drauf" aussieht.
#include "core/load_cell.h"
#include "test_framework.h"

#include <cmath>

using motherplant::IsCalibrated;
using motherplant::IsPlausibleLoadCellReading;
using motherplant::kHx711Max;
using motherplant::kHx711Min;
using motherplant::LoadCellCalibration;
using motherplant::MedianRawReading;
using motherplant::WeightKilograms;

namespace {

// Vier 50-kg-Halbbruecken zu einer Vollbruecke verschaltet, tariert und mit 10 kg geeicht —
// Zahlen in der Groessenordnung, die ein HX711 bei Verstaerkung 128 wirklich liefert.
constexpr LoadCellCalibration kWaage{/*raw_zero=*/120000, /*raw_known=*/320000,
                                     /*known_kg=*/10.0};

double Kilo(long raw, const LoadCellCalibration& kalibrierung = kWaage) {
  double wert = -1.0;
  GM_CHECK(WeightKilograms(raw, kalibrierung, &wert));
  return wert;
}

bool NaheBei(double wert, double erwartet) { return std::fabs(wert - erwartet) < 0.001; }

void EmptyIsZero() {
  GM_CHECK(NaheBei(Kilo(120000), 0.0));
}

void TheKnownWeightComesBackOut() {
  GM_CHECK(NaheBei(Kilo(320000), 10.0));
}

void HalfwayIsHalfTheWeight() {
  GM_CHECK(NaheBei(Kilo(220000), 5.0));
}

void BeyondTheKnownWeightItKeepsCounting() {
  // Eine Waegezelle ist im zulaessigen Bereich linear; ueber dem Eichgewicht zu klemmen
  // hiesse, eine volle Waage wie eine halb volle aussehen zu lassen.
  GM_CHECK(NaheBei(Kilo(520000), 20.0));
}

void NegativeIsNotClampedAway() {
  // Eine leicht negative Anzeige heisst: seit dem Tarieren wurde etwas heruntergenommen,
  // oder die Zelle driftet. Beides will man sehen — auf 0 zu klemmen liesse eine
  // verstellte Waage wie eine leere aussehen.
  GM_CHECK(Kilo(100000) < 0.0);
}

void WithoutCalibrationNothingIsPublished() {
  // **Dieselbe Haltung wie beim Feuchtesensor**: der Hub erkennt einen ausbleibenden Wert
  // als Stille, eine erfundene Zahl erkennt er nicht.
  double wert = -1.0;
  GM_CHECK(!WeightKilograms(200000, LoadCellCalibration{}, &wert));
  GM_CHECK(!WeightKilograms(200000, LoadCellCalibration{100, 100, 10.0}, &wert));
  GM_CHECK(!WeightKilograms(200000, LoadCellCalibration{100, 200, 0.0}, &wert));
  GM_CHECK(!IsCalibrated(LoadCellCalibration{}));
  GM_CHECK(IsCalibrated(kWaage));
}

void TheRailsAreWiringFaults() {
  // Ein nicht angeschlossener HX711 liefert dauerhaft einen Rand — ebenso einer, dessen
  // Bruecke unvollstaendig ist. Genau das passiert, wenn jemand **eine einzelne
  // Halbbruecke** anschliesst, statt vier zu einer Vollbruecke zu verschalten.
  double wert = -1.0;
  GM_CHECK(!WeightKilograms(kHx711Min, kWaage, &wert));
  GM_CHECK(!WeightKilograms(kHx711Max, kWaage, &wert));
  GM_CHECK(!IsPlausibleLoadCellReading(kHx711Min));
  GM_CHECK(!IsPlausibleLoadCellReading(kHx711Max));
  GM_CHECK(IsPlausibleLoadCellReading(0));
}

void AMissingTargetIsAnErrorNotACrash() {
  GM_CHECK(!WeightKilograms(200000, kWaage, nullptr));
}

void TheMedianIgnoresOneOutlier() {
  // **Der eigentliche Grund fuer den Median.** Haelt SCK laenger als 60 µs high, setzt sich
  // der HX711 zurueck und liefert Unsinn; auf einem ESP32 mit laufendem WLAN passiert das
  // gelegentlich. Ein Mittelwert wuerde mitgezogen — hier waere er bei rund 1,9 Millionen.
  long werte[] = {200000, 201000, 8388607, 199500, 200500};
  const long median = MedianRawReading(werte, 5);
  GM_CHECK(median >= 199500 && median <= 201000);
}

void TheMedianOfOneIsThatOne() {
  long werte[] = {12345};
  GM_CHECK_EQ(MedianRawReading(werte, 1), 12345L);
}

void AnEmptySeriesDoesNotCrash() {
  GM_CHECK_EQ(MedianRawReading(nullptr, 0), 0L);
  long werte[] = {1};
  GM_CHECK_EQ(MedianRawReading(werte, 0), 0L);
}

}  // namespace

void RunLoadCellTests() {
  GM_RUN(EmptyIsZero);
  GM_RUN(TheKnownWeightComesBackOut);
  GM_RUN(HalfwayIsHalfTheWeight);
  GM_RUN(BeyondTheKnownWeightItKeepsCounting);
  GM_RUN(NegativeIsNotClampedAway);
  GM_RUN(WithoutCalibrationNothingIsPublished);
  GM_RUN(TheRailsAreWiringFaults);
  GM_RUN(AMissingTargetIsAnErrorNotACrash);
  GM_RUN(TheMedianIgnoresOneOutlier);
  GM_RUN(TheMedianOfOneIsThatOne);
  GM_RUN(AnEmptySeriesDoesNotCrash);
}
