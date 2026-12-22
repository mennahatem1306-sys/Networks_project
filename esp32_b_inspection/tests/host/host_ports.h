#pragma once
#include <cstdint>
#include <cstdlib>

// Desktop harness only. Production firmware keeps Aya's fixed network ports.
inline uint16_t hostPort(uint16_t port) {
  const char *name = port == 5001 ? "MCT431_HOST_CONTROL_PORT"
                     : port == 5003 ? "MCT431_HOST_TCP_PORT"
                     : port == 5002 ? "MCT431_HOST_UDP_PORT"
                     : port == 502 ? "MCT431_HOST_MODBUS_PORT" : nullptr;
  const char *value = name ? std::getenv(name) : nullptr;
  if (!value || !*value) return port;
  char *end = nullptr;
  auto number = std::strtoul(value, &end, 10);
  return end && !*end && number > 0 && number <= 65535 ? uint16_t(number) : port;
}
