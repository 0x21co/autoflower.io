// Fail-Safe-Zustandsmaschine für den Grow Node (Spec §36, §37).
//
// Kein Arduino.h, kein WiFi, kein MQTT-Client: reine Zustandsrechnung. Zeit kommt als
// Parameter (Sekunden seit Systemstart oder Epoche, konsistent innerhalb eines Aufrufers),
// nie aus einer eigenen Uhr — dasselbe Prinzip wie backend/core/clock.py, aus demselben
// Grund: ohne diese Trennung ist ein 60-Sekunden-Timeout nicht in einer Sekunde testbar.
#pragma once

#include <cstdint>

namespace motherplant {

enum class NodeMode {
  // Hub-Heartbeat (grow/{grow}/hub/status) kam innerhalb des Timeouts an.
  kNormal,
  // Timeout überschritten: Fallback-Profil nach §36 ist aktiv.
  kFallback,
};

// Rein rechnerisches Ausgangsprofil für den Fallback-Fall. Werte entsprechen wörtlich
// Spec §36: Abluft und Umluft auf 50 %, Licht folgt dem lokalen Zeitplan (siehe
// light_timer.h), Bewässerung ist gesperrt — ein Node ohne Hub darf nicht giessen, weil
// niemand mehr eine Tages-/Mengengrenze durchsetzt (§35).
struct FallbackOutputs {
  bool exhaust_active = false;
  std::uint8_t exhaust_percent = 0;
  bool circulation_active = false;
  std::uint8_t circulation_percent = 0;
  bool light_on = false;
  bool irrigation_enabled = false;
};

// Konstruiert mit dem Timeout aus §37 (Standard 60 s, konfigurierbar — dieselbe Zahl wie
// `Node.heartbeat_timeout_s` im Backend, aber eine eigene Kopie: der Node kennt den Hub
// nicht über die Datenbank, sondern über sein eigenes Zeitfenster).
class FailSafeController {
 public:
  explicit FailSafeController(std::uint32_t timeout_s = 60) : timeout_s_(timeout_s) {}

  // Vom MQTT-Handler bei jeder Nachricht auf grow/{grow}/hub/status aufzurufen.
  void OnHubHeartbeat(std::uint32_t now_s) { last_heartbeat_s_ = now_s; heartbeat_seen_ = true; }

  // Regelmässig aus der Hauptschleife aufzurufen (z. B. jede Sekunde). Wertet aus, ob der
  // Timeout überschritten ist, und aktualisiert den Modus. Vor dem ersten Heartbeat gilt
  // kFallback: ein Node, der frisch startet und den Hub noch nie gehört hat, darf sich nicht
  // für „normal" halten, nur weil noch keine Zeit verstrichen ist.
  void Poll(std::uint32_t now_s) {
    if (!heartbeat_seen_) {
      mode_ = NodeMode::kFallback;
      return;
    }
    const std::uint32_t elapsed = now_s >= last_heartbeat_s_ ? now_s - last_heartbeat_s_ : 0;
    mode_ = elapsed > timeout_s_ ? NodeMode::kFallback : NodeMode::kNormal;
  }

  NodeMode Mode() const { return mode_; }
  bool IsFallbackActive() const { return mode_ == NodeMode::kFallback; }

  // Das Ausgangsprofil für den Fallback-Fall. `light_on` kommt von aussen (aus dem lokalen
  // Lichtplan, siehe light_timer.h) — die Fail-Safe-Logik kennt keine Tageszeit, das ist
  // eine bewusst andere Zuständigkeit.
  static FallbackOutputs ComputeFallbackOutputs(bool light_on) {
    FallbackOutputs outputs;
    outputs.exhaust_active = true;
    outputs.exhaust_percent = 50;
    outputs.circulation_active = true;
    outputs.circulation_percent = 50;
    outputs.light_on = light_on;
    outputs.irrigation_enabled = false;
    return outputs;
  }

 private:
  std::uint32_t timeout_s_;
  std::uint32_t last_heartbeat_s_ = 0;
  bool heartbeat_seen_ = false;
  NodeMode mode_ = NodeMode::kFallback;
};

}  // namespace motherplant
