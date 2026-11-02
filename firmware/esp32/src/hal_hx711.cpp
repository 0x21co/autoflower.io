#include "hal_hx711.h"

#include <Arduino.h>

namespace motherplant::hal {

namespace {

// Wie lange auf „Daten bereit" gewartet wird. Der HX711 wandelt mit 10 Hz (Vorgabe) oder
// 80 Hz; 250 ms decken beide Fälle mit reichlich Luft ab und sind kurz genug, dass ein
// fehlender Sensor den Messtakt nicht sichtbar ausbremst.
constexpr unsigned long kReadyTimeoutMs = 250;

// 25 Taktflanken: 24 Datenbits plus eine, die für die **nächste** Messung Kanal A mit
// Verstärkung 128 wählt. Das ist die Betriebsart, in der eine Wägezellen-Vollbrücke gelesen
// wird; 26 wären Kanal A mit 64, 27 der Kanal B.
constexpr int kPulses = 25;

}  // namespace

void SetupLoadCell(const NodeConfig& config) {
  if (!config.weight_enabled) return;
  pinMode(config.weight_sck_pin, OUTPUT);
  // **Pull-up am Dateneingang.** Ohne ihn schwebt die Leitung, wenn kein HX711 dranhängt,
  // und der Node liest zufällige Bits statt zu merken, dass nichts da ist.
  pinMode(config.weight_dout_pin, INPUT_PULLUP);
  digitalWrite(config.weight_sck_pin, LOW);
}

bool ReadLoadCellRaw(const NodeConfig& config, long* raw) {
  if (raw == nullptr || !config.weight_enabled) return false;

  const unsigned long begonnen = millis();
  while (digitalRead(config.weight_dout_pin) == HIGH) {
    if (millis() - begonnen > kReadyTimeoutMs) return false;
    delay(1);
  }

  std::uint32_t wert = 0;
  // **Ohne Unterbrechung.** Bleibt SCK länger als 60 µs high, setzt sich der HX711 zurück
  // und liefert Unsinn — und auf einem ESP32 mit laufendem WLAN kommt eine Unterbrechung
  // genau dazwischen. Die 25 Flanken dauern zusammen wenige Dutzend Mikrosekunden; so lange
  // die Unterbrechungen zu sperren ist billiger als jede zweite Messung wegzuwerfen.
  //
  // Der Median in `core/load_cell.h` fängt trotzdem ab, was hier durchrutscht: ganz
  // ausschliessen lässt es sich nicht, weil der ESP32 auf dem zweiten Kern weiterläuft.
  noInterrupts();
  for (int i = 0; i < kPulses; ++i) {
    digitalWrite(config.weight_sck_pin, HIGH);
    delayMicroseconds(1);
    if (i < 24) {
      wert = (wert << 1) | (digitalRead(config.weight_dout_pin) == HIGH ? 1U : 0U);
    }
    digitalWrite(config.weight_sck_pin, LOW);
    delayMicroseconds(1);
  }
  interrupts();

  // 24 Bit im Zweierkomplement auf 32 Bit erweitern. Ohne das wäre jede Last unterhalb des
  // Nullpunkts ein Wert nahe 16 Millionen — eine leere Waage sähe damit aus wie eine
  // überladene.
  if (wert & 0x800000U) wert |= 0xFF000000U;
  *raw = static_cast<long>(static_cast<std::int32_t>(wert));
  return true;
}

}  // namespace motherplant::hal
