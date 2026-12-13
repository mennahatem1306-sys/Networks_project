#include "benchmark_tcp.h"
#include "benchmark.h"
#include "platform.h"
#include "esp_log.h"

namespace benchmark_tcp {
namespace {
TcpConnection client;
Frame frame;
uint32_t started;
}
void stop() {
  client.stop();
  frame = {};
}
bool start(const char *gatewayIp, uint32_t timeoutMs) {
  stop();
  return networkReady() && gatewayIp && *gatewayIp && timeoutMs &&
         client.connect(gatewayIp, port, timeoutMs);
}
bool connected() { return client.connected(); }
void poll() {
  if (frame.used && monotonicMs() - started >= 1000) {
    ESP_LOGW("tcp", "partial frame timeout");
    stop();
    return;
  }
  size_t pending = client.available();
  for (size_t i = 0; i < pending && i < 8 * sizeof(frame.bytes); ++i) {
    int b = client.read();
    if (b < 0)
      break;
    if (!frame.used)
      started = monotonicMs();
    auto state = frame.push(uint8_t(b));
    if (state == Frame::invalid) {
      ESP_LOGW("tcp", "invalid length");
      stop();
      return;
    }
    if (state == Frame::more)
      continue;
    auto a = bench::respond(frame.bytes + 4, frame.used - 4);
    if (a == bench::Action::disconnect) {
      bench::interrupt();
      return;
    }
    if (a != bench::Action::reject && a != bench::Action::omit) {
      for (int n = a == bench::Action::twice ? 2 : 1; n; --n)
        if (client.write(frame.bytes, frame.used) != frame.used) {
          stop();
          return;
        }
    }
    frame = {};
  }
}
}
