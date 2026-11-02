// GPIO/PWM/0–10-V-Ansteuerung. Nur Kompilierbarkeit ist bis F-004 geprüft — Arduino.h macht
// den Header nativ nicht testbar (ADR-0014); die Logik hier ist bewusst so dünn wie möglich,
// damit möglichst wenig ungetesteter Code übrigbleibt.
#pragma once

#include "core/node_config.h"

namespace motherplant::hal {

// Initialisiert Pin-Modi und PWM-Kanäle für die konfigurierten Kanäle.
//
// **Null Kanäle sind ein gültiger Zustand** (WP-166a.5): ein reiner Sensor-Node hat keine
// Aktoren, und dann ist hier schlicht nichts zu tun.
void SetupActuators(const NodeConfig& config);

// Setzt einen Kanal auf power/percent. percent wird auf [0, 100] begrenzt — ein Aufrufer, der
// versehentlich 130 % schickt, soll keinen undefinierten Tastgrad erzeugen. Bei einem Relais
// zählt nur `power`.
void ApplyChannel(const ActuatorChannelConfig& channel, bool power, double percent);

}  // namespace motherplant::hal
