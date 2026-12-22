#include "benchmark.h"
#include "benchmark_tcp.h"
#include "platform.h"
#include "config.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

namespace bench {
Run run;
namespace {
Transport mode = Transport::off;
uint32_t resumeAt = 0;
bool paused = false;
bool openTransport() {
  switch (mode) {
  case Transport::tcp:
    return benchmark_tcp::start(GATEWAY_HOST, 250);
  case Transport::udp:
  case Transport::modbus:
    return server::start(mode == Transport::modbus);
  case Transport::q0:
  case Transport::q1:
    return mqtt::start(mode == Transport::q1);
  default:
    return false;
  }
}
void closeTransport() {
  benchmark_tcp::stop();
  server::stop();
  mqtt::stop();
}
}
Action respond(uint8_t *data, size_t length) {
  auto a = run.process(data, length);
  if (a == Action::reject)
    ESP_LOGW("bench", "rejected ATR length=%u", unsigned(length));
  else if (a != Action::echo)
    ESP_LOGI("bench", "fault seq=%u", unsigned(atr::sequence(data)));
  return a;
}
bool active() { return mode != Transport::off; }
bool ready() {
  if (paused || !active())
    return false;
  if (mode == Transport::tcp)
    return benchmark_tcp::connected();
  if (mode == Transport::q0 || mode == Transport::q1)
    return mqtt::ready();
  return true;
}
void end() {
  if (!active())
    return;
  ESP_LOGI("bench", "run=%u unique=%u duplicates=%u rejected=%u min_heap=%u main_stack_free=%u",
           unsigned(run.id), run.unique, run.duplicates, run.rejected,
           unsigned(esp_get_minimum_free_heap_size()),
           unsigned(uxTaskGetStackHighWaterMark(nullptr)));
  closeTransport();
  run = {};
  mode = Transport::off;
  paused = false;
}
bool begin(Transport protocol, uint16_t id, Profile faults) {
  if (active() || !id || protocol == Transport::off)
    return false;
  mode = protocol;
  run = {id, faults};
  if (!openTransport()) {
    end();
    return false;
  }
  ESP_LOGI("bench", "start run=%u faults=%d", unsigned(id), int(faults));
  return true;
}
void interrupt() {
  ESP_LOGW("bench", "interrupt at %u ms", unsigned(monotonicMs()));
  closeTransport();
  paused = true;
  resumeAt = monotonicMs() + 2000;
}
void poll() {
  if (!active())
    return;
  if (paused) {
    if (int32_t(monotonicMs() - resumeAt) < 0)
      return;
    if (!openTransport()) {
      resumeAt = monotonicMs() + 500;
      return;
    }
    paused = false;
    ESP_LOGI("bench", "transport restarted at %u ms", unsigned(monotonicMs()));
  }
  switch (mode) {
  case Transport::tcp:
    if (!benchmark_tcp::connected()) {
      benchmark_tcp::stop();
      paused = true;
      resumeAt = monotonicMs() + 250;
    } else
      benchmark_tcp::poll();
    break;
  case Transport::udp:
  case Transport::modbus:
    server::poll();
    break;
  case Transport::q0:
  case Transport::q1:
    mqtt::poll();
    break;
  default:
    break;
  }
}
}
