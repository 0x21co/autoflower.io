// Nativer Test für die Umrechnung des Substratfeuchte-Rohwerts (WP-160, Spec §14).
#include "core/soil_moisture.h"
#include "test_framework.h"

#include <cmath>

using motherplant::IsPlausibleRawReading;
using motherplant::SoilCalibration;
using motherplant::SoilMoisturePercent;

namespace {

// Zwei Stützstellen, wie sie an einem echten Exemplar bei 3,3 V herauskommen.
constexpr SoilCalibration kSensor{/*raw_dry=*/3000, /*raw_wet=*/1300};

double Prozent(int raw, const SoilCalibration& kalibrierung = kSensor) {
  double wert = -1.0;
  GM_CHECK(SoilMoisturePercent(raw, kalibrierung, &wert));
  return wert;
}

bool NaheBei(double wert, double erwartet) { return std::fabs(wert - erwartet) < 0.001; }

void DryAirIsZero() {
  GM_CHECK(NaheBei(Prozent(3000), 0.0));
}

void SubmergedIsHundred() {
  GM_CHECK(NaheBei(Prozent(1300), 100.0));
}

void HalfwayIsFifty() {
  GM_CHECK(NaheBei(Prozent(2150), 50.0));
}

void TheCurveRunsBackwards() {
  // Der eigentliche Fallstrick dieses Sensortyps: ein **kleinerer** Rohwert ist
  // **feuchter**. Wer hier eine gewöhnliche Skala annimmt, baut eine Anlage, die beim
  // Giessen trockener wird — und das fällt an echter Hardware erst auf, wenn jemand der
  // Zahl geglaubt hat.
  GM_CHECK(Prozent(1500) > Prozent(2500));
}

void OutsideTheCalibrationIsClampedNotDropped() {
  // Nasser als „im Wasser" und trockener als „an der Luft" gibt es nicht; ein Rohwert
  // knapp jenseits der Stützstelle ist Rauschen, kein Fehler.
  GM_CHECK(NaheBei(Prozent(3200), 0.0));
  GM_CHECK(NaheBei(Prozent(1000), 100.0));
}

void TheRailsAreWiringFaults() {
  // Ein offener Analogeingang oder ein Kurzschluss landet auf einem der beiden Anschläge.
  // Wer das misst, hat kein trockenes Substrat, sondern ein Verdrahtungsproblem — dann ist
  // Schweigen richtiger als „0 %".
  double wert = -1.0;
  GM_CHECK(!SoilMoisturePercent(0, kSensor, &wert));
  GM_CHECK(!SoilMoisturePercent(4095, kSensor, &wert));
  GM_CHECK(!IsPlausibleRawReading(0));
  GM_CHECK(!IsPlausibleRawReading(4095));
  GM_CHECK(IsPlausibleRawReading(1));
  GM_CHECK(IsPlausibleRawReading(4094));
}

void WithoutASpanNothingIsPublished() {
  // Der häufigste Abschreibfehler: beide Stützstellen gleich. Eine erfundene Vorgabe wäre
  // hier schlimmer als kein Wert.
  double wert = -1.0;
  GM_CHECK(!SoilMoisturePercent(2000, SoilCalibration{2000, 2000}, &wert));
}

void AMissingTargetIsAnErrorNotACrash() {
  GM_CHECK(!SoilMoisturePercent(2000, kSensor, nullptr));
}

}  // namespace

void RunSoilMoistureTests() {
  GM_RUN(DryAirIsZero);
  GM_RUN(SubmergedIsHundred);
  GM_RUN(HalfwayIsFifty);
  GM_RUN(TheCurveRunsBackwards);
  GM_RUN(OutsideTheCalibrationIsClampedNotDropped);
  GM_RUN(TheRailsAreWiringFaults);
  GM_RUN(WithoutASpanNothingIsPublished);
  GM_RUN(AMissingTargetIsAnErrorNotACrash);
}
