# Menna's Milestone 2 benchmark implementation

This branch implements Menna's hardware-independent work from pages 9, 15–18 and 29–31 of the team's 11 December 2026 handoff. Development results are software evidence. Hardware measurements, secure deployment and device integration require the team's later work.

## Run on a laptop

Run these commands from the repository root with Python 3.11 or newer.

```powershell
python -m gateway.benchmark fixtures --output fixtures/benchmark
python -m gateway.benchmark matrix --output fixtures/benchmark
python -m unittest discover -s tests/benchmark -v
python -m gateway.benchmark run --adapter simulated --protocol tcp --rate 50 --output results/m2-software
python -m gateway.benchmark run --adapter simulated --protocol tcp --rate 50 --condition fault --output results/m2-software
python -m gateway.benchmark run --adapter localhost-tcp --protocol tcp --rate 50 --output results/m2-software
python -m pip install -r gateway/benchmark/requirements.txt
python -m gateway.benchmark plot --output results/m2-software
```

Each normal run has 500 requests. The localhost TCP run takes at least ten seconds at 50 requests/s. It uses a real loopback socket with a local echo peer in the ESP32 client's role, including fragmented length prefixes. Its listener uses an available port on 127.0.0.1. The virtual-time simulator exercises the scheduler and database without waiting for the full experiment duration.

`python -m gateway.benchmark run --adapter simulated --full-suite --output results/m2-simulated-suite` exercises all 216 configurations against the software responder. The six protocol names are labels in this simulated suite. Only the localhost TCP demonstration exercises an actual transport. Hardware integration is guarded until the team agrees its mode/readiness API.

## Files

| File under gateway/benchmark | Responsibility |
| --- | --- |
| atr.py | ATR generation and validation, including payload regeneration and CRC |
| framing.py | Incremental binary SLIP/TCP decoders, Modbus register packing |
| fixtures.py | JSON and C++ golden vectors, negative vectors |
| config.py | Validated configuration and deterministic 216-case matrix |
| scheduler.py | Monotonic/virtual clocks and paced sends without catch-up bursts |
| faults.py | Fixed omit/duplicate/corrupt/disconnect schedule |
| runner.py | Run lifecycle, eight pending requests, deadlines, matching and cancellation |
| adapters/ | Proposed transport interface, simulated responder and localhost TCP peer |
| metrics.py | Statistics calculated from settled request/event rows |
| database.py | Dedicated SQLite schema, transactional writes, restart handling, single controller lock |
| export.py | Per-run raw, summary, event, fault and security CSV, configuration JSON |
| plotting.py | Figures generated from CSV with explicit software-evidence titles |
| scoring.py | Proposed weighted rubric with mandatory hardware/production gates |

## Binary ATR contract v1

The header is big-endian `>HIH`: test_id uint16, seq uint32, payload_len uint16. It is followed by exactly 16, 64 or 128 bytes and a big-endian CRC16. Payload byte i is `(seq + i) mod 256`. CRC-16/CCITT-FALSE uses polynomial 0x1021, init 0xFFFF, no reflection, xorout 0. The CRC covers header plus payload. ASCII 123456789 produces 0x29B1.

Complete lengths are 26, 74 and 138 bytes. Benchmark IDs are 1–65535. ID zero remains reserved for production. The database allocates test_id monotonically and never recycles one within that dataset. Every run gets a separate run_id and sequences 0–499. A partial development run can request fewer messages, and exports state that denominator.

The vectors in `fixtures/benchmark/atr-vectors.json` include boundary sequences and escaping cases. `atr-vectors.h` contains identical byte arrays for C++ conformance. The original production serial validator remains in its existing module.

An independent host C++ checker is in `tests/benchmark/check_atr_vectors.cpp`. Compile it with a C++17 compiler and run the executable to verify the shared arrays, header, payload generation and CRC against independently written C++. This check passed on the development laptop. ESP32 firmware conformance still needs testing on the boards.

## Proposed adapter interface v1

This is a reviewable proposal for Fady, Zeina and Aya. Their integration approval is pending.

```python
adapter.evidence_kind  # SIMULATED or LOCALHOST_TCP in this offline implementation
adapter.prepare(config, test_id) -> dict
adapter.send_atr(record: bytes, correlation_key: tuple[int, int]) -> SendReceipt
adapter.poll(now_ns: int) -> list[Response]
adapter.inject_fault(fault: FaultSpec) -> None
adapter.close() -> None
```

Send and poll must be nonblocking. The runner calls poll and validates complete returned ATRs. A callback-based library can push bytes into its adapter's own queue, which poll drains. Responses contain complete unframed ATR bytes plus metadata such as a frame/log reference, slot, topic or port. Application transport ACKs are metadata and never a completed echo. Each adapter instance belongs to one run and close releases it. A production-mode service must authorize readiness before hardware adapters are enabled. No existing production controller or board source was edited.

For raw TCP the future hardware adapter must listen for the ESP32 B client on 5003. UDP 5002, secure MQTT QoS 0/1 and the Modbus slot transport remain teammate integration work. The register helper defines byte packing only. Numeric status/commit/release enums remain Aya/Fady's open contract.

## Timing and classification v1

- T0 is immediately before adapter submission. T1 is the gateway monotonic clock after complete ATR validation. A response must validate before the 1000 ms deadline to count.
- Sends are paced at 10 or 50/s with at most eight PENDING requests. Capacity pressure defers sends and increases schedule lag. The engine never starts a catch-up burst.
- A missing response settles as TIMEOUT with missing=1. Its response timestamp and RTT stay empty.
- A corrupt response creates a CORRUPT event and leaves the request pending for a possible valid response until its deadline.
- An old test_id creates a STALE event. A valid current test_id for an unsent sequence creates UNEXPECTED.
- A second valid response to a successful request creates DUPLICATE and never increments success or useful bytes.
- An on-time valid response with a lower sequence than the highest valid arrival is accepted and marked OUT_OF_ORDER.
- A late/cancelled response is logged as LATE. It cannot become SUCCESS. Independent event counts preserve repeated observations.
- Cancel stops dispatch, drains responses/expirations, and ends CANCELLED. An interrupted process is marked INTERRUPTED by the next controller opening the database.
- One controller owns the benchmark file at a time. A process and OS file lock prevents another controller from reclassifying its active runs as interrupted.

After the final request settles, the engine observes one extra second to log late/duplicate responses, with no further dispatch. This finite grace period is recorded in configuration. Responses after adapter closure cannot be observed by this runner and require transport logs.

## Metrics v1

The CSV preserves nanoseconds and the report converts to ms. Mean, median, P95 and sample SD use unique valid on-time successes. P95 uses nearest-rank `ceil(0.95*N)`. Sample SD is empty for fewer than two values. Jitter is the mean absolute RTT difference of valid pairs whose sequence numbers differ by exactly one. A timeout breaks that pair.

Achieved rate is `(dispatched_count-1)/(last_dispatch-first_dispatch)`. Success is unique correct on-time responses divided by configured request_count. Goodput is successful payload bytes divided by first actual dispatch through the last request response/deadline settlement. Headers, framing, duplicate bytes, invalid replies and the extra observation grace are excluded.

Recovery spans interruption start to the first on-time valid echo after its planned two-second end. No recovery leaves the numeric value empty and marks the run FAILED. In the simulator, disconnect means responder unavailability. Real adapters must record their specific mechanisms and actual reconnection times.

Omit at seq 100, duplicate at 150, corrupt-after-CRC at 200, and two-second interruption at 300 are enabled only in explicit fault runs. Production has no import or entry point that enables them.

## Persistence and exports

The independent database contains benchmark_runs, benchmark_requests, benchmark_events, fault_events and security_events. The engine refuses a file containing production tables.

Each `run-NNNNN/` folder contains raw.csv, summary.csv, events.csv, faults.csv, security.csv and benchmark_configuration.json. Security CSV has only its header until real broker/Gateway evidence is collected. Metadata identifies the software responder, evidence type, firmware/build input, configuration hash and metric algorithm. Fault schedules are preserved.

Use `python -m gateway.benchmark export --run-id 1 --output results/m2-software` to regenerate exports after restart. Use a new output directory for a new measurement dataset.

## Analysis proposal for team review

The handoff freezes criterion weights but leaves numeric normalization open. scoring.py proposes equal weighting over the same 36 condition cells per candidate, nearest-rank P95 and min/max normalization across candidates. Reliability, throughput and manual scores reward higher values. Latency, recovery, SD and jitter reward lower values. Equal measurements receive equal scores. Timing averages normalized SD and jitter. Throughput averages normalized goodput and achieved rate. Exact totals break ties by reliability, latency and then protocol name.

All production gates must pass with evidence references. Maintainability and security require reviewed 0–100 inputs. The scorer refuses simulated or localhost measurements, incomplete matrices, missing metrics and candidates without gates. The proposal must be reviewed before collecting/seeing hardware outcomes. No protocol recommendation has been produced.
