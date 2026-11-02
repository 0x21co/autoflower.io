// Nativer Test für die MQTT-Nutzlasten aus docs/MQTT.md.
#include "core/mqtt_codec.h"
#include "test_framework.h"

using motherplant::BuildDeviceStatePayload;
using motherplant::BuildMeasurementsPayload;
using motherplant::BuildStatusPayload;
using motherplant::ParseOtaCommand;
using motherplant::ParseSetCommand;

namespace {

void BuildsMeasurementsWithoutTimestampWhenNoneGiven() {
  const auto payload = BuildMeasurementsPayload({{"temperature", 25.4}, {"humidity", 57.8}});
  GM_CHECK(payload == "{\"measurements\":{\"temperature\":25.4,\"humidity\":57.8}}");
}

void BuildsMeasurementsWithTimestampWhenGiven() {
  const auto payload =
      BuildMeasurementsPayload({{"co2", 618.0}}, "2026-09-14T14:42:17Z");
  GM_CHECK(payload ==
           "{\"timestamp\":\"2026-09-14T14:42:17Z\",\"measurements\":{\"co2\":618}}");
}

void BuildsStatusPayload() {
  const auto payload = BuildStatusPayload(84213, "1.4.3", -61, 142000);
  GM_CHECK(payload == "{\"uptime_s\":84213,\"firmware\":\"1.4.3\",\"rssi\":-61,\"free_heap\":142000}");
}

void BuildsDeviceStatePayloadWithoutPowerMeasurement() {
  const auto payload = BuildDeviceStatePayload(true, 47.0);
  GM_CHECK(payload == "{\"power\":true,\"output\":47}");
}

void BuildsDeviceStatePayloadWithPowerMeasurement() {
  const auto payload = BuildDeviceStatePayload(true, 47.0, /*has_power_w=*/true, 40.1);
  GM_CHECK(payload == "{\"power\":true,\"output\":47,\"power_w\":40.1}");
}

void ParsesFullJsonForm() {
  const auto command = ParseSetCommand("{\"power\":true,\"output\":55.0}");
  GM_CHECK(command.valid);
  GM_CHECK(command.has_power);
  GM_CHECK(command.power);
  GM_CHECK(command.has_output);
  GM_CHECK(command.output > 54.9 && command.output < 55.1);
}

void ParsesJsonFormWithOnlyOneField() {
  // Beide Felder sind optional (docs/MQTT.md) — nur Power darf nicht den Ausgang erfinden.
  const auto command = ParseSetCommand("{\"power\":false}");
  GM_CHECK(command.valid);
  GM_CHECK(command.has_power);
  GM_CHECK(!command.power);
  GM_CHECK(!command.has_output);
}

void ParsesBareNumberAsOutputPercent() {
  const auto command = ParseSetCommand("55");
  GM_CHECK(command.valid);
  GM_CHECK(command.has_output);
  GM_CHECK(command.output > 54.9 && command.output < 55.1);
  GM_CHECK(command.has_power);
  GM_CHECK(command.power);  // 55 % > 0 -> power an
}

void ParsesZeroPercentAsPowerOff() {
  const auto command = ParseSetCommand("0");
  GM_CHECK(command.valid);
  GM_CHECK(command.has_power);
  GM_CHECK(!command.power);
}

void ParsesOnOffKeywordsWithoutTouchingOutput() {
  const auto on_command = ParseSetCommand("ON");
  GM_CHECK(on_command.valid);
  GM_CHECK(on_command.has_power);
  GM_CHECK(on_command.power);
  GM_CHECK(!on_command.has_output);  // eine gedimmte Lampe soll nicht auf 100 % springen

  const auto off_command = ParseSetCommand("OFF");
  GM_CHECK(off_command.valid);
  GM_CHECK(off_command.has_power);
  GM_CHECK(!off_command.power);
  GM_CHECK(!off_command.has_output);
}

void RejectsGarbageInsteadOfGuessing() {
  const auto command = ParseSetCommand("das ist kein Befehl");
  GM_CHECK(!command.valid);
}

void RejectsEmptyPayload() {
  const auto command = ParseSetCommand("");
  GM_CHECK(!command.valid);
}

void ParsesOtaCommandWithAllFields() {
  const std::string sha256(64, 'a');
  const std::string signature = "3045022100ab";
  const auto command = ParseOtaCommand(
      "{\"version\":\"1.5.0\",\"url\":\"http://hub:8000/api/v1/firmware/releases/x/binary\","
      "\"sha256\":\"" +
      sha256 + "\",\"signature\":\"" + signature + "\"}");
  GM_CHECK(command.valid);
  GM_CHECK(command.version == "1.5.0");
  GM_CHECK(command.url == "http://hub:8000/api/v1/firmware/releases/x/binary");
  GM_CHECK(command.sha256_hex == sha256);
  GM_CHECK(command.signature_hex == signature);
}

void RejectsOtaCommandMissingAField() {
  // Ohne Signatur keine Prüfgrundlage — lieber gar nichts laden als ungeprüft.
  const auto command =
      ParseOtaCommand("{\"version\":\"1.5.0\",\"url\":\"http://hub/x\",\"sha256\":\"" +
                       std::string(64, 'a') + "\"}");
  GM_CHECK(!command.valid);
}

void RejectsOtaCommandWithWrongLengthChecksum() {
  // 63 statt 64 Hex-Zeichen — kein gültiger SHA-256.
  const auto command =
      ParseOtaCommand("{\"version\":\"1.5.0\",\"url\":\"http://hub/x\",\"sha256\":\"" +
                       std::string(63, 'a') + "\",\"signature\":\"ab\"}");
  GM_CHECK(!command.valid);
}

void RejectsOtaCommandWithNonHexSignature() {
  const auto command =
      ParseOtaCommand("{\"version\":\"1.5.0\",\"url\":\"http://hub/x\",\"sha256\":\"" +
                       std::string(64, 'a') + "\",\"signature\":\"zz\"}");
  GM_CHECK(!command.valid);
}

}  // namespace

void RunMqttCodecTests() {
  GM_RUN(BuildsMeasurementsWithoutTimestampWhenNoneGiven);
  GM_RUN(BuildsMeasurementsWithTimestampWhenGiven);
  GM_RUN(BuildsStatusPayload);
  GM_RUN(BuildsDeviceStatePayloadWithoutPowerMeasurement);
  GM_RUN(BuildsDeviceStatePayloadWithPowerMeasurement);
  GM_RUN(ParsesFullJsonForm);
  GM_RUN(ParsesJsonFormWithOnlyOneField);
  GM_RUN(ParsesBareNumberAsOutputPercent);
  GM_RUN(ParsesZeroPercentAsPowerOff);
  GM_RUN(ParsesOnOffKeywordsWithoutTouchingOutput);
  GM_RUN(RejectsGarbageInsteadOfGuessing);
  GM_RUN(RejectsEmptyPayload);
  GM_RUN(ParsesOtaCommandWithAllFields);
  GM_RUN(RejectsOtaCommandMissingAField);
  GM_RUN(RejectsOtaCommandWithWrongLengthChecksum);
  GM_RUN(RejectsOtaCommandWithNonHexSignature);
}
