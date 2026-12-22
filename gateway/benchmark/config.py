"""Immutable configuration and deterministic experiment enumeration."""

from dataclasses import asdict, dataclass
from hashlib import sha256
from itertools import product
import json

PROTOCOLS = ("usb", "tcp", "udp", "mqtt_q0", "mqtt_q1", "modbus")
CONDITIONS = ("normal", "fault")


@dataclass(frozen=True)
class RunConfig:
    protocol: str = "tcp"
    payload_len: int = 16
    request_rate: int = 10
    repetition: int = 1
    condition: str = "normal"
    request_count: int = 500
    deadline_ms: int = 1000
    max_outstanding: int = 8
    firmware_build: str = "unavailable-software-only"

    def __post_init__(self):
        if self.protocol not in PROTOCOLS or self.condition not in CONDITIONS:
            raise ValueError("Unknown protocol or condition")
        if type(self.payload_len) is not int or self.payload_len not in (16, 64, 128):
            raise ValueError("Invalid payload length")
        if type(self.request_rate) is not int or self.request_rate not in (10, 50):
            raise ValueError("Rate must be 10 or 50")
        if type(self.repetition) is not int or self.repetition not in (1, 2, 3):
            raise ValueError("Repetition must be 1..3")
        if type(self.request_count) is not int or not 1 <= self.request_count <= 500:
            raise ValueError("Request count must be 1..500")
        if type(self.deadline_ms) is not int or type(self.max_outstanding) is not int or self.deadline_ms != 1000 or self.max_outstanding != 8:
            raise ValueError("Baseline requires 1000 ms deadlines and eight outstanding")

    def as_dict(self):
        return asdict(self)

    @property
    def config_hash(self):
        return sha256(json.dumps(self.as_dict(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def experiment_matrix():
    return [RunConfig(protocol, payload, rate, repeat, condition)
            for protocol, payload, rate, repeat, condition in
            product(PROTOCOLS, (16, 64, 128), (10, 50), (1, 2, 3), CONDITIONS)]
