# Combined Milestone 2 integration — 14 December 2026

Fady's supplied Gateway patch, based on `daf9249`, is integrated with the newer
team branch containing Aya's desktop adapters (`4e6abd6`). Shared runner and
dashboard-service conflicts were merged to preserve both live and offline paths.
Zeina's A firmware, Aya's M2 B firmware and Bassem's UI are included.

## Available applications

- `gateway.main:app`: Fady's live Gateway. Coordinates both board sessions and
  SET_MODE acknowledgements, owns USB, and routes USB/TCP/UDP/MQTT/Modbus
  benchmark adapters into Menna's runner. Both devices must confirm readiness.
  It does not substitute simulated replies when hardware is unavailable.
- `gateway.benchmark.web:app`: the preserved hardware-free dashboard on port
  8002. Choose Python simulator or Aya's actual C++ desktop responder. Existing
  saved runs and export links survive the update.

The live job API rejects explicit offline-responder selections. The hardware
runner requires a readiness gate. Repeated UI requests remain idempotent,
including saved requests from the version before responder selection existed.
Readiness probe test IDs and measurement test IDs share a durable allocator
so probes cannot cause reuse of an old measurement ID.

Fady's contribution adds six benchmark paths, MQTT operator command correlation
and durable deduplication, separate broker roles/ACL templates, private TLS
provisioning, the secure launcher, device fault cleanup and mode/restart guards.
The mode transition requires separate delivery, acceptance and READY stages
from both stations. Production stays blocked until the operator returns to it.

See [Fady's updated setup guide](milestone2-gateway.md) for physical lab startup.
The [verification record supplied by Fady](milestone2-gateway-verification.md)
describes his checks; the independently rerun combined checks are below.

## Independently verified here

All results below are **software-only**, using the actual A and B C++ loops.
A's serial port is replaced by a pipe preserving SLIP/ATR frames; B uses
loopback sockets. The live Gateway's adapters, core, API and runner are used.
The test explicitly labels those results `SIMULATED`, never `HARDWARE`.

- 37 Gateway tests passed, including the seven new mode/MQTT/restart tests.
- All 31 existing benchmark/API/native-adapter tests passed.
- Three added merge-boundary tests passed: live service rejects offline
  responder overrides, a not-ready live start allocates no job, and hardware
  adapters require readiness approval. Thus 34 benchmark checks passed in total.
- Bassem's MQTT-client stub check passed; it does not establish a broker connection.
- The short combined firmware pilot passed on all four non-MQTT paths.
- The full combined pilot ran 500 requests per normal/fault case, payload 128,
  requested rate 50/s, repetition 1, deadline 1000 ms and at most eight outstanding.

| Dataset engine run | Path | Condition | Valid / 500 | Missing | Send errors | Duplicate | Corrupt | Recovery seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | USB framing | normal | 500 | 0 | 0 | 0 | 0 | — |
| 2 | USB framing | fault | 482 | 18 | 0 | 1 | 1 | 2.1105224 |
| 3 | TCP | normal | 500 | 0 | 0 | 0 | 0 | — |
| 4 | TCP | fault | 443 | 3 | 54 | 1 | 1 | 2.0516362 |
| 5 | UDP | normal | 500 | 0 | 0 | 0 | 0 | — |
| 6 | UDP | fault | 482 | 18 | 0 | 1 | 1 | 2.1401102 |
| 7 | Modbus TCP | normal | 500 | 0 | 0 | 0 | 0 | — |
| 8 | Modbus TCP | fault | 418 | 6 | 76 | 1 | 1 | 2.3101039 |

All eight experiments settled as COMPLETED. Fault experiments intentionally
lose responses and prevent transmission while disconnected. Missing and send
errors are distinct; duplicate/corrupt observations are not extra unique parts.
These figures must not be used to rank physical protocols.

The same combined test then cancelled an active USB run (dataset run 9),
drained it, returned both stations to production and exercised Start, Pause
and Resume. Benchmarking produced no production parts. The final production
batch was COMPLETED with **10 produced, 10 inspected, 7 accepted and 3 rejected**.
Mode changes were refused during benchmark, active and paused work.

## Evidence and reproduction

The full-loopback evidence directory contains separate production, dashboard
and benchmark SQLite databases; nine per-run export directories; actual raw
USB native messages in `usb-native.jsonl`; and B's C++ diagnostic output in
`station-b-native.log`. SQLite integrity and ZIP integrity checks passed.
This is not a physical USB or Wireshark capture.

```powershell
python -m pip install -r gateway/requirements.txt -r tests/benchmark/requirements.txt
python -m unittest discover -s tests/gateway -v
python -m unittest discover -s tests/benchmark -v
$env:PYTHONPATH = (Get-Location).Path
python tests/integration/gateway_loopback.py <A-native-executable> <B-native-executable> --full --output <new-evidence-directory>
```

Build A using [Zeina's host instructions](../tests/esp32_a/README.md) and B using
[the Aya desktop integration guide](milestone2-aya-integration.md). The combined
test needs its fixed local ports free; the standalone Aya adapter uses private
dynamic ports. Neither test flashes a board.

## Acceptance still pending

Mosquitto is not installed on this laptop. Paho and cryptography dependencies
are installed and the MQTT command-handling/audit unit checks pass, but the
live Mosquitto TLS/WSS/ACL and MQTT echo integration script was **not rerun here**.
Fady supplied a record of his own broker test, not its original broker evidence.
No lab accounts were provisioned and no CA was imported into Windows/browser trust.

Physical ESP32 upload, USB/Wi-Fi timing, actual ESP32 B MQTT TLS/QoS, memory
measurements, annotated packet captures and the complete 216-experiment matrix
remain unverified. The current provisional production inspection path stays TCP
5001 pending the hardware comparison and agreed production protocol decision.
