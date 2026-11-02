// Nativer Test für die Fail-Safe-Zustandsmaschine (Spec §36, §37, ADR-0014).
//
// Prüft den Vertrag wörtlich: "IF no heartbeat from server > 60 sec -> activate fallback
// profile" — als Folge von Zeitstempeln, ohne WiFi, ohne MQTT, ohne echten Node.
#include "core/failsafe.h"
#include "test_framework.h"

using motherplant::FailSafeController;
using motherplant::NodeMode;

namespace {

void FreshNodeStartsInFallback() {
  // Ein Node, der gerade gebootet hat und den Hub noch nie gehört hat, ist nicht "normal",
  // nur weil noch keine Zeit verstrichen ist — er hat schlicht keine Grundlage für "normal".
  FailSafeController controller;
  controller.Poll(0);
  GM_CHECK(controller.IsFallbackActive());
}

void StaysNormalWithinTimeout() {
  FailSafeController controller(/*timeout_s=*/60);
  controller.OnHubHeartbeat(1000);
  controller.Poll(1059);  // 59 s seit dem letzten Heartbeat.
  GM_CHECK(controller.Mode() == NodeMode::kNormal);
}

void ActivatesFallbackExactlyAfterTimeout() {
  FailSafeController controller(/*timeout_s=*/60);
  controller.OnHubHeartbeat(1000);
  controller.Poll(1060);  // genau 60 s: noch nicht "> 60 sec".
  GM_CHECK(controller.Mode() == NodeMode::kNormal);
  controller.Poll(1061);  // 61 s: jetzt ist die Grenze aus §37 überschritten.
  GM_CHECK(controller.Mode() == NodeMode::kFallback);
}

void RecoversWhenHeartbeatResumes() {
  FailSafeController controller(/*timeout_s=*/60);
  controller.OnHubHeartbeat(1000);
  controller.Poll(2000);  // lange ohne Heartbeat -> Fallback.
  GM_CHECK(controller.IsFallbackActive());

  controller.OnHubHeartbeat(2001);  // Hub meldet sich wieder.
  controller.Poll(2005);
  GM_CHECK(controller.Mode() == NodeMode::kNormal);
}

void FallbackOutputsMatchSpecSection36() {
  const auto outputs_light_on = FailSafeController::ComputeFallbackOutputs(/*light_on=*/true);
  GM_CHECK(outputs_light_on.exhaust_active);
  GM_CHECK_EQ(outputs_light_on.exhaust_percent, 50);
  GM_CHECK(outputs_light_on.circulation_active);
  GM_CHECK_EQ(outputs_light_on.circulation_percent, 50);
  GM_CHECK(outputs_light_on.light_on);
  GM_CHECK(!outputs_light_on.irrigation_enabled);

  const auto outputs_light_off = FailSafeController::ComputeFallbackOutputs(/*light_on=*/false);
  GM_CHECK(!outputs_light_off.light_on);
  GM_CHECK(!outputs_light_off.irrigation_enabled);
}

// Ein Heartbeat, der (durch eine unsynchronisierte Uhr) in der Vergangenheit landet, darf
// keine negative bzw. riesige unsigned-Differenz erzeugen — das hätte fälschlich sofortigen
// Fallback ausgelöst oder (schlimmer) einen riesigen Wert, der den Timeout-Vergleich
// unterläuft.
void ClockGoingBackwardsDoesNotUnderflow() {
  FailSafeController controller(/*timeout_s=*/60);
  controller.OnHubHeartbeat(5000);
  controller.Poll(4000);  // now_s < last_heartbeat_s_
  GM_CHECK(controller.Mode() == NodeMode::kNormal);
}

}  // namespace

void RunFailSafeTests() {
  GM_RUN(FreshNodeStartsInFallback);
  GM_RUN(StaysNormalWithinTimeout);
  GM_RUN(ActivatesFallbackExactlyAfterTimeout);
  GM_RUN(RecoversWhenHeartbeatResumes);
  GM_RUN(FallbackOutputsMatchSpecSection36);
  GM_RUN(ClockGoingBackwardsDoesNotUnderflow);
}
