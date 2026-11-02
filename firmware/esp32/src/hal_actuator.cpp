#include "hal_actuator.h"

#include <Arduino.h>

namespace motherplant::hal {

namespace {
constexpr int kPwmFrequencyHz = 5000;
constexpr int kPwmResolutionBits = 8;  // 0–255 Tastgrad
constexpr double kPwmMaxDuty = 255.0;
}  // namespace

void SetupActuators(const NodeConfig& config) {
  for (std::size_t i = 0; i < config.actuator_count; ++i) {
    const ActuatorChannelConfig& channel = config.actuators[i];
    switch (channel.kind) {
      case ActuatorChannelConfig::Kind::kRelay:
        pinMode(channel.pin, OUTPUT);
        digitalWrite(channel.pin, LOW);
        break;
      case ActuatorChannelConfig::Kind::kPwm:
      case ActuatorChannelConfig::Kind::kAnalog10V:
        // 0–10-V-Kanäle nutzen dieselbe ledc-Ansteuerung wie PWM — die Umsetzung auf eine
        // Spannung 0–10 V passiert auf einer externen Platine (Tiefpass + Verstärker); die
        // Firmware kennt nur den Tastgrad, nicht die resultierende Spannung.
        ledcSetup(channel.ledc_channel, kPwmFrequencyHz, kPwmResolutionBits);
        ledcAttachPin(channel.pin, channel.ledc_channel);
        ledcWrite(channel.ledc_channel, 0);
        break;
    }
  }
}

void ApplyChannel(const ActuatorChannelConfig& channel, bool power, double percent) {
  const double clamped = percent < 0.0 ? 0.0 : (percent > 100.0 ? 100.0 : percent);
  switch (channel.kind) {
    case ActuatorChannelConfig::Kind::kRelay:
      digitalWrite(channel.pin, power ? HIGH : LOW);
      break;
    case ActuatorChannelConfig::Kind::kPwm:
    case ActuatorChannelConfig::Kind::kAnalog10V: {
      const uint32_t duty = power ? static_cast<uint32_t>(clamped * kPwmMaxDuty / 100.0) : 0;
      ledcWrite(channel.ledc_channel, duty);
      break;
    }
  }
}

}  // namespace motherplant::hal
