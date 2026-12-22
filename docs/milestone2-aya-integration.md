# Aya's code connected to Menna's runner — desktop verification

Aya's `feature/m2-esp32b-aya` (a77d6d2) is merged into Menna's integration branch.
The physical ESP-IDF firmware source is retained. Changes to Aya's Windows test
substitutes bind local servers to 127.0.0.1 and let the adapter allocate private
ports. They do not change the firmware's deployed ports or message format.

## What is connected

```text
Bassem dashboard → Menna FastAPI → BenchmarkRunner → AyaNativeAdapter
                                                    ↓ local sockets
                              Aya's C++ inspection loop and responders
```

The native program links `inspection_station.cpp`, `benchmark.cpp`,
`benchmark_tcp.cpp` and `benchmark_server.cpp` against Windows substitutes for
ESP clock/network/platform functions. MQTT functions are explicitly stubbed.
It does not use the physical ESP32, Wi-Fi or production Gateway database.

The adapter establishes HELLO/SYNC_SESSION, checks DELIVERY_ACK, ACCEPTED and
COMPLETED/READY, selects one benchmark transport, keeps control heartbeats
alive, passes ATRs to the engine and restores PRODUCTION with `drained=true`
after settlement. It then stops only its own native child process. It uses
Aya's proposed SET_MODE contract, which still needs Fady's team approval.

TCP handles partial four-byte prefixes and records and reconnects without
retransmitting benchmark ATRs. UDP sends one ATR per datagram. Modbus uses
eight slots, FC16 stage, FC06 commit/release and FC03 status/response reads.
It checks transaction IDs, owner tokens, accepted/completed ATR identifiers
and response register counts. Duplicate response reads reach the runner's
duplicate detector. Reconnection retires in-flight transport work rather
than retrying benchmark records.

For fault runs, C++ is armed once with FAULT during SET_MODE. The Python runner
records expected triggers but does not inject a second set of faults.

## Build once and use the dashboard

On Windows, install Zig's Python package in the chosen compiler environment.
Use ArduinoJson 7.4.3's `src` folder installed by ESP-IDF's component manager.
The build does not require an attached board.

```powershell
./tools/build-aya-native.ps1 -ArduinoJsonInclude 'C:/path/to/ArduinoJson/src' -CompilerPython 'C:/path/to/python.exe'
python -m uvicorn gateway.benchmark.web:app --host 127.0.0.1 --port 8002
```

Open <http://127.0.0.1:8002/#benchmark-setup>. Keep Data source **Gateway** and
choose Offline responder **Aya C++ station on this laptop**. Select TCP, UDP
or Modbus, normal/fault, payload and rate, then **Start benchmark**. The native
choice is disabled when its executable has not been built. USB and MQTT and
the full-suite option are disabled for this responder; the API rejects them
too. The Python simulator retains its separate 216-configuration suite.

The default executable is `build/aya-native/aya_loop.exe` (generated, excluded
from Git). `MCT431_AYA_NATIVE_EXE` can select a trusted locally built executable.
The host harness uses dynamically allocated loopback ports, leaving hardware
ports 5001/5003/5002/502 untouched. Aya's original standalone smoke script still
uses its documented fixed ports when run independently.

CLI example:

```powershell
python -m gateway.benchmark run --adapter aya-native --protocol tcp --payload 16 --rate 50 --count 500 --condition fault --output results/aya-native
```

Native runs include `NATIVE_ESP32B` in raw CSV, summaries and database rows,
plus the executable SHA-256 in adapter metadata. They cannot be used by the
hardware-only protocol ranking function. The C++ program's host clock, fake
boot counter, zero heap/stack substitutes and Windows scheduling prevent
claims about ESP memory, Wi-Fi, physical throughput or timing.

## Saved evidence and observations — 14 December 2026

| Engine run in Aya integration dataset | Protocol | Payload | Condition | Requests | Valid | Missing | Duplicates | Corrupt | Recovery seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | TCP | 16 | normal | 12 | 12 | 0 | 0 | 0 | — |
| 2 | UDP | 64 | normal | 12 | 12 | 0 | 0 | 0 | — |
| 3 | Modbus | 128 | normal | 12 | 12 | 0 | 0 | 0 | — |
| 4 | TCP | 16 | fault | 500 | 482 | 18 | 1 | 1 | 2.057414 |
| 5 | UDP | 64 | fault | 500 | 482 | 18 | 1 | 1 | 2.0618839 |
| 6 | Modbus | 128 | fault | 500 | 479 | 21 | 1 | 1 | 2.1360842 |

All six experiments completed; fault runs intentionally contain missing/corrupt
responses. Modbus recorded eight out-of-order replies and correctly correlated
them. Counts are actual observations, not expected values substituted into CSV.
A separate browser-started TCP normal run, dashboard job 3 / engine run 3 in
the dashboard dataset, completed with 500/500 valid responses. Do not combine
the dataset-local run IDs as if they were globally unique.

Each run saves `raw.csv`, `summary.csv`, `events.csv`, `faults.csv`, `security.csv`,
`benchmark_configuration.json`, `native-control.jsonl`, `native-wire.jsonl`
and `native-station.log`. The JSONL files retain the actual control messages
and raw socket chunks/datagrams. They are not Wireshark `.pcapng` captures.
Terminal dashboard runs offer the same files and an evidence ZIP.

Checks completed:

- Aya's C++ unit checks: 1,500 reordered frames, repeats, faults, eight slots,
  busy writes and stale release protection.
- Menna's 12 canonical ATR vectors: all format checks match; the nine in-range
  requests pass and the three UINT32_MAX examples are correctly refused as
  outside the 0..499 experiment range.
- Four new Python/C++ integration tests, including all nine combinations of
  three protocols × three payload sizes, CRC/stale-run rejection, production
  isolation, cancellation with native logs and refusal of stubbed transports.
- Aya's seven original loopback scenarios: TCP, TCP faults, UDP, Modbus,
  production rules/deduplication, heartbeat loss and result retry exhaustion.
- Seven Aya helper tests, nineteen engine checks, eight dashboard API checks,
  thirty production Gateway checks and Bassem's MQTT-client stub check pass.

## Still pending

MQTT TLS/QoS/broker ACL verification, Fady's real transport/mode/security
integration, physical ESP32 flashing, Wi-Fi and hardware timing/memory tests,
annotated hardware captures and the complete formal experiment matrix remain
pending. No ESP-IDF device build, physical upload or hardware pass is claimed
by this desktop integration. Normal mode and production behavior must be
verified again on the physical boards.
