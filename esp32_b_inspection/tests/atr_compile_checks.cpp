#include "benchmark_atr.h"

namespace {
using namespace atr;
constexpr uint8_t check[] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};
static_assert(crc16(check, sizeof check) == 0x29b1);

// Menna's atr_16_0 fixture, test_id 12.
constexpr uint8_t sample[] = {0, 12, 0, 0, 0, 0,  0,  16, 0,  1,  2,  3,    4,
                              5, 6,  7, 8, 9, 10, 11, 12, 13, 14, 15, 0x3c, 0x80};
static_assert(validateRequest(sample, sizeof sample, 12) == Result::ok);
static_assert(validateRequest(sample, sizeof sample, 0) == Result::run);
static_assert(validateRequest(sample, sizeof sample, 13) == Result::run);
static_assert(validateRecord(sample, 25) == Result::length);
static_assert(validateRecord(nullptr, 0) == Result::length);

constexpr bool malformed() {
  uint8_t buf[sizeof sample] = {};
  for (size_t i = 0; i < sizeof sample; ++i)
    buf[i] = sample[i];
  buf[8] ^= 1;
  if (validateRecord(buf, sizeof buf) != Result::crc)
    return false;
  const auto crc = crc16(buf, 24);
  buf[24] = uint8_t(crc >> 8);
  buf[25] = uint8_t(crc);
  if (validateRecord(buf, sizeof buf) != Result::payload)
    return false;
  buf[7] = 15;
  return validateRecord(buf, sizeof buf) == Result::length;
}
static_assert(malformed());
} // namespace
