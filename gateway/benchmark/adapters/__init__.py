"""Transport interface proposed for integration with Fady's adapters."""

from dataclasses import dataclass, field
from typing import Protocol

from ..faults import FaultSpec


@dataclass(frozen=True)
class Response:
    record: bytes
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class SendReceipt:
    metadata: dict = field(default_factory=dict)


class Adapter(Protocol):
    evidence_kind: str

    def prepare(self, config, test_id: int) -> dict: ...
    def send_atr(self, record: bytes, correlation_key: tuple[int, int]) -> SendReceipt: ...
    def poll(self, now_ns: int) -> list[Response]: ...
    def inject_fault(self, fault: FaultSpec) -> None: ...
    def close(self) -> None: ...
