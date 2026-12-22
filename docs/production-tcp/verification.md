# Selected TCP integration verification

## Result

**Software verification PASS.** The existing production implementation supports the selected protocol; no test-supported production defect was found. Aya's firmware and Fady's runtime files are preserved. New tests and documentation finalize the selected contract without replacing it.

| Check | Actual result | Scope |
|---|---|---|
| Gateway M1/M2 and migration regressions |37 tests PASS | Temporary databases; controlled sessions; real Gateway/core Python code. |
| Zeina portable firmware regressions |53 tests PASS | Actual portable A code, host serial/clock substitutes. |
| Aya helper/framing regressions |7 tests PASS | Python framing/helper unit tests. |
| Aya C++ unit checks |PASS |1500 reordered ATR frames, duplicate/fault/slot safeguards; preserved regression scope. |
| Cross-team vector checks |PASS |12 format vectors;9 valid request sequences and3 intentional boundary refusals. |
| Aya M1 logic compile checks |PASS |Compile-time verdict arithmetic and clock-rollover assertions. |
| Selected production integration |7 scenarios PASS | Actual portable A/B C++ loops plus Gateway/core/SQLite on private localhost sockets. |

The captured final integration run passed these scenarios:

1. Normal batch:10 produced,10 inspected,7 accepted,3 rejected; each request has separate delivery/acceptance/result messages.
2. Runtime configuration/backpressure: N3/K0→N2/K1, production30→20ms, inspection400→80ms; already dispatched work keeps its old configuration/duration, later jobs use the new version. Five waiting slots block another permit without creating/discarding a part.
3. Start/Pause/Resume/Stop: paused settled counts stay stable, Resume preserves work, Stop marks the partial batch ABORTED, and a fresh batch can complete afterward.
4. Duplicate handling: an active request and a known completed request are repeated with fresh sequences; the cached result fields match, and the Gateway commits one completion without recounting a duplicate result.
5. Lost ACK: the test proxy drops only the first selected job's application delivery/acceptance pair. The Gateway retransmits the same logical job once with a new sequence; the original job completes and is committed once.
6. Retry exhaustion: the test proxy suppresses the selected job's application ACKs/results, while heartbeats continue. Four sends occur, no fifth; RETRY_EXHAUSTED enters FAULT and marks the batch ABORTED. Reconnect does not clear Fault.
7. Disconnect/stale recovery: a live batch is safely aborted; fresh sessions plus explicit Reset Fault allow recovery. An exact original old-session result frame is replayed and ignored before duplicate-result processing. The aborted batch stays ABORTED and a fresh batch completes.

## Evidence package

The new output folder `MCT431-M2-Production-TCP-Step3-20261222` contains:

- `unit-and-firmware-regressions/`: actual command outputs, return codes, timestamps and Zeina's test-result JSON.
- `software-with-loopback-captures/`: one original localhost PCAP per case, original per-frame TCP bytes and decoded messages, native SLIP traces, Gateway logs, B native logs and real temporary SQLite tables/events.
- `software-attempt-2/`: the earlier complete seven-case software pass without PCAP capture.
- `software-attempt-1/`: retained partial first attempt, including the initial runtime-test expectation failure. That harness incorrectly required previously completed jobs to use a future config. The expectation was corrected to distinguish already dispatched work from later work. No production fix was made to produce a pass.
- `evidence-analysis/`: per-case decoded PCAP message/frame references and capture/identity checks generated from the original files.

Captures are actual packets from **localhost software processes**, not ESP/Wi-Fi captures. Native serial traces are actual host-serialized SLIP bytes, not physical USB bus/UART observations. Every test dataset is marked hardware_test=false. No benchmark dataset, historical source database, live serial port or deployed Gateway was used or changed.

## Known limits and physical follow-up

No current ESP-IDF device build, flash, Wi-Fi timing/memory measurement or new physical production batch is claimed. Native B uses Windows clock/socket/boot substitutes and stubs unrelated MQTT benchmarking. Original TCP5001 runtime behavior is retained; tests remap only desktop ports to ephemeral127.0.0.1 endpoints so the live Gateway is not disturbed.

The selected link is plaintext TCP. The3s heartbeat watchdog can be affected by delayed radio/host scheduling. B retains1000 jobs and256 config commands per session; safe renewal is required at those limits. Exact old firmware-image attestation remains limited to the available historical records. The original benchmark worktree's unrelated local provisioning change is preserved separately.

Milestone1 physical PASS evidence and the previous M2 completed batch remain credited within their documented software scope. The new source hash/commit manifests establish this software verification scope; they do not retroactively attest historical flashes. Prompt5 must record the deployed source/image, real A USB traces, B Wi-Fi5001 capture, SQLite rows, and human-started batch/control/reliability results.

No production test hook was enabled or added by this finalization. Controlled drops/replay are confined to the disposable native proxy. The native build does not define the pre-existing MCT431 test macros; verify the actual device build flags during Prompt 5. Only test-owned child processes/captures were stopped. No hardware batch will start from these scripts.
