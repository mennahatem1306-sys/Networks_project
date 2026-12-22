# Final source and evidence handoff

The approved inspection production protocol is **custom TCP on port 5001**. ESP32 A uses USB serial; ESP32 B connects to the Gateway over Wi-Fi TCP. The separate Operator laptop uses the served browser dashboard through HTTP/WebSocket or authenticated MQTT over WSS. See [the selected production contract](../production-tcp/protocol.md), [architecture](../production-tcp/architecture.md) and [setup instructions](../milestone2-gateway.md).

The final export preserves the existing source layout inside `source_code/milestone2_current/`; use that directory as the repository root when building or starting the application. `source_code/milestone1_snapshot/` is a historical export of commit `21dddf1`, not replacement firmware. The full raw archive is prepared locally as `outputs/MCT431_Final_Submission.zip` outside the checkout. Large raw evidence is not silently omitted from the export: see the package MANIFEST, file-location map and capture index. Git publication and any Release upload require the owner's explicit approval.

## Results and qualifications

- 216 distinct official hardware configurations: six protocols × three payloads × two rates × two conditions × three repetitions, 500 requests each.
- 235 total attempts: 221 COMPLETED, eight CANCELLED and six FAILED. Lifecycle completion is not a 100% success claim. The 19 additional attempts remain identifiable.
- 229 original benchmark evidence ZIPs are available; six attempts lack one. All 216 official configurations have original ZIP/raw data. TCP run 60 retains its two late responses.
- Ten final production cases are documented: seven PASS, Test03 PASS_WITH_OBSERVED_RETRIES, Test07 PASS_WITH_RECOVERY_ANOMALY and Test08 PASS_WITH_EXECUTION_TRACE_LIMITATION.
- MQTT Operator tests 1–5 PASS; connectivity/status test 6 retains its documented scope. MQTT PUBACK is not application acceptance or inspection completion.

Read [completeness and limitations](completeness.md) before writing the university conclusion. No unconditional unattended-production readiness is claimed. Existing Milestone 1 evidence remains in [evidence](../../evidence/).

## Source and team map

| Area | Path | Responsibility |
|---|---|---|
| Production station / USB SLIP and ATR | `esp32_a_production/` | Zeina |
| Inspection station / benchmark network responders | `esp32_b_inspection/` | Aya |
| State, queue, sessions, SQLite and MQTT routing | `gateway/` | Fady, integrated with Menna's transports/harness |
| Operator dashboard / HTTP, WebSocket and MQTT WSS | `operator_ui/` | Bassem |
| Benchmark runner, transport integration, evidence and analysis | `gateway/benchmark/`, `tests/`, `tools/`, evidence export | Menna |

These describe ownership and integration roles, not invented commit percentages. Milestone 2 teammate branch tips are ancestors of the working branch. The older `ESPA` branch has a historical independent commit; current A firmware supersedes it and is not replaced. Fady's integration originated from the supplied handoff ZIP.

## Reproduce without copying private files

Install dependencies from `gateway/requirements.txt` and, for software checks, `tests/benchmark/requirements.txt`. Follow the current [Gateway guide](../milestone2-gateway.md) and [production build guide](../production-tcp/build-and-operation.md). Use configuration examples and `gateway.provision` to generate new lab credentials/certificates outside the checkout. Never copy live `mqtt_local.h`, private JSON, `sdkconfig`, password stores or certificate private keys into the submission. Configure current addresses rather than historical evidence IPs.

Offline verification performed during packaging: 37 Gateway tests, seven Aya helper tests, 53 ESP32 A host tests, fresh A/B native compilations, cross-team vectors and Python syntax. The first Gateway check used the wrong working directory and failed imports; both that attempt and the corrected passing check are preserved. No new production batches, hardware benchmarks or firmware uploads were performed.

`tools/verify-submission.py` verifies an extracted package's checksum list without touching hardware. Summary CSVs and evidence indexes accompany this handoff; original captures, logs, snapshots and ZIPs are in the full local export. Missing captures and logs are recorded as missing rather than inferred from summaries.
