#include "../../esp32_b_inspection/main/benchmark_atr.h"
#include "../../fixtures/benchmark/atr-vectors.h"
#include <cassert>
#include <cstdio>

template <size_t N> void check(const uint8_t (&data)[N]) {
  assert(atr::validateRecord(data, N) == atr::Result::ok);
  const auto expected = atr::sequence(data) < 500 ? atr::Result::ok : atr::Result::sequence;
  assert(atr::validateRequest(data, N, 12) == expected);
  assert(atr::validateRequest(data, N, 13) == atr::Result::run);
}

int main() {
#define CHECK_SIZE(n) check(atr_##n##_0); check(atr_##n##_219); check(atr_##n##_499); check(atr_##n##_4294967295)
  CHECK_SIZE(16);
  CHECK_SIZE(64);
  CHECK_SIZE(128);
  std::puts("PASS: Menna's 12 canonical vectors accepted by Aya's format validator; 9 accepted as requests and 3 boundary sequences correctly rejected");
}
