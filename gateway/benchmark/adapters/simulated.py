"""A deterministic software responder; protocol names are configuration labels."""

import heapq

from ..atr import validate_atr
from . import Response, SendReceipt


class SimulatedAdapter:
    evidence_kind = "SIMULATED"

    def __init__(self, clock, latency_ns=5_000_000, delays=None):
        self.clock = clock
        self.latency_ns = latency_ns
        self.delays = delays or {}
        self.responses = []
        self.serial = 0
        self.faults = {}
        self.unavailable_until = -1

    def prepare(self, config, test_id):
        self.config = config
        self.test_id = test_id
        return {"responder": "simulated", "clock": type(self.clock).__name__,
                "protocol_exercised": False}

    def inject_fault(self, fault):
        self.faults[fault.seq] = fault
        if fault.fault_type == "disconnect":
            self.unavailable_until = self.clock.now_ns() + fault.duration_ns

    def enqueue(self, when, record):
        self.serial += 1
        heapq.heappush(self.responses, (when, self.serial, record))

    def send_atr(self, record, correlation_key):
        result = validate_atr(record, self.test_id)
        if not result.valid or correlation_key != (result.test_id, result.seq):
            raise ValueError("Invalid simulated request")
        now = self.clock.now_ns()
        fault = self.faults.get(result.seq)
        if now < self.unavailable_until or (fault and fault.fault_type == "omit"):
            return SendReceipt({"responder": "simulated", "effect": "no_echo"})
        when = now + self.delays.get(result.seq, self.latency_ns)
        returned = record
        if fault and fault.fault_type == "corrupt":
            changed = bytearray(record)
            changed[8] ^= 1
            returned = bytes(changed)
        self.enqueue(when, returned)
        if fault and fault.fault_type == "duplicate":
            self.enqueue(when + 1_000_000, returned)
        return SendReceipt({"responder": "simulated"})

    def poll(self, now_ns):
        replies = []
        while self.responses and self.responses[0][0] <= now_ns:
            _, _, record = heapq.heappop(self.responses)
            replies.append(Response(record, {"source_log_ref": "software-event-log"}))
        return replies

    def close(self):
        self.responses.clear()
