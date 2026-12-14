# Bassem dashboard connected to Menna's benchmark engine

The offline app serves Bassem's dashboard and calls Menna's existing Python
`BenchmarkRunner`. By default it uses `SimulatedAdapter` and `RealClock`: request pacing,
ATR validation, deadlines, counters, SQLite writes and CSV exports run in Python.
With the Python simulator, exported evidence is `SIMULATED`. The protocol
selection is a configuration label; it does not establish a USB, UDP, TCP,
MQTT or Modbus connection. Simulated RTT is not a physical protocol comparison.

The **Aya C++ station on this laptop** responder instead uses Aya's actual
inspection loop and TCP/UDP/Modbus code compiled for Windows. These runs use
real local sockets and are labelled `NATIVE_ESP32B`. They are software evidence,
not physical Wi-Fi or ESP32 measurements. See [Aya integration](milestone2-aya-integration.md).

## Start

From the repository root, using an environment containing `gateway/requirements.txt`:

```powershell
python -m uvicorn gateway.benchmark.web:app --host 127.0.0.1 --port 8002
```

Alternatively run `tools/start-offline-benchmark.ps1 -Python <python.exe path>`.
Open <http://127.0.0.1:8002/#benchmark-setup>. No firmware upload or ESP32 is required.
The separate `gateway.main:app` remains the hardware production entry point.

The offline page automatically selects **Gateway**, meaning the Python engine
on this laptop. **Simulation** in the source selector is Bassem's separate,
accelerated browser preview. The large offline banner identifies this server.
Production controls are disabled, both physical stations are offline, and the
MQTT connection panel is hidden. Production API commands are rejected.

1. Select single run, protocol label, payload size, rate, condition and repetition.
2. Click **Start benchmark**. Each run dispatches up to 500 actual engine requests.
3. Watch progress. A normal run takes about 50 seconds at 10/s or 10 seconds
   at 50/s, plus settlement/observation and local processing overhead.
4. **Cancel benchmark** stops dispatch, drains outstanding requests and then
   reports `CANCELLED`. Cancellation is not immediate completion.
5. Terminal runs show download links: aggregate summary CSV, evidence ZIP and
   per-run raw, summary, events, faults, security and configuration files.
6. A **Full suite** uses all 216 configurations sequentially, with 500 requests
   each. Real pacing means roughly two hours or longer; it is not necessary
   for checking one dashboard connection. Cancelled suites retain settled runs.

The metrics panel includes counts, achieved rate, mean/median/P95/sample SD,
jitter, goodput, recovery and success percentage. Unknown values display `—`.
For a suite the panel describes its current/last child run; aggregate downloads
include all recorded child runs.

## Files and state

- `gateway/benchmark/web.py`: offline FastAPI app and serial suite orchestration.
- `operator_ui/index.html`: Bassem's dashboard plus offline source/readiness
  handling and additional existing engine metrics.
- `tests/benchmark/test_web.py`: API/engine integration checks.
- `tools/start-offline-benchmark.ps1`: local launcher.

Results default to `%LOCALAPPDATA%/MCT431/m2-offline/`. Set
`MCT431_BENCHMARK_OUTPUT` before startup to choose another dedicated directory.
`benchmark_results.sqlite` contains engine measurements; the separate
`dashboard_requests.sqlite` persists UI request IDs and run membership. The
production database is never opened by this app.

Start requests are idempotent by persisted request ID and settings. Repeating
the same request returns the original job; reusing that ID with different
settings is rejected. One active job is allowed. Refresh/reconnection resolves
the saved job. Server restart interrupts unfinished work rather than resuming
or starting another run. Existing completed downloads remain available.
An interrupted job can export its settled child CSVs; an aggregate ZIP may be
unavailable if the process stopped before creating it.

## Verification

```powershell
python -m pip install -r tests/benchmark/requirements.txt
python -m unittest discover -s tests/benchmark
python -m unittest discover -s tests/gateway
node --test operator_ui/tests/operator-mqtt.test.mjs
```

Tests use a virtual clock to keep software checks short. Suite orchestration
is checked with a reduced two-run fixture, while matrix checks verify the real
216 × 500 configuration. These checks do not claim that the full hardware or
software suite was run. Real ESP32 mode handshakes/adapters, MQTT broker setup,
trust and permissions, and physical measurements remain separate integration work.
