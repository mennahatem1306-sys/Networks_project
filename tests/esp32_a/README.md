# ESP32 A USB benchmark pilot

The Arduino sketch stays at 115200 baud, 8N1. Production uses the original
[M1 protocol](../../docs/protocol.md). These changes are confined to the board
and its host tests. The M1 gateway still handles production JSON only.

## Reproduce the software checks

From the repository root in PowerShell, use Python 3.11 and a C++17 compiler.
This example uses uv to run Zig without a global compiler install.

```powershell
New-Item -ItemType Directory -Force build/zeina | Out-Null
uv run --python 3.11 --with ziglang==0.13.0 python -m ziglang c++ -std=c++17 -Wall -Wextra -Werror -Iesp32_a_production tests/esp32_a/host_driver.cpp esp32_a_production/SerialProtocol.cpp esp32_a_production/ProductionStation.cpp -o build/zeina/station.exe
if ($LASTEXITCODE -ne 0) { throw "Host build failed" }
uv run --python 3.11 python tests/esp32_a/test_firmware.py --executable build/zeina/station.exe --report build/zeina/test-results.json
if ($LASTEXITCODE -ne 0) { throw "Firmware tests failed" }
uv run --python 3.11 python tests/esp32_a/export_trace.py --executable build/zeina/station.exe --benchmark --output build/zeina/usb-host-trace.jsonl
```

The JSONL trace contains M1 scenarios followed by the USB pilot. Each frame has
raw SLIP bytes, decoded fields and received/computed CRC values. The trace
uses a virtual clock and `hardware_test=false`. It cannot establish physical
RTT, throughput or recovery time. The queue test sends 500 records in groups
of up to eight, holds replies in the board's 8192-byte ring and drains them
with short writes. A separate test deliberately overfills the queue.

## Proposed gateway handshake for review with Fady

1. Complete the normal HELLO and SYNC_SESSION exchange. Continue JSON heartbeats
   every second in both modes. Keep the JSON sequence independent of binary data.
2. The gateway verifies IDLE, no pending configuration and no outstanding work.
   Stop dispatch and drain or expire requests before changing modes or runs.
   Only the gateway knows whether ESP32 B still has work.
3. Send a JSON control frame with header test ID zero. The following examples
   use session 9. Allocate fresh command IDs and a fresh nonzero test ID per run.

```json
{"schema_version":1,"device_id":0,"session_id":9,"msg_type":"SET_MODE","cmd_id":312,"operating_mode":"BENCHMARKING","test_id":12,"fault_profile":"NORMAL"}
```

4. Wait for DELIVERY_ACK, ACCEPTED, then COMPLETED with result READY and
   matching cmd_id and ref_msg_type. A rejection cannot activate a run.
   The first valid binary record fixes that run's payload size. For another
   run send SET_MODE with fresh IDs. A retry of the current command must
   preserve its fields and use a fresh JSON sequence. It never restarts faults.
5. To return to production after draining, omit both benchmark fields.

```json
{"schema_version":1,"device_id":0,"session_id":9,"msg_type":"SET_MODE","cmd_id":313,"operating_mode":"PRODUCTION"}
```

The board refuses a change while armed, producing, paused, awaiting report
receipts or holding unsent echoes. It rejects old runs and blocks production
permits, including cached replays, in benchmark mode. New sessions and faults
clear the active run. Binary records carry no session ID, so the gateway must
avoid recycling test IDs while old traffic could arrive, including after reconnect.
SET_MODE uses the existing 1536-command cache. Rekey while idle before exhaustion.

## Binary record and reference examples

Use big-endian uint16 test ID, uint32 sequence (0 through 499), uint16 payload
length, payload byte i equal to (seq + i) modulo 256, then CRC-16/CCITT-FALSE
over header and payload. SLIP-escape the entire record including CRC.
The board echoes the identical record. Invalid frames produce JSON errors
such as FRAME_ERROR, INVALID_LENGTH, CRC_ERROR, INVALID_SEQUENCE, INVALID_PAYLOAD,
STALE_MESSAGE or INVALID_STATE. Never count a JSON response as a valid echo.

These examples were calculated locally with Python binascii.crc_hqx and checked
against C++. Compare them with Menna's canonical fixtures before integration.

| Test ID | Sequence | Payload bytes | Unescaped record bytes | CRC hex |
| --- | --- | --- | --- | --- |
| 12 | 0 | 16 | 26 | 3C80 |
| 13 | 0 | 64 | 74 | 7968 |
| 14 | 0 | 128 | 138 | 02E9 |

The first request and reply both have these exact wire bytes.

```text
C0 00 0C 00 00 00 00 00 10 00 01 02 03 04 05 06 07 08 09 0A 0B 0C 0D 0E 0F 3C 80 C0
```

## Faults and hardware validation

Omitting fault_profile selects NORMAL. FAULT enables all four one-shot
events below. Each profile can also run alone. The disconnect is a logical
pause of binary replies. JSON heartbeats and control messages continue.

| Profile | Sequence | Action |
| --- | --- | --- |
| OMIT | 100 | Suppress one echo |
| DUPLICATE | 150 | Send the same record twice |
| CORRUPT | 200 | Flip bit zero of the first payload byte, preserving the original CRC |
| DISCONNECT | 300 | Suppress echoes for 2000 ms starting with this request |

Host diagnostics show event, test ID and sequence. The board keeps its last
eight fault events in `uartOutput.faults` for debugger inspection. Plain text
on the same UART would corrupt SLIP traffic.

Open `esp32_a_production/esp32_a_production.ino` in Arduino IDE with Espressif
core 3.3.3. Verify the correct board and port, compile and upload, then close
Serial Monitor. The build target used here is `esp32:esp32:esp32`.
After the gateway adapter is available, start with 500 requests at 10/s and
16-byte payloads. Save the actual USB trace, CRC checks and gateway timings.
Test all three sizes at 10/s and 50/s, record overflows and achieved rates,
then verify fault recovery and a complete production batch with both boards.
