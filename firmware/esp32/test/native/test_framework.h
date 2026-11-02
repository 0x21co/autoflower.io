// Minimaler Assert-basierter Testrahmen für die nativen Firmware-Tests (ADR-0014).
//
// Kein Unity, kein GoogleTest: bei einer Handvoll Zustandstests wäre eine weitere
// Fremdabhängigkeit teurer als der Nutzen. Wächst die Testmenge, ist ein Wechsel jederzeit
// möglich, ohne die Testfälle selbst neu zu schreiben.
#pragma once

#include <cstdio>
#include <cstdlib>
#include <string>

namespace motherplant::test {

inline int& FailureCount() {
  static int count = 0;
  return count;
}

inline void ReportFailure(const char* file, int line, const std::string& message) {
  std::fprintf(stderr, "FAIL %s:%d — %s\n", file, line, message.c_str());
  ++FailureCount();
}

}  // namespace motherplant::test

#define GM_CHECK(condition)                                                                  \
  do {                                                                                        \
    if (!(condition)) {                                                                       \
      motherplant::test::ReportFailure(__FILE__, __LINE__, "erwartet: " #condition);            \
    }                                                                                          \
  } while (0)

#define GM_CHECK_EQ(actual, expected)                                                         \
  do {                                                                                         \
    auto gm_actual = (actual);                                                                \
    auto gm_expected = (expected);                                                            \
    if (!(gm_actual == gm_expected)) {                                                        \
      motherplant::test::ReportFailure(                                                         \
          __FILE__, __LINE__,                                                                 \
          #actual " (" + std::to_string(static_cast<long long>(gm_actual)) + ") != " #expected \
                  " (" + std::to_string(static_cast<long long>(gm_expected)) + ")");           \
    }                                                                                           \
  } while (0)

#define GM_RUN(test_fn)                                                                       \
  do {                                                                                          \
    std::printf("── %s\n", #test_fn);                                                          \
    test_fn();                                                                                 \
  } while (0)
