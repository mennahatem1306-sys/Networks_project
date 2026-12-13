#pragma once
#include "benchmark_atr.h"
#include <cstring>

namespace bench {
enum class Transport { off, tcp, udp, q0, q1, modbus };
enum class Action { reject, echo, omit, twice, corrupt, disconnect };
enum class Profile { normal, all, omit, duplicate, corrupt, disconnect };
struct Run {
  uint16_t id = 0;
  Profile faults = Profile::normal;
  // Zero means unseen. The deterministic payload makes length sufficient to detect conflicts.
  uint8_t sizes[500]{};
  unsigned unique = 0, duplicates = 0, rejected = 0;
  Action process(uint8_t *data, size_t len) {
    if (atr::validateRequest(data, len, id) != atr::Result::ok) {
      ++rejected;
      return Action::reject;
    }
    const unsigned seq = atr::sequence(data);
    if (sizes[seq] && sizes[seq] != len) {
      ++rejected;
      return Action::reject;
    }
    if (sizes[seq]) {
      ++duplicates;
      return Action::echo; // Never inject the same fault twice.
    } else {
      sizes[seq] = uint8_t(len);
      ++unique;
    }
    // A valid (run, seq, size) always regenerates the same payload.
    if (faults != Profile::normal)
      switch (seq) {
      case 100:
        if (faults != Profile::all && faults != Profile::omit)
          break;
        return Action::omit;
      case 150:
        if (faults != Profile::all && faults != Profile::duplicate)
          break;
        return Action::twice;
      case 200:
        if (faults != Profile::all && faults != Profile::corrupt)
          break;
        data[8] ^= 1;
        return Action::corrupt;
      case 300:
        if (faults != Profile::all && faults != Profile::disconnect)
          break;
        return Action::disconnect;
      }
    return Action::echo;
  }
};
extern Run run;
Action respond(uint8_t *data, size_t length);
bool active();
bool ready();
bool begin(Transport protocol, uint16_t id, Profile faults);
void poll();
void end();
void interrupt();
namespace mqtt {
bool start(bool q1);
bool ready();
void poll();
void stop();
}
namespace server {
bool start(bool modbus);
void poll();
void stop();
void drop();
}
}
