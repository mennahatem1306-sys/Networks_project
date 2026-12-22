"""Pipelined Modbus TCP client for ESP32 B's eight holding-register slots."""
from dataclasses import dataclass
from select import select
import socket
import struct
from time import monotonic, sleep

from ..benchmark.adapters import Response


@dataclass
class Slot:
    index: int
    token: int
    key: tuple
    count: int
    deadline: float
    next_poll: float = 0


class ModbusLink:
    def __init__(self, host, port=502):
        self.address = host, port
        self.sock = None
        self.connected = False
        self.retry_at = 0
        self.tx = bytearray()
        self.rx = bytearray()
        self.transaction = 0
        self.pending = {}
        self.slots = {}
        self.tokens = [0] * 8
        self.recent = {}

    def open(self):
        # The board opens its listener only after SET_MODE.
        pass

    def _connect(self):
        if self.connected or monotonic() < self.retry_at:
            return
        if self.sock is None:
            self.sock = socket.socket()
            self.sock.setblocking(False)
            self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.sock.connect_ex(self.address)
        _, writable, errors = select([], [self.sock], [self.sock], 0)
        if errors or (writable and self.sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)):
            self.close()
            self.retry_at = monotonic() + .1
        elif writable:
            self.connected = True

    def ready(self):
        end = monotonic() + 3
        while monotonic() < end:
            self._connect()
            if self.connected:
                return
            sleep(.005)
        raise ConnectionError("Modbus TCP connection failed")

    def close(self):
        if self.sock:
            self.sock.close()
        self.sock = None
        self.connected = False
        self.pending.clear()
        self.slots.clear()
        self.recent.clear()
        self.rx.clear()
        self.tx.clear()

    def _request(self, slot, offset, value, data=b""):
        fc = {0: 16, 69: 6, 70: 3, 80: 3, 149: 6}[offset]
        self.transaction = (self.transaction + 1) & 0xffff
        tid = self.transaction
        if tid in self.pending:
            raise RuntimeError("Modbus transaction still in use")
        self.recent.pop(tid, None)
        pdu = struct.pack(">BHH", fc, slot.index * 160 + offset, value)
        if data:
            pdu += bytes([len(data)]) + data
        self.tx.extend(struct.pack(">HHHB", tid, 0, len(pdu) + 1, 1) + pdu)
        self.pending[tid] = slot, offset, pdu[:5], monotonic() + 1
        slot.next_poll = 0

    def send(self, record, key):
        self._connect()
        if not self.connected:
            raise ConnectionError("Modbus TCP peer unavailable")
        index = next((i for i in range(8) if i not in self.slots), None)
        if index is None:
            raise BlockingIOError("All Modbus slots are occupied")
        self.tokens[index] += 1
        slot = Slot(index, self.tokens[index], key, len(record) // 2, monotonic() + 1)
        self.slots[index] = slot
        self._request(slot, 0, slot.count, record)
        self._flush()
        return {"slot": index, "token": slot.token}

    def _reply(self, tid, pdu, replies):
        if tid in self.recent:
            previous, response = self.recent[tid]
            if previous == pdu:
                replies.append(response)
            return
        if tid not in self.pending:
            raise ValueError("Unmatched Modbus transaction")
        slot, offset, expected, _ = self.pending.pop(tid)
        if not pdu or pdu[0] != expected[0]:
            raise ValueError(f"Modbus exception or invalid function {pdu.hex()}")
        if offset in (0, 69, 149):
            if pdu != expected:
                raise ValueError("Modbus write confirmation mismatch")
            if offset == 0:
                self._request(slot, 69, slot.token)
            elif offset == 69:
                self._request(slot, 70, 9)
            else:
                del self.slots[slot.index]
            return
        size = int.from_bytes(expected[-2:], "big") * 2
        if len(pdu) != size + 2 or pdu[1] != size:
            raise ValueError("Wrong Modbus read length")
        if offset == 70:
            state, error, a_id, a_seq, c_id, c_seq, count = struct.unpack(">HHHIHIH", pdu[2:])
            if state == 4:
                raise ValueError(f"Station rejected Modbus request ({error})")
            if (a_id, a_seq) != slot.key or error:
                raise ValueError("Wrong accepted Modbus ID")
            if state == 2:
                if monotonic() >= slot.deadline:
                    self._request(slot, 149, slot.token)
                else:
                    slot.next_poll = monotonic() + .005
            elif state == 3 and (c_id, c_seq) == slot.key and count == slot.count:
                self._request(slot, 80, count)
            else:
                raise ValueError("Wrong Modbus slot state, ID or count")
        else:
            record = pdu[2:]
            if struct.unpack(">HI", record[:6]) != slot.key:
                raise ValueError("Wrong response owner")
            response = Response(record, {"slot": slot.index, "transaction_id": tid})
            replies.append(response)
            self.recent[tid] = pdu, response
            if len(self.recent) > 16:
                self.recent.pop(next(iter(self.recent)))
            self._request(slot, 149, slot.token)

    def _flush(self):
        if self.tx:
            try:
                count = self.sock.send(self.tx)
            except BlockingIOError:
                return
            if not count:
                raise ConnectionError("Short Modbus write")
            del self.tx[:count]

    def poll(self):
        self._connect()
        replies = []
        if not self.connected:
            return replies
        try:
            now = monotonic()
            if any(now >= deadline for _, _, _, deadline in self.pending.values()):
                raise TimeoutError("Modbus transaction timeout")
            for slot in self.slots.values():
                if slot.next_poll and now >= slot.next_poll:
                    self._request(slot, 70, 9)
            self._flush()
            data = self.sock.recv(8192)
            if not data:
                raise ConnectionError("Modbus disconnected")
            self.rx.extend(data)
            while len(self.rx) >= 7:
                tid, protocol, length, unit = struct.unpack_from(">HHHB", self.rx)
                if protocol or unit != 1 or not 2 <= length <= 254:
                    raise ValueError("Invalid Modbus header")
                if len(self.rx) < 6 + length:
                    break
                self._reply(tid, bytes(self.rx[7:6+length]), replies)
                del self.rx[:6+length]
            self._flush()
        except BlockingIOError:
            pass
        except OSError:
            # The controlled interruption resets B's slot bank. Never replay old writes.
            self.close()
            self.retry_at = monotonic() + .1
        return replies
