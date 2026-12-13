#pragma once
#include "benchmark.h"
namespace bench::mb {
inline void put(uint8_t *p, uint16_t v) {
  p[0] = v >> 8;
  p[1] = uint8_t(v);
}
enum Status { empty, staged, accepted, completed, rejected };
struct Slot {
  uint8_t regs[320]{};
  uint16_t count = 0, owner = 0, last = 0;
  bool duplicate = false;
  uint16_t get(unsigned index) const { return atr::read16(regs + 2 * index); }
  void set(unsigned index, uint16_t v) { put(regs + 2 * index, v); }
  void clear() {
    uint16_t released = owner;
    *this = {};
    last = released;
    set(149, last);
  }
};
struct Reply {
  size_t size;
  bool twice = false;
  bool disconnect = false;
};
struct Bank {
  Slot slots[8]{};
  // Process a complete Modbus TCP ADU in a 260-byte buffer, preserving transaction ID.
  Reply handle(uint8_t *p, size_t len, Run &session) {
    if (len < 8 || len > 260 || atr::read16(p + 2) || atr::read16(p + 4) != len - 6 || p[6] != 1)
      return {0};
    auto fail = [&](uint8_t code) -> Reply {
      p[7] |= 0x80;
      p[8] = code;
      put(p + 4, 3);
      return {9};
    };
    const unsigned fc = p[7];
    if (fc != 3 && fc != 6 && fc != 16)
      return fail(1);
    if (len < 12 || (fc != 16 && len != 12))
      return fail(3);
    const unsigned addr = atr::read16(p + 8), offset = addr % 160, value = atr::read16(p + 10);
    if (addr >= 1280)
      return fail(2);
    Slot &s = slots[addr / 160];
    const auto state = s.get(70);
    if (fc == 3) {
      if (!value || value > 125)
        return fail(3);
      if (offset + value > 160)
        return fail(2);
      p[8] = 2 * value;
      memcpy(p + 9, s.regs + offset * 2, 2 * value);
      put(p + 4, 3 + 2 * value);
      bool twice = s.duplicate && offset == 80 && value == s.count;
      if (twice)
        s.duplicate = false;
      return {9 + 2 * value, twice};
    }
    if (fc == 16) {
      if (offset != 0)
        return fail(2);
      if ((value != 13 && value != 37 && value != 69) || len != 13 + 2 * value ||
          p[12] != 2 * value)
        return fail(3);
      if (state != empty) {
        if (s.count != value || memcmp(s.regs, p + 13, 2 * value))
          return fail(6);
      } else {
        memcpy(s.regs, p + 13, 2 * value);
        s.count = value;
        s.set(70, staged);
      }
      put(p + 4, 6);
      return {12};
    }
    if (!value)
      return fail(3);
    if (offset == 149) {
      if (state == empty && value == s.last)
        return {12};
      // An omitted echo stays ACCEPTED until its owner times out and releases it.
      if ((state != completed && state != rejected && state != accepted) || value != s.owner)
        return fail(6);
      s.clear();
      return {12};
    }
    if (offset != 69)
      return fail(2);
    if (state != staged)
      return s.owner == value ? Reply{12} : fail(6);
    if (value <= s.last)
      return fail(3);
    s.set(69, value);
    s.owner = value;
    const auto error = atr::validateRequest(s.regs, s.count * 2, session.id);
    if (error != atr::Result::ok) {
      ++session.rejected;
      s.set(70, rejected);
      s.set(71, uint16_t(error));
      return {12};
    }
    uint8_t record[atr::maxRecord];
    memcpy(record, s.regs, 2 * s.count);
    const auto action = session.process(record, 2 * s.count);
    if (action == Action::reject) {
      s.set(70, rejected);
      s.set(71, 6);
      return {12};
    }
    s.set(70, accepted);
    memcpy(s.regs + 144, s.regs, 6);
    if (action == Action::disconnect)
      return {0, false, true};
    if (action == Action::omit)
      return {12};
    s.duplicate = action == Action::twice;
    memcpy(s.regs + 160, record, 2 * s.count);
    memcpy(s.regs + 150, s.regs, 6);
    s.set(78, s.count);
    s.set(70, completed);
    return {12};
  }
};
}
