// Run the actual application loop against loopback sockets. No MQTT or ESP hardware.
#include "platform.h"
#include "benchmark.h"
#include <winsock2.h>
#include <ws2tcpip.h>
#include "host_ports.h"
#include <cstdio>
namespace bench::mqtt {
bool start(bool) { return false; }
bool ready() { return false; }
void stop() {}
void poll() {}
}
bool initializeBootCounter(uint32_t &id) {
  id = 1;
  return true;
}
bool networkReady() { return true; }
bool startNetwork() {
  WSADATA w{};
  return !WSAStartup(MAKEWORD(2, 2), &w);
}
uint32_t monotonicMs() { return GetTickCount(); }
void yieldStation() { Sleep(1); }
static SOCKET linkSocket(int fd) { return SOCKET(fd); }
void TcpConnection::stop() {
  if (descriptor_ >= 0)
    closesocket(linkSocket(descriptor_));
  descriptor_ = -1;
}
bool TcpConnection::connect(const char *host, uint16_t port, uint32_t) {
  stop();
  descriptor_ = int(socket(AF_INET, SOCK_STREAM, 0));
  sockaddr_in dst{};
  dst.sin_family = AF_INET;
  dst.sin_port = htons(hostPort(port));
  dst.sin_addr.s_addr = inet_addr(host);
  if (::connect(descriptor_, (sockaddr *)&dst, sizeof dst) != 0) {
    stop();
    return false;
  }
  u_long one = 1;
  ioctlsocket(descriptor_, FIONBIO, &one);
  return true;
}
bool TcpConnection::connected() {
  if (descriptor_ < 0)
    return false;
  char c;
  int n = recv(descriptor_, &c, 1, MSG_PEEK);
  if (!n || (n < 0 && WSAGetLastError() != WSAEWOULDBLOCK))
    stop();
  return descriptor_ >= 0;
}
size_t TcpConnection::available() {
  u_long count = 0;
  ioctlsocket(descriptor_, FIONREAD, &count);
  return count;
}
int TcpConnection::read() {
  unsigned char c;
  return recv(descriptor_, (char *)&c, 1, 0) == 1 ? c : -1;
}
size_t TcpConnection::write(const uint8_t *data, size_t n) {
  int len = send(descriptor_, (const char *)data, n, 0);
  return len < 0 ? 0 : len;
}
extern "C" void app_main();
int main() {
  std::setvbuf(stdout, nullptr, _IONBF, 0);
  app_main();
}
