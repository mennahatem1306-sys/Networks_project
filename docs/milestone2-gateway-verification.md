# Gateway verification record supplied by Fady

This is Fady’s supplied verification record. For independently rerun checks on the combined team code, see [the team integration record](milestone2-team-integration.md).

Windows, 14 December 2026. Python 3.11, Mosquitto 2.1.4 and Paho 2.1.0. The [setup guide](milestone2-gateway.md) identifies the source revisions and endpoint contract.

**All results below are software checks.** No physical ESP32, USB cable or lab Wi-Fi measurement was available. Do not use this table for protocol scoring or the final production decision.

## Test results

- Passed 37 gateway tests and 27 benchmark tests. The gateway tests include a two-device mode handshake, out-of-order stages, failed transitions, restart, persisted MQTT deduplication, authorization audit and fault-reset blocking during cleanup.
- A local Mosquitto process used disposable accounts and certificates. A real Uvicorn server returned HTTPS status and WSS snapshots with the generated CA. The operator received status and command events over MQTT/WSS. Bad login and a board publish to the command topic failed. The latter produced no command and left a denial in the broker log. PUBACK logging was present.
- Malformed JSON produced a SQLite rejection. A valid command with offline devices received delivery and rejection. Replay returned the same events for the one saved command. Changed content with the same ID was rejected. The successful three-stage sequence was checked with controlled device acknowledgements.
- The Windows host programs ran the A and B C++ loops. A used a pipe in place of the serial port. B used loopback sockets. Aya's native B harness stubs MQTT, so the MQTT checks used a separate software echo client through the TLS broker.

Each full pilot used 128 payload bytes, 50 requests/s configured, 500 requests, repetition 1 and the normal 1000 ms deadline. Fault rows show the observed counters from this run. Missing, duplicate and corrupt are separate observations and do not account for every invalid or unsent record. Scheduling and reconnect behavior can vary by host.

| Transport | Condition | Valid | Duplicates | Corrupt | Missing |
| --- | --- | ---: | ---: | ---: | ---: |
| USB framing | Normal | 500 | 0 | 0 | 0 |
| USB framing | Fault | 482 | 1 | 1 | 18 |
| TCP | Normal | 500 | 0 | 0 | 0 |
| TCP | Fault | 428 | 1 | 1 | 3 |
| UDP | Normal | 500 | 0 | 0 | 0 |
| UDP | Fault | 482 | 1 | 1 | 18 |
| Modbus TCP | Normal | 500 | 0 | 0 | 0 |
| Modbus TCP | Fault | 426 | 1 | 1 | 6 |
| MQTT QoS 0 | Normal software echo | 500 | — | — | — |
| MQTT QoS 1 | Normal software echo | 500 | — | — | — |

The firmware pilot verified recovery in all four fault cases and exported results. Production stayed at zero during benchmarking. Cancelling an in-flight USB run settled as `CANCELLED`. After returning to production the batch paused, resumed and completed with **10 produced, 10 inspected, 7 PASS and 3 FAIL**, using N=3 and K=0. Mode changes were rejected during active and paused work.

One additional short run stopped on an A heartbeat timeout after 10 of 16 records. The cause was not established. The immediate repeat and final short regression each returned 16/16 on all four paths and completed the batch. The gateway now also has a test for an explicit heartbeat fault during a run. Verify heartbeat stability under real lab load.

## Reproduce

Run from the checkout root with the environment from the [setup guide](milestone2-gateway.md). Enable Python assertions. The broker test binds only loopback ports 18883, 19002 and 18001. It cleans up its temporary folder and stops the broker.

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:PYTHONPATH = (Get-Location).Path
& $python -m unittest discover -s tests/gateway -v
& $python -m unittest discover -s tests/benchmark -v
& $python tests/integration/gateway_broker.py 'C:\Program Files\mosquitto' --full
```

For the firmware loopback, first build `build/zeina/station.exe` with [A's host build instructions](../tests/esp32_a/README.md). Use the following commands on a fresh Windows checkout. If the worktree or ArduinoJson source is already present, reuse it. Leave TCP 5001, 5003 and 502 and UDP 5002 free. Windows host tests require no flashing.

```powershell
git fetch origin
git worktree add --detach build/aya a77d6d2
git clone --depth 1 --branch v7.4.3 https://github.com/bblanchon/ArduinoJson.git build/arduinojson
Push-Location build/aya/esp32_b_inspection
try {
    uv run --python 3.11 --with ziglang==0.13.0 python -m ziglang c++ -std=c++17 -Itests/host -Imain -I../../arduinojson/src tests/host/windows.cpp main/inspection_station.cpp main/benchmark.cpp main/benchmark_tcp.cpp main/benchmark_server.cpp -lws2_32 -o ../../aya_loop.exe
} finally {
    Pop-Location
}
& $python tests/integration/gateway_loopback.py build/zeina/station.exe build/aya_loop.exe --full
```

Omit `--full` for short smoke tests. Both scripts use temporary stores to isolate software data. The full four-transport test was followed by small changes to serial routing helpers, audit, status readiness and fault-reset guards. The final regression used the short pilots and reran the gateway suite.

## Remaining lab acceptance

1. Confirm both physical firmware builds, USB and Wi-Fi settings, real browser trust, board clock, TLS connection and subscription. Check both MQTT QoS levels with B's actual firmware and exercise the controlled fault schedule.
2. Run the instrumented hardware matrix. Keep partial runs, record the hardware and firmware identifiers, inspect recovery and capture the required packet, device and sanitized broker evidence.
3. Compare the eligible production candidates with the team's decision gates. The existing inspection link on TCP 5001 remains in service pending that comparison. Apply the chosen protocol and repeat the production batch and failure tests with the hardware.
