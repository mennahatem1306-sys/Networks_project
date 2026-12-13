#pragma once
#include "StationConfig.h"

namespace mct431 {
// One bounded queue preserves wire ordering across JSON and binary responses.
class SerialTxQueue {
 public:
  bool push(const uint8_t* frame, size_t size, bool benchmark = false) {
    if (size > kTxQueueBytes - queued_)
      return false;
    for (size_t i = 0; i < size; ++i) {
      data_[write_] = frame[i];
      write_ = (write_ + 1) % kTxQueueBytes;
    }
    queued_ += size;
    if (benchmark)
      throughLastEcho_ = queued_;
    return true;
  }

  bool benchmarkPending() const { return throughLastEcho_ != 0; }

  template <class Port>
  void pump(Port& port) {
    int available = port.availableForWrite();
    if (available <= 0 || !queued_)
      return;
    size_t count = queued_ < size_t(available) ? queued_ : size_t(available);
    if (count > kTxQueueBytes - read_)
      count = kTxQueueBytes - read_;
    size_t written = port.write(data_ + read_, count);
    read_ = (read_ + written) % kTxQueueBytes;
    queued_ -= written;
    throughLastEcho_ = written >= throughLastEcho_ ? 0 : throughLastEcho_ - written;
  }

 private:
  uint8_t data_[kTxQueueBytes]{};
  size_t read_ = 0, write_ = 0, queued_ = 0, throughLastEcho_ = 0;
};
}
