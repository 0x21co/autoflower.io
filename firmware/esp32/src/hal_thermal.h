// Die MLX90640-Thermalkamera am I2C-Bus (WP-248).
//
// Nur Kompilierbarkeit ist geprüft — Arduino.h/Wire.h machen den Header nativ nicht
// testbar (ADR-0014, wie hal_hx711.h). Was hier passiert, ist bewusst dünn: Auslesen und
// Weiterreichen der bereits kalibrierten °C-Werte der Adafruit-Bibliothek (die die
// Melexis-Referenzformel mitbringt, CLAUDE.md §5 — „eine Abhängigkeit für zwanzig Zeilen,
// die man selbst schreiben könnte, ist die schlechtere Wahl", hier gilt das umgekehrt:
// die Formel ist **kein** Zwanzig-Zeilen-Fall). Alles, was daran falsch sein kann
// (Matrixlänge, Plausibilität), prüft `observations/thermal.py` auf der Cloud-Seite
// (WP-247) — hier wird nichts bewertet, nur gelesen.
#pragma once

#include <cstddef>

#include "core/node_config.h"

namespace motherplant::hal {

// 32×24 Pixel — dieselben Konstanten wie `observations/models.py::MLX90640_ROWS/COLS`
// auf der Cloud-Seite (WP-247). Zwei Quellen derselben Zahl wären ein WP-247-artiges
// Auseinanderdriften; sie stehen hier nur, weil die Firmware keinen Weg hat, sie von dort
// zu importieren — die Cloud-Seite ist die Wahrheit, hier ist es eine feste Sensoreigenschaft.
inline constexpr std::size_t kThermalRows = 24;
inline constexpr std::size_t kThermalCols = 32;
inline constexpr std::size_t kThermalPixelCount = kThermalRows * kThermalCols;

// Richtet die Kamera am bereits gestarteten `Wire`-Bus ein (`ApplyConfigToHardware()`
// ruft `Wire.begin()` vorher auf, gemeinsam mit einem eventuellen SHT3x). Tut nichts,
// wenn keine Kamera konfiguriert ist oder `begin()` fehlschlägt — der Fehlerfall zeigt
// sich beim ersten `ReadThermalFrame()`, nicht hier (derselbe Grund wie beim Kamera-
// Konstruktor: `setup()` darf nicht auf Hardware warten, WP-176).
void SetupThermalCamera();

// Liest **einen** Rahmen (`kThermalPixelCount` kalibrierte °C-Werte, zeilenweise) in
// `out`. `false`, wenn keine Kamera eingerichtet ist oder das Lesen fehlschlägt — dann
// bleibt `out` unverändert, der Aufrufer sendet in dem Fall nichts.
//
// **Blockierend, mit Frist durch die Bibliothek selbst** (nicht durch uns): `getFrame()`
// wartet auf zwei Teilbilder vom Sensor, bei der hier eingestellten Bildrate deutlich
// unter einer Sekunde — weit innerhalb des Hardware-Watchdogs (`kHardwareWatchdogTimeoutS`,
// main.cpp). Die genaue Zeit ist am 2026-09-09 noch nicht an echter Hardware gemessen
// (WP-248); sollte sie zu lang werden, ist `MLX90640_4_HZ` in hal_thermal.cpp die Stelle.
bool ReadThermalFrame(float* out, std::size_t count);

}  // namespace motherplant::hal
