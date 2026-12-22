"""Version 1 binary ATR contract, independent of production JSON."""

from binascii import crc_hqx
from dataclasses import dataclass
from struct import Struct

HEADER = Struct(">HIH")
PAYLOAD_LENGTHS = (16, 64, 128)


@dataclass(frozen=True)
class ValidationResult:
    valid: bool
    error: str | None = None
    test_id: int | None = None
    seq: int | None = None
    payload: bytes = b""
    crc_valid: bool | None = None
    payload_valid: bool | None = None


def uint(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def create_atr(test_id: int, seq: int, payload_len: int) -> bytes:
    if not uint(test_id, 65535) or test_id == 0:
        raise ValueError("Benchmark test_id must be 1..65535")
    if not uint(seq, 0xFFFFFFFF):
        raise ValueError("seq must be an unsigned 32-bit integer")
    if type(payload_len) is not int or payload_len not in PAYLOAD_LENGTHS:
        raise ValueError("payload_len must be 16, 64, or 128")
    payload = bytes((seq + index) % 256 for index in range(payload_len))
    record = HEADER.pack(test_id, seq, payload_len) + payload
    return record + crc_hqx(record, 0xFFFF).to_bytes(2, "big")


def validate_atr(record: bytes, expected_test_id=None) -> ValidationResult:
    if not isinstance(record, bytes) or len(record) < HEADER.size + 2:
        return ValidationResult(False, "INCOMPLETE_RECORD")
    test_id, seq, length = HEADER.unpack_from(record)
    if test_id == 0 or length not in PAYLOAD_LENGTHS:
        return ValidationResult(False, "INVALID_HEADER", test_id, seq)
    if len(record) != HEADER.size + length + 2:
        return ValidationResult(False, "LENGTH_MISMATCH", test_id, seq)
    payload = record[HEADER.size:-2]
    crc_valid = crc_hqx(record[:-2], 0xFFFF) == int.from_bytes(record[-2:], "big")
    payload_valid = payload == bytes((seq + index) % 256 for index in range(length))
    if not crc_valid:
        error = "CRC_MISMATCH"
    elif not payload_valid:
        error = "PAYLOAD_MISMATCH"
    elif expected_test_id is not None and test_id != expected_test_id:
        error = "STALE_TEST_ID"
    else:
        error = None
    return ValidationResult(error is None, error, test_id, seq, payload, crc_valid, payload_valid)
