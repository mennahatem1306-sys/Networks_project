"""Nonblocking eight-slot client for Aya's proposed Modbus contract (desktop only)."""

import struct
from time import perf_counter_ns

from . import Response


class ModbusSession:
    def __init__(self, owner):
        self.owner = owner
        self.tokens = [0] * 8
        self.tid = 0
        self.reset()

    def reset(self):
        self.buffer = bytearray()
        self.transactions = {}
        self.finished_reads = {}
        self.slots = [None] * 8

    def request(self, slot, kind, fc, address, value, data=b""):
        self.tid += 1
        if self.tid > 65535:
            raise ValueError("Modbus transaction ID exhausted")
        pdu = struct.pack("!BHH", fc, address, value)
        if data:
            pdu += bytes([len(data)]) + data
        self.transactions[self.tid] = (slot, kind, pdu)
        self.owner.output.extend(struct.pack("!HHHB", self.tid, 0, len(pdu) + 1, 1) + pdu)

    def submit(self, record):
        try:
            index = self.slots.index(None)
        except ValueError as exc:
            raise OSError("All eight native Modbus slots are occupied") from exc
        self.tokens[index] += 1
        self.slots[index] = dict(record=record, token=self.tokens[index], stage="stage",
                                deadline=perf_counter_ns() + 1_000_000_000, poll_at=0)
        self.request(index, "stage", 16, index * 160, len(record) // 2, record)

    def release(self, index):
        slot = self.slots[index]
        if slot["stage"] == "release":
            return
        slot["stage"] = "release"
        self.request(index, "release", 6, index * 160 + 149, slot["token"])

    def poll(self, now):
        for index, slot in enumerate(self.slots):
            if not slot:
                continue
            if now >= slot["deadline"] and slot["stage"] in ("waiting", "status"):
                self.release(index)
            elif slot["stage"] == "waiting" and now >= slot["poll_at"]:
                slot["stage"] = "status"
                self.request(index, "status", 3, index * 160 + 70, 9)

    def feed(self, data, now):
        self.buffer.extend(data)
        responses = []
        while len(self.buffer) >= 7:
            tid, proto, length, unit = struct.unpack("!HHHB", self.buffer[:7])
            if proto != 0 or unit != 1 or not 2 <= length <= 254:
                raise ValueError("Invalid native Modbus MBAP header")
            if len(self.buffer) < 6 + length:
                break
            pdu = bytes(self.buffer[7:6 + length])
            del self.buffer[:6 + length]
            transaction = self.transactions.pop(tid, None)
            if transaction is None:
                if tid in self.finished_reads:
                    record = self.finished_reads[tid]
                    if pdu != bytes([3, len(record)]) + record:
                        raise ValueError("Conflicting repeated Modbus response")
                    responses.append(Response(record, {"source_log_ref": "native-wire.jsonl", "transaction_id": tid}))
                continue
            index, kind, sent = transaction
            slot = self.slots[index]
            if not slot:
                continue
            if not pdu or pdu[0] & 128:
                raise ValueError("Native Modbus exception: " + pdu.hex())
            if pdu[0] != sent[0]:
                raise ValueError("Native Modbus response function mismatch")
            if kind in ("stage", "commit", "release"):
                if pdu != sent[:5]:
                    raise ValueError("Native Modbus write acknowledgement mismatch")
                if kind == "stage":
                    slot["stage"] = "commit"
                    self.request(index, "commit", 6, index * 160 + 69, slot["token"])
                elif kind == "commit":
                    slot["stage"] = "waiting"
                    slot["poll_at"] = now
                else:
                    self.slots[index] = None
            elif kind == "status":
                if len(pdu) != 20 or pdu[1] != 18:
                    raise ValueError("Invalid Modbus slot status length")
                body = pdu[2:]
                status = int.from_bytes(body[:2], "big")
                if status == 3:
                    if body[4:10] != slot["record"][:6] or body[10:16] != slot["record"][:6]:
                        raise ValueError("Modbus accepted/completed identifiers do not match")
                    if int.from_bytes(body[16:18], "big") != len(slot["record"]) // 2:
                        raise ValueError("Modbus response register count mismatch")
                    slot["stage"] = "read"
                    self.request(index, "read", 3, index * 160 + 80, len(slot["record"]) // 2)
                elif status == 2:
                    slot["stage"] = "waiting"
                    slot["poll_at"] = now + 5_000_000
                else:
                    raise ValueError("Unexpected Modbus slot state: " + str(status))
            else:
                if pdu[1] != len(slot["record"]) or len(pdu) != len(slot["record"]) + 2:
                    raise ValueError("Invalid Modbus ATR read length")
                record = pdu[2:]
                self.finished_reads[tid] = record
                responses.append(Response(record, {"source_log_ref": "native-wire.jsonl", "transaction_id": tid,
                                                   "slot": index, "token": slot["token"]}))
                self.release(index)
        return responses
