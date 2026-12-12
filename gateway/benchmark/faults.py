"""Baseline deterministic fault positions and interruption duration."""

from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class FaultSpec:
    fault_type: str
    seq: int
    duration_ns: int = 0


DEFAULT_FAULTS = (
    FaultSpec("omit", 100),
    FaultSpec("duplicate", 150),
    FaultSpec("corrupt", 200),
    FaultSpec("disconnect", 300, 2_000_000_000),
)


def fault_configuration():
    return [asdict(fault) for fault in DEFAULT_FAULTS]
