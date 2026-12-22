#include "benchmark_modbus.h"
#include "benchmark_tcp.h"
#include <cassert>
#include <cstdio>
using namespace bench;
using mb::put;
void record(uint8_t *p, unsigned seq, unsigned size) {
  put(p, 12);
  put(p + 2, seq >> 16);
  put(p + 4, seq);
  put(p + 6, size);
  for (unsigned i = 0; i < size; ++i)
    p[8 + i] = uint8_t(seq + i);
  put(p + 8 + size, atr::crc16(p, 8 + size));
}
int main() {
  uint8_t buf[260]{};
  for (unsigned size = 16; size <= 128; size = size == 16 ? 64 : 2 * size) {
    Run session{12};
    for (unsigned i = 0; i < 500; ++i) {
      unsigned seq = (i * 37) % 500;
      record(buf + 4, seq, size);
      put(buf, 0);
      put(buf + 2, size + 10);
      benchmark_tcp::Frame f;
      for (unsigned j = 0; j < size + 14; ++j)
        assert(f.push(buf[j]) == (j + 1 == size + 14 ? f.complete : f.more));
      assert(session.process(f.bytes + 4, size + 10) == Action::echo);
      assert(!memcmp(buf, f.bytes, f.used));
      assert(session.process(f.bytes + 4, size + 10) == Action::echo);
    }
    assert(session.unique == 500 && session.duplicates == 500);
  }
  benchmark_tcp::Frame bad;
  bad.push(1);
  bad.push(0);
  bad.push(0);
  assert(bad.push(26) == bad.invalid);
  Run fault{12, Profile::all};
  record(buf, 100, 16);
  assert(fault.process(buf, 26) == Action::omit);
  record(buf, 150, 16);
  assert(fault.process(buf, 26) == Action::twice);
  record(buf, 200, 16);
  assert(fault.process(buf, 26) == Action::corrupt);
  assert(atr::validateRecord(buf, 26) == atr::Result::crc);
  record(buf, 300, 16);
  assert(fault.process(buf, 26) == Action::disconnect);
  assert(fault.process(buf, 26) == Action::echo);
  const Profile profiles[] = {Profile::omit, Profile::duplicate, Profile::corrupt,
                              Profile::disconnect};
  const Action expected[] = {Action::omit, Action::twice, Action::corrupt, Action::disconnect};
  const unsigned triggers[] = {100, 150, 200, 300};
  for (int i = 0; i < 4; i++) {
    Run isolated{12, profiles[i]};
    for (int j = 0; j < 4; j++) {
      record(buf, triggers[j], 16);
      assert(isolated.process(buf, 26) == (i == j ? expected[j] : Action::echo));
    }
  }
  record(buf, 500, 16);
  assert(fault.process(buf, 26) == Action::reject);
  record(buf, 150, 64);
  assert(fault.process(buf, 74) == Action::reject);
  mb::Bank b;
  Run normal{12};
  auto call = [&](unsigned slot, unsigned fc, unsigned offset, unsigned value, unsigned seq = 0) {
    memset(buf, 0, sizeof buf);
    buf[6] = 1;
    buf[7] = fc;
    put(buf + 8, slot * 160 + offset);
    put(buf + 10, value);
    size_t len = 12;
    if (fc == 16) {
      buf[12] = value * 2;
      record(buf + 13, seq, value * 2 - 10);
      len = 13 + value * 2;
    }
    put(buf + 4, len - 6);
    return b.handle(buf, len, normal).size;
  };
  for (unsigned i = 0; i < 8; ++i) {
    assert(call(i, 16, 0, 69, i) == 12);
    assert(call(i, 6, 69, 1) == 12);
    assert(call(i, 6, 69, 1) == 12);
    assert(call(i, 16, 0, 69, i + 1) == 9 && buf[8] == 6);
  }
  for (unsigned i = 0; i < 8; ++i) {
    assert(call(i, 3, 80, 69) == 147);
    assert(atr::sequence(buf + 9) == i);
    assert(atr::validateRequest(buf + 9, 138, 12) == atr::Result::ok);
    assert(call(i, 6, 149, 1) == 12);
    assert(call(i, 6, 149, 1) == 12);
    assert(call(i, 16, 0, 13, i + 8) == 12);
    assert(call(i, 6, 69, 2) == 12);
    assert(call(i, 6, 149, 1) == 9);
    assert(b.slots[i].get(70) == mb::completed);
  }
  assert(call(7, 3, 159, 2) == 9);
  assert(call(8, 3, 0, 1) == 9);
  puts("PASS: 1500 reordered frames, duplicate handling, faults, eight slots and stale releases");
}
