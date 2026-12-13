#pragma once
#include <stddef.h>
#include <stdint.h>

namespace atr {
constexpr size_t header = 8;
constexpr size_t maxRecord = header + 128 + 2;
enum class Result { ok, length, crc, payload, run, sequence };

constexpr uint16_t read16(const uint8_t *p) { return uint16_t((p[0] << 8) | p[1]); }

constexpr uint32_t sequence(const uint8_t *record) {
  return (uint32_t(read16(record + 2)) << 16) | read16(record + 4);
}

// CRC-16/CCITT-FALSE covers the header and payload only.
constexpr uint16_t crc16(const uint8_t *data, size_t size) {
  uint16_t crc = 0xffff;
  for (size_t i = 0; i < size; ++i) {
    crc ^= uint16_t(data[i]) << 8;
    for (int bit = 0; bit < 8; ++bit)
      crc = uint16_t((crc << 1) ^ ((crc & 0x8000) ? 0x1021 : 0));
  }
  return crc;
}

constexpr Result validateRecord(const uint8_t *data, size_t size) {
  if (!data || size < header + 2)
    return Result::length;
  const auto len = read16(data + 6);
  if ((len != 16 && len != 64 && len != 128) || size != header + len + 2)
    return Result::length;
  if (crc16(data, size - 2) != read16(data + size - 2))
    return Result::crc;
  const auto seq = sequence(data);
  for (size_t i = 0; i < len; ++i)
    if (data[header + i] != uint8_t(seq + i))
      return Result::payload;
  return Result::ok;
}

// Pass zero when benchmarking is disabled. Echo the original bytes only on ok.
constexpr Result validateRequest(const uint8_t *data, size_t size, uint16_t activeRun) {
  const auto status = validateRecord(data, size);
  if (status != Result::ok)
    return status;
  if (!activeRun || read16(data) != activeRun)
    return Result::run;
  return sequence(data) < 500 ? Result::ok : Result::sequence;
}
} // namespace atr
