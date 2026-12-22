"""Publish byte-accurate Python and C++ golden vectors."""

from binascii import crc_hqx
import json
from pathlib import Path

from .atr import create_atr
from .framing import slip_encode, tcp_encode, to_registers


def generate(directory):
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    vectors = []
    arrays = ["// Generated ATR reference vectors. CRC-16/CCITT-FALSE.", "#pragma once", "#include <stdint.h>"]
    for length in (16, 64, 128):
        for seq in (0, 219, 499, 0xFFFFFFFF):
            record = create_atr(12, seq, length)
            name = f"atr_{length}_{seq}"
            vectors.append(dict(name=name, test_id=12, seq=seq, payload_len=length,
                                record_hex=record.hex(" "), crc_hex=record[-2:].hex(),
                                slip_hex=slip_encode(record).hex(" "), tcp_hex=tcp_encode(record).hex(" "),
                                modbus_registers=to_registers(record)))
            arrays.append(f"static const uint8_t {name}[] = {{" + ", ".join(f"0x{byte:02x}" for byte in record) + "};")
    original = create_atr(12, 0, 16)
    changed = bytearray(original)
    changed[8] ^= 1
    wrong_payload = bytes(changed[:-2])
    wrong_payload += crc_hqx(wrong_payload, 0xFFFF).to_bytes(2, "big")
    invalid = [
        dict(name="short", record_hex=original[:5].hex(), expected_error="INCOMPLETE_RECORD"),
        dict(name="wrong_size", record_hex=original[:-1].hex(), expected_error="LENGTH_MISMATCH"),
        dict(name="corrupt_after_crc", record_hex=bytes(changed).hex(), expected_error="CRC_MISMATCH"),
        dict(name="wrong_payload_valid_crc", record_hex=wrong_payload.hex(), expected_error="PAYLOAD_MISMATCH"),
        dict(name="old_test_id", record_hex=create_atr(11, 0, 16).hex(), expected_test_id=12, expected_error="STALE_TEST_ID"),
    ]
    content = dict(contract_version=1, standard_crc=dict(input_ascii="123456789", expected_hex="29b1"),
                   valid=vectors, invalid=invalid, evidence_kind="GENERATED_TEST_VECTORS")
    (target / "atr-vectors.json").write_text(json.dumps(content, indent=2), encoding="utf-8")
    (target / "atr-vectors.h").write_text("\n".join(arrays) + "\n", encoding="ascii")
    return content
