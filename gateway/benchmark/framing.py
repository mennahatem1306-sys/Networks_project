"""Incremental binary ATR framing for future transport integrations."""

MAX_ATR = 138


def slip_encode(record):
    return b"\xc0" + record.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc") + b"\xc0"


class SlipDecoder:
    def __init__(self):
        self.buffer = bytearray()
        self.active = False
        self.escaped = False

    def feed(self, data):
        records = []
        for byte in data:
            if byte == 0xC0:
                if self.active and self.buffer and not self.escaped:
                    records.append(bytes(self.buffer))
                self.buffer.clear()
                self.active = True
                self.escaped = False
                continue
            if not self.active:
                continue
            if self.escaped:
                self.escaped = False
                if byte not in (0xDC, 0xDD):
                    self.active = False
                    self.buffer.clear()
                    continue
                byte = 0xC0 if byte == 0xDC else 0xDB
            elif byte == 0xDB:
                self.escaped = True
                continue
            self.buffer.append(byte)
            if len(self.buffer) > MAX_ATR:
                self.active = False
                self.buffer.clear()
        return records


def tcp_encode(record):
    if not 1 <= len(record) <= MAX_ATR:
        raise ValueError("Invalid ATR frame length")
    return len(record).to_bytes(4, "big") + record


class TCPDecoder:
    def __init__(self):
        self.buffer = bytearray()

    def feed(self, data):
        self.buffer.extend(data)
        records = []
        while len(self.buffer) >= 4:
            length = int.from_bytes(self.buffer[:4], "big")
            if not 1 <= length <= MAX_ATR:
                self.buffer.clear()
                raise ValueError("Invalid TCP ATR length prefix")
            if len(self.buffer) < length + 4:
                break
            records.append(bytes(self.buffer[4:length + 4]))
            del self.buffer[:length + 4]
        return records


def to_registers(record):
    padded = record + (b"\x00" if len(record) % 2 else b"")
    return [int.from_bytes(padded[index:index + 2], "big") for index in range(0, len(padded), 2)]


def from_registers(registers, byte_length):
    if type(byte_length) is not int or not 1 <= byte_length <= MAX_ATR:
        raise ValueError("Invalid ATR byte length")
    if len(registers) != (byte_length + 1) // 2:
        raise ValueError("Register count mismatch")
    if any(type(value) is not int or not 0 <= value <= 65535 for value in registers):
        raise ValueError("Invalid holding-register value")
    data = b"".join(value.to_bytes(2, "big") for value in registers)
    if byte_length % 2 and data[-1] != 0:
        raise ValueError("Nonzero register padding")
    return data[:byte_length]
