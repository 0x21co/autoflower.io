// Nativer Test für den lokalen Lichtplan im Fallback-Fall (Spec §36).
#include "core/light_timer.h"
#include "test_framework.h"

using motherplant::LocalLightTimer;

namespace {

void OnWithinSameDayWindow() {
  LocalLightTimer timer(/*on=*/6 * 3600, /*off=*/18 * 3600);  // 06:00–18:00
  GM_CHECK(!timer.ShouldBeOn(5 * 3600));       // 05:00 — noch aus
  GM_CHECK(timer.ShouldBeOn(6 * 3600));         // 06:00 — an
  GM_CHECK(timer.ShouldBeOn(12 * 3600));        // Mittag — an
  GM_CHECK(!timer.ShouldBeOn(18 * 3600));       // 18:00 — schon wieder aus
  GM_CHECK(!timer.ShouldBeOn(23 * 3600));       // 23:00 — aus
}

void WindowSpanningMidnight() {
  LocalLightTimer timer(/*on=*/20 * 3600, /*off=*/8 * 3600);  // 20:00–08:00 (Kurztag)
  GM_CHECK(timer.ShouldBeOn(21 * 3600));        // 21:00 — an
  GM_CHECK(timer.ShouldBeOn(0));                 // Mitternacht — an
  GM_CHECK(timer.ShouldBeOn(7 * 3600 + 3599));   // 07:59:59 — an
  GM_CHECK(!timer.ShouldBeOn(8 * 3600));         // 08:00 — aus
  GM_CHECK(!timer.ShouldBeOn(12 * 3600));        // Mittag — aus
}

void DegenerateWindowMeansAlwaysOff() {
  // on == off ist ein Konfigurationsfehler, kein "24 Stunden an". Ein Node ohne Hub soll bei
  // einer widersprüchlichen Einstellung nicht die Pflanze ins Dauerlicht schicken.
  LocalLightTimer timer(/*on=*/6 * 3600, /*off=*/6 * 3600);
  GM_CHECK(!timer.ShouldBeOn(6 * 3600));
  GM_CHECK(!timer.ShouldBeOn(0));
  GM_CHECK(!timer.ShouldBeOn(23 * 3600));
}

}  // namespace

void RunLightTimerTests() {
  GM_RUN(OnWithinSameDayWindow);
  GM_RUN(WindowSpanningMidnight);
  GM_RUN(DegenerateWindowMeansAlwaysOff);
}
