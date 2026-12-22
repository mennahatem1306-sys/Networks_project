# Final production inspection protocol: custom TCP

`SELECTED_PRODUCTION_PROTOCOL = TCP`

The team explicitly confirmed this choice in the conversation. Production inspection retains the existing persistent ESP32 B client connection to the Gateway server on **TCP 5001**. This is distinct from binary ATR benchmarking on 5003. No firmware, communication format, Gateway state machine or historical evidence was replaced.

## Finalization scope and ownership

Aya retains ownership of `esp32_b_inspection/main/inspection_station.cpp`, its protocol/logic/platform services and firmware build configuration. Fady retains ownership of `gateway/transports/inspection_link.py`, `gateway/bridge.py`, `gateway/core/` and SQLite integration. Menna's finalization adds only protocol documentation and isolated software regression tools. No existing owner runtime file is edited. A separate worktree/branch preserves the earlier benchmark work and its unrelated `gateway/provision.py` local change.

The reviewed production base is commit `3f7d8c11ac10cd49f6a9874bb72402dbbc8c92c0`, following the `eadf751` integrated M2 baseline. Source/build hashes for this verification are recorded with its evidence package. Native executables are Windows software substitutes, not ESP32 images and not firmware to flash.

Start with:

- [Protocol contract](protocol.md): framing, identifiers, configuration, ACK/result stages, retries and recovery.
- [Architecture](architecture.md): selected inspection link and retained USB/Operator paths.
- [Verification](verification.md): actual software results, evidence strength and known limits.
- [Build and operation](build-and-operation.md): existing firmware build settings and manual hardware follow-up.

## Actual code flow

| Responsibility | Implementation |
|---|---|
| Reserve part/permit IDs and admit work | `GatewayController.request_production_permit`, `_admission` |
| Commit a produced part and create a queued job | `_result`, `_record_part` |
| Choose FIFO job and its inspection configuration | `next_inspection_job`, `_job_request`, `scheduler.py` |
| Route requests and set completion deadline | `TeamGateway._dispatch` |
| TCP connection, framing, transaction retries | `InspectionLink` |
| Session/config validation, job cache and actual verdict | `inspection_station.cpp`; `logic.h::inspectionFails` |
| Durable result, duplicate protection and counts | `GatewayController._result`, `_record_inspection` |
| Pause/resume/stop, batch completion, Fault/reset | `_check_operator`, `_run_operator`, `_settle`, `_abort` |

Actual PASS/FAIL is computed by B after the configured inspection duration. The Gateway commits B's validated verdict. An ATR echo, TCP ACK, accepted command or successful socket write never increments the inspection counters.

## Remaining production acceptance

The selected integration is software-verified. Prompt 5 must verify the exact deployed build on both physical ESP32 boards, using the human-operated batch controls and original capture/log evidence. Historical M1 TCP evidence and the earlier M2 completed batch remain credited within their recorded software scope. This work does not claim a new physical hardware PASS.
