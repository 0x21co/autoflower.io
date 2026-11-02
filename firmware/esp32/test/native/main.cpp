// Sammelt alle nativen Firmware-Tests in einem Binary (ADR-0014).
#include "test_framework.h"

void RunFailSafeTests();
void RunLightTimerTests();
void RunHttpCodecTests();
void RunMqttCodecTests();
void RunSoilMoistureTests();
void RunNodeConfigTests();
void RunConfigProtocolTests();
void RunLoadCellTests();
void RunVersionTests();
void RunSht3xTests();
void RunMlx90614Tests();

int main() {
  RunFailSafeTests();
  RunLightTimerTests();
  RunHttpCodecTests();
  RunMqttCodecTests();
  RunSoilMoistureTests();
  RunNodeConfigTests();
  RunConfigProtocolTests();
  RunLoadCellTests();
  RunVersionTests();
  RunSht3xTests();
  RunMlx90614Tests();

  if (motherplant::test::FailureCount() > 0) {
    std::fprintf(stderr, "\n%d Prüfung(en) fehlgeschlagen.\n", motherplant::test::FailureCount());
    return 1;
  }
  std::printf("\nAlle Prüfungen bestanden.\n");
  return 0;
}
