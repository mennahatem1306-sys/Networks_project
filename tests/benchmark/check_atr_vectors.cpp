// Host conformance check, independent of Python's CRC implementation.
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include "../../fixtures/benchmark/atr-vectors.h"

static uint16_t crc16(const uint8_t* bytes, size_t count) {
    uint16_t crc = 0xffff;
    for (size_t index = 0; index < count; ++index) {
        crc ^= uint16_t(bytes[index]) << 8;
        for (unsigned bit = 0; bit < 8; ++bit)
            crc = (crc & 0x8000) ? uint16_t((crc << 1) ^ 0x1021) : uint16_t(crc << 1);
    }
    return crc;
}

struct Vector {
    const uint8_t* bytes;
    size_t size;
    uint32_t seq;
    uint16_t length;
};

int main() {
    const uint8_t standard[] = {'1','2','3','4','5','6','7','8','9'};
    if (crc16(standard, sizeof(standard)) != 0x29b1)
        return 1;
    const Vector vectors[] = {
        {atr_16_0, sizeof(atr_16_0), 0, 16},
        {atr_16_219, sizeof(atr_16_219), 219, 16},
        {atr_16_499, sizeof(atr_16_499), 499, 16},
        {atr_16_4294967295, sizeof(atr_16_4294967295), UINT32_MAX, 16},
        {atr_64_0, sizeof(atr_64_0), 0, 64},
        {atr_64_219, sizeof(atr_64_219), 219, 64},
        {atr_64_499, sizeof(atr_64_499), 499, 64},
        {atr_64_4294967295, sizeof(atr_64_4294967295), UINT32_MAX, 64},
        {atr_128_0, sizeof(atr_128_0), 0, 128},
        {atr_128_219, sizeof(atr_128_219), 219, 128},
        {atr_128_499, sizeof(atr_128_499), 499, 128},
        {atr_128_4294967295, sizeof(atr_128_4294967295), UINT32_MAX, 128}
    };
    for (const Vector& vector : vectors) {
        const uint8_t* data = vector.bytes;
        uint32_t seq = uint32_t(data[2]) << 24 | uint32_t(data[3]) << 16 |
                       uint32_t(data[4]) << 8 | data[5];
        uint16_t length = uint16_t(data[6]) << 8 | data[7];
        uint16_t received = uint16_t(data[vector.size - 2]) << 8 | data[vector.size - 1];
        if (data[0] != 0 || data[1] != 12 || seq != vector.seq ||
            length != vector.length || vector.size != size_t(length) + 10 ||
            crc16(data, vector.size - 2) != received)
            return 2;
        for (uint16_t index = 0; index < length; ++index)
            if (data[8 + index] != uint8_t(vector.seq + index))
                return 3;
    }
    puts("PASS: 12 C++ ATR vectors, all three sizes, boundary sequence and CCITT-FALSE reference");
    return 0;
}
