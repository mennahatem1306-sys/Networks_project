# Milestone 2 offline software verification

Date: 12 December 2026. Scope: Menna's benchmark engine on a Windows laptop, with virtual software responders and one real localhost TCP echo peer.

## Checks performed

- 19 benchmark tests passed, including all golden vectors, malformed records, SLIP/TCP fragmentation, register packing, deterministic experiment enumeration, metrics, cancellation, stale and out-of-order responses, bounded outstanding work, late responses, unavailable transport, recovery failure, restart and database isolation.
- 30 existing Milestone 1 gateway/core tests passed.
- An independent C++17 host executable passed all 12 generated ATR vectors, all three payload sizes, boundary sequences and the standard CRC reference.
- Three 500-request runs completed with per-request CSV, event/fault CSV, summary and reproducible configuration exports.
- The 216 configurations were generated deterministically. The full 216-run experiment has not been executed on hardware.

| Demonstration | Requests | Unique valid replies | Observations |
| --- | ---: | ---: | --- |
| Normal deterministic simulator | 500 | 500 | All matching responses classified once. Virtual latency was configured as 5 ms. |
| Fault deterministic simulator | 500 | 482 | 18 timeouts, one duplicate, one corrupt response. Eight outstanding requests were reached. Simulated recovery took 2.005 s. |
| Localhost TCP, real sockets and clock | 500 | 500 | Fragmented binary TCP frames reassembled. Mean RTT 10.082 ms, P95 11.899 ms. Observed dispatch rate 46.841/s for a requested 50/s. |

The localhost rate includes Python, scheduler, SQLite and local operating-system overhead. These measurements characterize the software demonstration. The simulator's six protocol labels share one responder model and cannot support a protocol performance recommendation.

## Saved evidence

The delivery package's evidence directory contains benchmark_results.sqlite, run-00001 through run-00003, and eight plots. Each run has 500 original raw request rows, one summary, separate event and fault logs, a security CSV header, and benchmark_configuration.json.

The source includes fixtures/benchmark/atr-vectors.json, atr-vectors.h and experiment-matrix.json. The package includes the unit-test, Milestone 1 regression and C++ conformance output.

## Remaining team work

1. Review and approve the proposed adapter and mode/readiness interfaces with Fady, and the progress/result fields with Bassem.
2. Verify golden vectors on Zeina's and Aya's actual ESP32 firmware.
3. Connect the real USB, TCP, UDP, secure MQTT QoS 0/1 and Modbus transports through the agreed adapter interface.
4. Run pilots and the 216-case hardware matrix, collect packet/serial/broker evidence and regression/security tests.
5. Review scoring normalization before viewing hardware outcomes, then use measured results and mandatory production gates to justify the final protocol choice.
