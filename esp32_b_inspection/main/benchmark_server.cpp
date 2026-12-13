#include "benchmark_modbus.h"
#include "config.h"
#include "platform.h"
#include "lwip/sockets.h"
#include "esp_log.h"
#include <errno.h>

namespace bench::server {
namespace {
int listener = -1, peer = -1;
bool modbus;
mb::Bank bank;
uint8_t packet[260];
size_t used, need, sent, total;
uint32_t started;
bool again;
bool nonblocking(int fd) { return fcntl(fd, F_SETFL, O_NONBLOCK) == 0; }
void closeSocket(int &fd) {
  if (fd >= 0)
    close(fd);
  fd = -1;
}
bool blocked() { return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR; }
bool allowed(const sockaddr_in &from) { return from.sin_addr.s_addr == inet_addr(GATEWAY_HOST); }
void udp() {
  for (int i = 0; i < 8; ++i) {
    sockaddr_in from{};
    socklen_t size = sizeof from;
    int n =
        recvfrom(listener, packet, sizeof packet, 0, reinterpret_cast<sockaddr *>(&from), &size);
    if (n < 0)
      return;
    if (!allowed(from))
      continue;
    auto a = respond(packet, n);
    if (a == Action::disconnect) {
      interrupt();
      return;
    }
    if (a == Action::omit || a == Action::reject)
      continue;
    for (int repeat = a == Action::twice ? 2 : 1; repeat; --repeat)
      if (sendto(listener, packet, n, 0, reinterpret_cast<sockaddr *>(&from), size) != n)
        ESP_LOGW("udp", "short send");
  }
}
}
void drop() {
  closeSocket(peer);
  used = sent = total = 0;
  need = 7;
  again = false;
}
void stop() {
  drop();
  closeSocket(listener);
}
bool start(bool useModbus) {
  stop();
  modbus = useModbus;
  if (modbus)
    for (auto &slot : bank.slots)
      slot = {};
  listener = socket(AF_INET, modbus ? SOCK_STREAM : SOCK_DGRAM, 0);
  if (listener < 0)
    return false;
  int one = 1;
  setsockopt(listener, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
  sockaddr_in local{};
  local.sin_family = AF_INET;
  local.sin_port = htons(modbus ? 502 : 5002);
  if (!nonblocking(listener) ||
      bind(listener, reinterpret_cast<sockaddr *>(&local), sizeof local) < 0 ||
      (modbus && listen(listener, 1) < 0)) {
    stop();
    return false;
  }
  return true;
}
void poll() {
  if (!modbus) {
    udp();
    return;
  }
  if (peer < 0) {
    sockaddr_in addr{};
    socklen_t size = sizeof addr;
    peer = accept(listener, reinterpret_cast<sockaddr *>(&addr), &size);
    if (peer < 0)
      return;
    if (!allowed(addr) || !nonblocking(peer)) {
      drop();
      return;
    }
    int one = 1;
    setsockopt(peer, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
  }
  for (int budget = 0; budget < 24; ++budget) {
    if ((used || total) && monotonicMs() - started >= 1000) {
      drop();
      return;
    }
    if (total) {
      int n = send(peer, packet + sent, total - sent, 0);
      if (n < 0 && blocked())
        return;
      if (n <= 0) {
        drop();
        return;
      }
      sent += n;
      if (sent == total) {
        sent = 0;
        if (!again)
          total = 0;
        again = false;
      }
      continue;
    }
    int n = recv(peer, packet + used, need - used, 0);
    if (n < 0 && blocked())
      return;
    if (n <= 0) {
      drop();
      return;
    }
    if (!used)
      started = monotonicMs();
    used += n;
    if (used != need)
      continue;
    if (need == 7) {
      need = 6 + atr::read16(packet + 4);
      if (need < 8 || need > sizeof packet) {
        drop();
        return;
      }
      continue;
    }
    auto reply = bank.handle(packet, used, run);
    if (reply.disconnect) {
      interrupt();
      return;
    }
    if (!reply.size) {
      drop();
      return;
    }
    if (packet[7] & 128)
      ESP_LOGW("mb", "exception %u", unsigned(packet[8]));
    if (packet[7] == 6) {
      unsigned address = atr::read16(packet + 8);
      auto &s = bank.slots[address / 160];
      ESP_LOGI("mb", "slot=%u token=%u state=%u error=%u", address / 160,
               unsigned(atr::read16(packet + 10)), unsigned(s.get(70)), unsigned(s.get(71)));
    }
    total = reply.size;
    again = reply.twice;
    used = 0;
    need = 7;
  }
}
}
