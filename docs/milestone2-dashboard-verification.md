# Offline dashboard integration verification — 14 December 2026

Bassem's `feature/m2-ui-bassem` was merged into Menna's
`feature/menna-m2-benchmark`. The new offline entry point is
`gateway.benchmark.web:app`. The production entry point remains `gateway.main:app`.

## Actual browser-driven runs

Both runs were started using the dashboard and processed by the Python engine
with `SimulatedAdapter` and a real monotonic clock. They used the TCP configuration
label, 16-byte payloads, 50 requests/second requested rate, repetition 1, and
500 requests. No physical TCP responder or ESP32 was contacted.

| Dashboard run | Condition | Valid | Missing | Duplicate events | Corrupt events | Recovery |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | normal | 500 | 0 | 0 | 0 | Not applicable |
| 2 | fault | 482 | 18 | 1 | 1 | 2.046226 seconds |

Both jobs settled as `COMPLETED`, meaning the configured experiment finished;
the controlled fault experiment intentionally includes failed requests. These
are **SIMULATED** measurements, not hardware results or protocol rankings.
Actual achieved rates were below the requested rate due to local pacing and
processing overhead and were exported without substitution.

The browser showed queued/progress/completed states, Python-generated metrics,
and CSV/ZIP links. Refresh during run 2 recovered the same saved job. A later
server restart preserved the completed job and downloads. The settings and
result header now restore the saved run's configuration after refresh.

Original per-run exports are in the local offline output directory described
in [the setup guide](milestone2-offline-dashboard.md). Each includes `raw.csv`,
`summary.csv`, `events.csv`, `faults.csv`, `security.csv` and
`benchmark_configuration.json`; ZIP checks succeeded. Security CSV headers do
not establish broker authorization: no real broker was involved.

## Automated checks

- 19 existing benchmark engine checks passed.
- 8 new API integration checks passed: status/WebSocket/assets, normal 500-request
  execution and exports, request-ID reconciliation/conflicts, cancellation and
  drain, controlled faults, input/artifact validation, reduced-suite sequencing,
  and completed-request persistence across server restart.
- 30 existing production Gateway regression checks passed.
- Bassem's Node MQTT client check passed with its stub broker client. This is
  not live WSS, certificate or ACL evidence.
- Inline dashboard JavaScript syntax and Git whitespace checks passed.

The full suite is available as 216 sequential 500-request runs. It was not
executed in full during this integration; orchestration used a two-run reduced
fixture, with the full matrix checked independently.

## Remaining integration

Physical USB mode handshakes and timing, Aya's real wireless responders,
Fady's hardware readiness/mode coordination and MQTT broker/security setup
remain pending. This offline server exposes no production hardware commands.
