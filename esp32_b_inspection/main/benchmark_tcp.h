#pragma once
#include "benchmark_atr.h"
namespace benchmark_tcp {
constexpr uint16_t port = 5003;
struct Frame {
  uint8_t bytes[4 + atr::maxRecord]{};
  size_t used = 0, need = 4;
  enum State { more, complete, invalid };
  State push(uint8_t b) {
    if (used >= need)
      return invalid;
    bytes[used++] = b;
    if (used == 4) {
      if (bytes[0] || bytes[1] || bytes[2] || (b != 26 && b != 74 && b != 138))
        return invalid;
      need = 4 + b;
    }
    return used == need ? complete : more;
  }
};
bool start(const char *gatewayIp, uint32_t timeoutMs);
bool connected();
void poll();
void stop();
}
