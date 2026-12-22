# Menna's offline handoff

## What is ready

The branch `feature/menna-m2-benchmark` contains the ATR reference, framing helpers, fixtures, benchmark runner, scheduler, fault schedule, classifications, separate SQLite database, exports, plots and analysis proposal. Everything is exercised with software responders. The interface is available for teammate review in `docs/milestone2-benchmark.md`.

Send Zeina and Aya `fixtures/benchmark/atr-vectors.json` and `atr-vectors.h`. Their firmware should validate and echo the same record bytes. Send Fady the adapter contract and runner start/cancel/snapshot methods. Send Bassem an exported snapshot and summary.csv so his dashboard can display the progress and results.

## What remains

| Owner | Next integration deliverable |
| --- | --- |
| Menna + Fady | Approve adapter types, clock ownership, mode/READY gating and UI/API lifecycle. Connect real adapters. |
| Zeina | Verify the golden vectors on ESP32 A and implement the binary benchmark serial branch. |
| Aya | Verify vectors and implement benchmark TCP 5003, UDP, MQTT and Modbus responders and fault hooks. |
| Fady | Provide transport adapters, mode integration, secure broker/credentials and MQTT bridge. |
| Bassem | Wire dashboard start, progress, cancellation and export downloads to the agreed API. |
| Whole team | Run one real USB/TCP pilot, then all 216 real hardware experiments and regression/security tests. |
| Menna + team | Approve scoring normalization before hardware outcomes, then produce measured graphs and the final protocol choice. |

The software demonstration has no ESP32 measurements, Wi-Fi performance comparison, broker security evidence or physical fault recovery evidence. C++ fixtures are ready for board conformance. Their agreement with actual firmware remains a hardware integration check.

## Simple walkthrough

Start by reading atr.py. It creates the bytes that every board must understand. Then read adapters/simulated.py to see how a fake board returns them. runner.py sends the requests and checks the replies. database.py keeps the records, export.py produces CSV, and metrics.py calculates the measurements. The CLI in __main__.py runs the pieces together.
