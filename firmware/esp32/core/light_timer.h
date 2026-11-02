// Lokaler Lichtplan für den Fallback-Fall (Spec §36: "Light follows local timer").
//
// Bewusst einfacher als der Lichtplan des Hubs (backend/automation/lighting.py, WP-011c):
// kein Ramping, keine Phasen — ein Node ohne Hub kennt keine Grow-Phase mehr und soll auch
// keine erfinden. Er kennt nur eine feste Ein-/Ausschaltzeit, die vor dem Ausfall vom Hub
// mitgegeben wurde (WP-027b: Konfiguration über ein retained MQTT-Topic).
#pragma once

#include <cstdint>

namespace motherplant {

// Sekunden seit Mitternacht Ortszeit, [0, 86400). Die Umrechnung von Epoche auf Ortszeit
// ist Sache des Aufrufers (HAL-Schicht, WP-027b) — dieselbe Trennung wie
// GrowState.local_time im Backend, aus demselben Grund: eine feste Verdrahtung der
// Zeitzone in der Kernlogik liesse sich nicht mit einer einzigen Zahlenreihe testen.
class LocalLightTimer {
 public:
  LocalLightTimer(std::uint32_t on_seconds_of_day, std::uint32_t off_seconds_of_day)
      : on_(on_seconds_of_day % kSecondsPerDay), off_(off_seconds_of_day % kSecondsPerDay) {}

  // true, wenn das Licht bei dieser Tageszeit an sein soll. Deckt auch ein Fenster ab, das
  // über Mitternacht reicht (an 20:00, aus 08:00) — das ist der übliche Fall bei
  // Kurztagpflanzen und darf nicht als Sonderfall vergessen werden.
  bool ShouldBeOn(std::uint32_t now_seconds_of_day) const {
    const std::uint32_t now = now_seconds_of_day % kSecondsPerDay;
    if (on_ == off_) {
      // Entartetes Fenster: als "immer aus" behandelt, nicht als "immer an" — ein
      // Konfigurationsfehler soll die Pflanze nicht ins Dauerlicht schicken.
      return false;
    }
    if (on_ < off_) {
      return now >= on_ && now < off_;
    }
    // Fenster über Mitternacht.
    return now >= on_ || now < off_;
  }

 private:
  static constexpr std::uint32_t kSecondsPerDay = 86400;
  std::uint32_t on_;
  std::uint32_t off_;
};

}  // namespace motherplant
