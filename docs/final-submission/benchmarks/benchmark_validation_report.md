# MCT431 Milestone 2 — final hardware benchmark verification

## Decision and scope

**216/216 required configuration cells are verified against original evidence ZIPs and frozen database records.** There are no detected primary request/metadata/CRC/payload or metric-recalculation errors. This establishes an analysis-ready application dataset, with explicitly limited independent wire evidence. **161 cells have no listed per-run warning; 55 have evidence or fault-observation warnings.** This is not a claim that every response succeeded, every capture exists, or every project requirement is proven.

No hardware benchmark was started or repeated. No recorded result, counter, firmware, production logic, GUI or live database was changed. No protocol has been selected. Repository branch: `feature/menna-m2-benchmark`; inspected revision: `3f7d8c11ac10cd49f6a9874bb72402dbbc8c92c0`. The pre-existing `gateway/provision.py` working-tree change was left untouched.

## Inventory reconciliation

The matrix is 6 protocol cases × 3 payloads × 2 requested rates × 3 repetitions × 2 conditions = **216**. Cases are USB, TCP, UDP, MQTT QoS 0, MQTT QoS 1 and Modbus TCP; payloads 16/64/128 bytes; requested rates 10/50 msg/s; NORMAL/FAULT; repetitions 1–3.

| Item | Verified count |
|---|---:|
| All hardware-labelled attempts | 235 |
| COMPLETED / CANCELLED / FAILED attempts | 221 / 8 / 6 |
| Primary configuration cells | 216 |
| Primary request records | 108,000 |
| On-time valid primary responses | 101,294 |
| Primary runs with 500/500 valid responses | 56 |
| Primary runs achieving at least 95% of requested dispatch rate | 43 |
| Original ZIPs available by distinct run | 229 |
| Primary ZIPs checked for integrity and metadata | 216 |
| Original CSV versus snapshot discrepancies | 0 |
| Independently recalculated summary discrepancies | 0 |
| Separate readiness probes, outside the matrix | 31 |

Every primary `raw.csv` has exactly 500 request rows and 500 unique sequence numbers, 0–499. The raw CSV is one row per request; `events.csv` can contain multiple observations for a request. All primary runs are labelled `HARDWARE`; simulated preview data were not used. COMPLETED is only a lifecycle state.

All 235 dashboard jobs reconcile one-to-one to engine runs with matching configuration and lifecycle status (`dashboard_reconciliation.csv`). The dashboard's stored request payload includes the legacy default `responder=simulated` even for these hardware jobs. In the inspected `web.py`, the configured hardware `adapter_factory` takes precedence over this offline default; the engine records HARDWARE and COM8/network-peer adapter metadata. This default string alone is not evidence of a simulated execution. The source copies `web.py`, `main.py` and `benchmark_link.py` preserve that distinction for review.

453 original ZIP file locations were indexed, including `C:/Users/Menna Hatem/Downloads/testing`, saved output directories, earlier downloads and runtime exports. 126 primary selected ZIPs came from the user's testing folder; 90 came from other saved original exports. Archive member contents showed no conflicting raw/summary/event/configuration versions. Original ZIP copies and extracted CSV bytes are preserved, with hashes and source paths. Six failed attempts have no original ZIP; their available frozen database data are separately labelled derived exports, never represented as original captures.

## Checks actually performed

- SQLite read-only backup snapshots, integrity and foreign-key checks for all three source databases.
- ZIP member CRC/integrity, required raw/configuration files, run/test/configuration metadata, canonical configuration hash and original CSV-to-database values.
- Request inventory, unique sequence IDs, exact integer timestamps, deadline classification, CRC/payload flags and absence of synthetic RTT values for failed requests.
- Independently decoded recorded ATR bytes: test ID, sequence, length, deterministic payload and CRC-16/CCITT-FALSE. SUCCESS events match request identities and timestamps. Recorded outbound USB SLIP receipts were decoded and checked for delimiters/escaping; this does not recreate missing inbound wire logs.
- A further independent classification pass checked all recorded response observations across all attempts: 104,922 successful-response events, 2,847 late events, 112 duplicate events and 112 corrupt events. Actual ATR bytes, CRC failure reasons, prior successful response identities and deadline/cancelled/settled conditions matched the recorded classifications with zero discrepancies. These counts cover all attempts, not just the 216 primary runs; see `response_classification_checks.csv` and `final_quality_checks.json`.
- Independent RTT, jitter, rate, goodput, outcome counts and recovery calculations; four planned FAULT hooks and two-second planned interruption interval.
- Associated PCAP files were parsed with `capinfos`, checked for nonzero packets and hashed. Presence/readability is not blanket packet-level validation of all 500 exchanges. MQTT captures contain TLS ciphertext; no TLS decryption was attempted.

## Primary selection and retained attempts

Use the first COMPLETED HARDWARE attempt per configuration, excluding documented pre-fix TCP diagnostic Run40. Select by run order, never by best metric or all-success outcome. The four extra completed repetitions remain in `additional_attempt_sensitivity.csv`, with both primary and alternate metrics. This consistent policy may differ from informal earlier chat tables that used a later rerun.

All 19 attempts outside the balanced primary comparison remain in `all_runs_inventory.csv` and `all_attempts_metrics.csv`:

| Run | Configuration | Lifecycle | Why outside primary comparison |
|---|---|---|---|
| 19 | usb / 16 B / 10 msg/s / fault / rep 3 | CANCELLED | Lifecycle CANCELLED; incomplete run retained separately |
| 34 | usb / 128 B / 10 msg/s / fault / rep 3 | FAILED | Lifecycle FAILED; incomplete run retained separately |
| 38 | usb / 128 B / 50 msg/s / fault / rep 3 | CANCELLED | Lifecycle CANCELLED; incomplete run retained separately |
| 40 | tcp / 16 B / 10 msg/s / normal / rep 1 | COMPLETED | Documented pre-fix TCP transport diagnostic; different firmware cohort; retained separately |
| 41 | tcp / 16 B / 10 msg/s / normal / rep 1 | CANCELLED | Lifecycle CANCELLED; incomplete run retained separately |
| 42 | tcp / 16 B / 10 msg/s / normal / rep 1 | CANCELLED | Lifecycle CANCELLED; incomplete run retained separately |
| 43 | tcp / 16 B / 10 msg/s / normal / rep 1 | CANCELLED | Lifecycle CANCELLED; incomplete run retained separately |
| 47 | tcp / 16 B / 50 msg/s / normal / rep 3 | FAILED | Lifecycle FAILED; incomplete run retained separately |
| 55 | tcp / 64 B / 50 msg/s / normal / rep 1 | COMPLETED | Additional completed attempt for an already represented cell; first-completed policy |
| 64 | tcp / 128 B / 50 msg/s / normal / rep 3 | CANCELLED | Lifecycle CANCELLED; incomplete run retained separately |
| 69 | tcp / 16 B / 50 msg/s / fault / rep 1 | COMPLETED | Additional completed attempt for an already represented cell; first-completed policy |
| 86 | udp / 16 B / 10 msg/s / normal / rep 2 | COMPLETED | Additional completed attempt for an already represented cell; first-completed policy |
| 145 | modbus / 64 B / 10 msg/s / fault / rep 1 | FAILED | Lifecycle FAILED; incomplete run retained separately |
| 147 | modbus / 64 B / 10 msg/s / fault / rep 2 | FAILED | Lifecycle FAILED; incomplete run retained separately |
| 155 | modbus / 128 B / 10 msg/s / fault / rep 3 | CANCELLED | Lifecycle CANCELLED; incomplete run retained separately |
| 176 | mqtt_q0 / 128 B / 50 msg/s / normal / rep 2 | FAILED | Lifecycle FAILED; incomplete run retained separately |
| 188 | mqtt_q0 / 64 B / 50 msg/s / fault / rep 3 | CANCELLED | Lifecycle CANCELLED; incomplete run retained separately |
| 194 | mqtt_q0 / 128 B / 10 msg/s / fault / rep 2 | COMPLETED | Additional completed attempt for an already represented cell; first-completed policy |
| 212 | mqtt_q1 / 128 B / 10 msg/s / normal / rep 2 | FAILED | Lifecycle FAILED; incomplete run retained separately |

Run40's documented unsupported `FIONREAD` TCP implementation produced zero valid responses, 494 send errors and six timeouts. It is retained as a pre-fix diagnostic, not silently deleted. Reference: `reference_sources/milestone2-tcp-connection-fix.md`.

**TCP Run60 stays in the primary comparison: 498 valid, two timeouts and two late response events.** No unfavorable completed observation was replaced to improve results.

## Supporting evidence gaps

- **36 primary USB runs:** recorded outbound SLIP receipts and decoded response ATR records exist, but continuous raw inbound SLIP UART logs are absent. Physical receive-side escaping cannot be re-established from decoded bytes.
- **17 primary TCP runs without associated original PCAP:** 45, 46, 48, 49, 50, 51, 52, 53, 54, 56, 57, 58, 59, 60, 61, 62, 63. The all-attempt missing-PCAP inventory has 19 entries because extra Run55 and pre-fix Run40 also lack captures.
- Original packets for primary Runs68 and85 were recovered from an existing shared capture. See `recovered_original_capture_extracts/` and its reference JSON files; these are filtered original packets, not generated traffic. Run44 is associated through the explicit fixed-full-validation run document.
- MQTT QoS 0 Runs182 and193 have a recorded duplicate hook but no observed duplicate classification. Their metrics are retained; successful duplicate-fault observation is unverified.
- All 216 primary `security.csv` exports contain zero rows. These files do not prove authentication/ACL negative tests. Production safety gates and broader security validation require their own evidence.

The machine-readable lists are `validation_issues.csv` and `missing_or_incomplete_evidence.csv`. Missing evidence cannot be manufactured retrospectively.

## Descriptive results, before any protocol selection

The following is an equal-weight overview across the 18 balanced cells per protocol/condition (three payloads × two rates × three repetitions). It mixes requested rates and payloads deliberately for an overview; use `protocol_summary.csv` and the six-panel graphs for like-for-like comparisons. RTT includes only valid on-time responses, so lower RTT can coexist with worse success. This table is not a ranking or causal transport comparison.

| Case | Condition | On-time success (%) | Mean RTT (ms) | Achieved dispatch rate (msg/s) |
|---|---|---:|---:|---:|
| USB | NORMAL | 100.000 | 40.326 | 17.965 |
| USB | FAULT | 96.400 | 40.513 | 16.699 |
| TCP | NORMAL | 99.978 | 140.389 | 13.443 |
| TCP | FAULT | 90.422 | 117.842 | 18.371 |
| UDP | NORMAL | 98.378 | 135.605 | 15.296 |
| UDP | FAULT | 95.122 | 89.973 | 17.597 |
| MQTT QoS 0 | NORMAL | 89.733 | 494.870 | 12.352 |
| MQTT QoS 0 | FAULT | 79.900 | 571.947 | 9.048 |
| MQTT QoS 1 | NORMAL | 96.156 | 365.645 | 9.709 |
| MQTT QoS 1 | FAULT | 91.489 | 336.373 | 11.612 |
| Modbus TCP | NORMAL | 99.900 | 151.561 | 17.744 |
| Modbus TCP | FAULT | 88.011 | 176.264 | 17.770 |

`protocol_summary.csv` contains 72 groups with all three repetitions, mean, between-repetition sample SD and min/max. There are 25 descriptive spread flags; no observations were removed. The 19 graph pairs (PNG/SVG) and combined PDF separate NORMAL and FAULT and show individual repetitions.

## Firmware and comparability limits

These labels are recorded in run metadata, not independent per-run binary attestations:

| Recorded firmware/build label | Primary runs |
|---|---:|
| `A-eadf751-core3.3.8_B-eadf751-idf6.1.1` | 36 |
| `A-eadf751-core3.3.8_B-tcppeek-1551c3a1dd5c-idf6.1.1` | 108 |
| `A-eadf751-core3.3.8_B-mqtt-tls-739e816ed849-idf6.1.1` | 72 |

Protocol collection occurred in chronological blocks, across firmware phases and network sessions rather than randomized interleaving. Wi-Fi variability, control-link watchdog behavior, eight-request backpressure, broker/TLS overhead and firmware changes limit causal interpretation. Requested 50 msg/s was often not achieved. Missing or late application responses do not by themselves identify packet loss, congestion, transport or firmware as the cause.

**Readiness:** the dataset is ready for transparent descriptive comparisons and a later qualified selection discussion. It is not sufficient for an unconditional claim that all captures/security checks exist or that one transport is intrinsically superior. Present these caveats and the verified results before choosing a protocol.

## Deliverables

- `configuration_checklist.csv`: one row per required cell; selected run/test IDs, metadata, additional attempts, paths and validation state.
- `all_runs_inventory.csv`: every attempt, lifecycle, source artifacts, recorded build and exclusion reason.
- `verified_hardware_results.csv`: independently calculated primary run measurements.
- `protocol_summary.csv`: 72 matched comparison groups, three repetitions and variation.
- `benchmark_anomalies.md`, `benchmark_methodology.md`, `missing_or_incomplete_evidence.csv`.
- `comparison_graphs.pdf`, `graphs/`, `graph_manifest.csv`.
- `source_snapshots/`, `original_zip_copies/`, `original_exports/`, reference sources and reproducible audit scripts.

Full paths are rooted at `C:\Users\Menna Hatem\Documents\Codex\2026-11-14\i-n\outputs\MCT431-M2-Final-Analysis-20261222`. Detailed provenance is in `audit_provenance.json`. Original source databases and original evidence files remain in place.
