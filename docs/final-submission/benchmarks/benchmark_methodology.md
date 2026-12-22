# Benchmark methodology and data dictionary

## Sources and scope

This is a read-only retrospective audit of physical-hardware-labelled records and original exports, not a new experiment. Technical Baseline v1.0 timing/statistics guidance is preserved in `reference_sources/handoff.txt` (baseline pages 15–17), supported by the project brief and copied implementation references `metrics.py`, `runner.py`, `export.py` and `milestone2-benchmark.md`. Recorded metric definitions were checked against independent calculations; implementation references are not a substitute for original observations.

Original database connections were read-only; SQLite backup produced consistent snapshots. SHA-256 hashes, paths and snapshot checks are in `audit_provenance.json`. Benchmarks, firmware and database counters were never operated or changed. Original exported bytes are kept separate from derived tables and derived database exports.

## Run identity and populations

The cell key is protocol, payload length, requested rate, condition and repetition. `run_id` identifies an attempt; `test_id` identifies its on-wire benchmark ATR test. Request `seq` is local to that test. Do not confuse these with production batch/part/job identifiers or application event IDs.

One `raw.csv` row represents one request, with one final request classification. `events.csv` records observations, so repeated, late and corrupt events can coexist with a request's timeout. Aggregate event categories must not be summed as though mutually exclusive request counts. Readiness probes and simulated browser preview data are outside the 216-cell hardware matrix.

The primary selection is first COMPLETED HARDWARE attempt per cell, with documented pre-fix TCP diagnostic Run40 excluded. Failed/cancelled/extra completed attempts remain available separately. No run is excluded for unfavorable measured performance. All primary runs have 500 dispatched requests and unique sequence numbers 0–499.

## Timing and metric formulas

T0 is monotonic dispatch time just before adapter submission. T1 is recorded only after a complete returned ATR has passed identity, size, deterministic payload and CRC validation. The application deadline is 1000 ms from actual dispatch. A unique validated response before that deadline contributes SUCCESS and RTT. Missing responses receive no synthetic RTT.

| Output field | Definition and units |
|---|---|
| `mean_rtt_ms` | Arithmetic mean of unique on-time valid T1−T0 values, milliseconds. |
| `median_rtt_ms` | Standard sample median of those RTT values, milliseconds. |
| `p95_rtt_ms` | Nearest-rank percentile: sorted RTT at rank ceil(0.95 × N), one-based. |
| `sample_sd_rtt_ms` | Within-run RTT sample SD, denominator N−1. Undefined if fewer than two valid RTTs. |
| `jitter_ms` | Mean absolute RTT difference for consecutive request sequences that both have valid on-time RTTs. A failed sequence breaks the pair. |
| `achieved_rate_msg_s` | (number dispatched−1) / (last dispatch−first dispatch), seconds. Separate from requested rate. |
| `observation_seconds` | Last request-settlement monotonic run end minus first dispatch. Excludes the subsequent one-second extra observation grace. |
| `goodput_bytes_s` | Valid on-time responses × useful payload bytes / observation_seconds. Excludes protocol/TLS/ATR overhead and late/duplicate bytes. |
| `success_percent` | 100 × valid on-time unique requests / configured request count (500 in primary runs). |
| `timeout_count`, `send_error_count` | Final per-request TIMEOUT and SEND_ERROR status counts. These are distinct. |
| `missing_count` | Sum of recorded per-request missing flags. Not a direct measure of RF/network packet loss. |
| `late_count`, `duplicate_count`, `corrupt_count` | Corresponding application event counts, potentially overlapping or repeated for a sequence. |
| `out_of_order_count`, `stale_count` | Corresponding receiver-classified event counts; no inferred packet-level substitutions. |
| `unique_late_requests`, `unique_duplicate_requests`, `unique_corrupt_sequences` | Distinct sequences represented by the respective event classifications. |
| `recovery_seconds` | First on-time valid response at/after planned interruption end minus interruption enabled time. Includes the two-second interruption and subsequent recovery. |

Normal-run recovery is not applicable and remains blank, never a synthetic zero. Unavailable metrics remain blank. Partial attempts retain their configured denominator and actual dispatched count; no fabricated requests are added. `end_utc` can include post-run observation grace, so it must not replace the monotonic goodput denominator.

## Byte validation and evidence strength

Benchmark ATR layout: big-endian test ID (2 bytes), sequence (4), payload length (2), payload (16/64/128), CRC (2). Expected payload byte i is `(seq+i) mod 256`. CRC is CRC-16/CCITT-FALSE (polynomial 0x1021, initial 0xFFFF), calculated over header and payload and compared with the recorded CRC.

Recorded USB SLIP receipts require leading/trailing C0, DB DC escaping C0, and DB DD escaping DB. They establish what the adapter recorded/enqueued, not an independent physical UART trace. Decoded inbound response ATRs do not retain original SLIP escaping. These distinctions are maintained in validation states.

Original CSV rows and events are matched against snapshot records, including IDs, nanosecond timestamps, metadata, CRC/payload flags and configurations. Integer fields are exact; calculated floats use relative tolerance 1e-8 / absolute tolerance 1e-6. Matching stored metrics is necessary but not sufficient for independent packet evidence.

PCAP checks establish file readability, packet presence and recorded association. Runs68 and85 additionally have extracted original packet references with validated ATR occurrences. MQTT TLS ciphertext cannot by itself reveal benchmark payload IDs or QoS; application/broker evidence is required. No cryptographic decryption or attack was performed.

## Controlled faults and interpretation

FAULT schedule: omit sequence100, duplicate150, corrupt-after-CRC200, two-second responder/transport interruption300. Recorded arming is distinguished from observed effects. MQTT QoS0 Runs182/193 lack an observed duplicate despite arming. Recovery is independently derived from validated observations and compared with fault records.

USB fault is logical responder unavailability; it is not a physical USB unplug test. Network transport interruption/reopening can include reconnect and, for MQTT, TLS/client subscription behavior. Recovery therefore describes the implemented application path, not only the nominal transport.

The runner's eight-outstanding-request limit and slow responses/backpressure can reduce dispatch rate. Protocol-native behavior is included; missing events must not be interpreted as automatically retried application requests. Conditional successful-response RTT must always be read beside success and achieved rate.

## Repetitions and graphs

For each protocol/payload/rate/condition group, equal-weight arithmetic means of three run metrics are reported with between-repetition sample SD, min/max and each repetition. This between-run SD differs from within-run RTT SD. Secondary pooled-success RTT statistics are explicitly labelled; request observations are not treated as independent experimental repetitions.

Graph bars show three-run means, dots show individual repetitions and error bars show between-run sample SD, not confidence intervals. NORMAL/FAULT panels are separated; rate graphs include requested-rate reference lines. Heatmaps show mean counts per run and warn about overlapping categories.

Descriptive spread flags use max/min >2 for selected positive metrics or a success range ≥10 percentage points. With n=3 these are review flags, not statistical rejection tests. No outlier or unfavorable attempt is removed. Firmware and network phases are reported as confounders, and no causal protocol ranking or selection is performed.
