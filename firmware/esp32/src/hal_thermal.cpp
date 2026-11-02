#include "hal_thermal.h"

#include <Adafruit_MLX90640.h>
#include <Arduino.h>

#include <cmath>

namespace motherplant::hal {

namespace {

Adafruit_MLX90640 g_mlx;
bool g_bereit = false;

}  // namespace

void SetupThermalCamera() {
  g_bereit = false;
  // **Adresse und Bus fest** — `MLX90640_I2CADDR_DEFAULT` (0x33) ist die einzige Adresse,
  // die dieser Sensor kennt (kein Adresspin am Modul); `&Wire` ist derselbe Bus, den
  // `ApplyConfigToHardware()` gerade gestartet hat.
  if (!g_mlx.begin(MLX90640_I2CADDR_DEFAULT, &Wire)) {
    Serial.println("Thermal: MLX90640 antwortet nicht — Verkabelung/Adresse pruefen");
    return;
  }
  // **CHESS statt INTERLEAVED** und **4 Hz**: die von Adafruits eigenem Beispiel
  // empfohlene Kombination fuer ruhige Motive (weniger Bewegungsartefakte als
  // INTERLEAVED). Eine erste, dokumentierte Annahme — am 2026-09-09 noch nicht an
  // echter Hardware verglichen (WP-248); die Wahl hat keinen Einfluss auf die
  // Kalibrierung selbst, nur auf Rauschen/Tempo des Auslesens.
  g_mlx.setMode(MLX90640_CHESS);
  g_mlx.setResolution(MLX90640_ADC_18BIT);
  g_mlx.setRefreshRate(MLX90640_4_HZ);
  g_bereit = true;
  Serial.printf("Thermal: MLX90640 bereit, Seriennummer %04X%04X%04X\n", g_mlx.serialNumber[0],
                g_mlx.serialNumber[1], g_mlx.serialNumber[2]);
}

bool ReadThermalFrame(float* out, std::size_t count) {
  if (out == nullptr || count != kThermalPixelCount || !g_bereit) return false;
  // `getFrame()` gibt bei Erfolg 0 zurueck, sonst einen negativen Fehlercode
  // (Adafruit_MLX90640.h dokumentiert das nicht im Detail — dieselbe Kalibrierbibliothek,
  // die die Melexis-API direkt durchreicht).
  if (g_mlx.getFrame(out) != 0) return false;

  // **Kein Qualitätsurteil — eine Transportvoraussetzung.** Das Melexis-Datenblatt
  // dokumentiert je Exemplar einzelne „broken pixels"; deren kalibrierter Wert kann NaN
  // oder Unendlich sein. `JsonNumber()` (core/json.cpp) formatiert das als `nan`/`inf` —
  // kein gueltiges JSON-Token, und die ganze Aufnahme waere unlesbar statt nur der eine
  // Pixel (am 2026-09-09 an echter Hardware genau so aufgetreten: HTTP 422, WP-248). Die
  // eigentliche Bewertung „ist diese Aufnahme brauchbar" bleibt serverseitig
  // (`observations/thermal.py`) — hier wird nur sichergestellt, dass ueberhaupt eine
  // Zahl ankommt, die als Zahl uebertragbar ist.
  std::size_t unbrauchbar = 0;
  double summe = 0.0;
  std::size_t brauchbar = 0;
  for (std::size_t i = 0; i < count; ++i) {
    if (std::isfinite(out[i])) {
      summe += out[i];
      ++brauchbar;
    } else {
      ++unbrauchbar;
    }
  }
  if (unbrauchbar == 0) return true;
  if (brauchbar == 0) return false;  // Kein einziger brauchbarer Pixel — kein Rahmen.

  const float mittel = static_cast<float>(summe / static_cast<double>(brauchbar));
  for (std::size_t i = 0; i < count; ++i) {
    if (!std::isfinite(out[i])) out[i] = mittel;
  }
  Serial.printf("Thermal: %u von %u Pixeln unbrauchbar (NaN/Inf), durch den Mittelwert der "
                "uebrigen ersetzt.\n",
                static_cast<unsigned>(unbrauchbar), static_cast<unsigned>(count));
  return true;
}

}  // namespace motherplant::hal
