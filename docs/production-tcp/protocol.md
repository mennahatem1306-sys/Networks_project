# Custom TCP production inspection message contract

This specification describes the existing selected implementation, not the benchmark ATR protocol. Gateway is the server on TCP 5001; ESP32 B is the client. B's USB cable may provide power or serve flashing/monitoring, but production messages use its Wi-Fi TCP connection.

## Framing and envelope

Each record is a four-byte unsigned **big-endian JSON byte length**, followed by exactly that many UTF-8 JSON bytes. The prefix excludes itself. Valid JSON body length is1–1024 bytes. TCP reads may split or combine records. No SLIP/ATR/CRC wrapper is used on this JSON connection. Network/TCP checksums and application validation are distinct from the USB ATR CRC checks.

Ordinary messages carry `schema_version=1`, `msg_type`, `device_id` (Gateway 0, B 2), current `session_id` and a per-direction increasing unsigned 32-bit `seq`. HELLO omits `session_id`. Each direction owns its sequence. Retransmission preserves logical IDs/content and uses a fresh transmission sequence. Do not equate sequence, command, job and part IDs.

| Identifier | Meaning and allocation |
|---|---|
| `cmd_id` | Gateway's durable command identity, including sync and configuration. |
| `part_id` | Gateway's durable production-part identity, reserved before the USB permit. |
| `job_id` | Gateway's durable inspection identity, allocated after a produced report commits. |
| `batch_id` | Production batch owning the part/job. |
| `config_version` | Immutable configuration reference captured for the relevant operation. |
| `session_id` / `boot_id` | Current connection/session binding and B's persistent boot counter. |

These are independent namespaces. `job_id` need not equal `part_id`. INSPECT_PART uses `job_id`, not an invented additional `cmd_id`; its upstream production permit is linked through the part row's `permit_cmd_id`.

## Session and readiness

1. B sends HELLO with schema/device/seq, `boot_id` and `device_state=SAFE_IDLE`, without session ID.
2. Gateway reserves a fresh session and sync command, and sends SYNC_SESSION with `cmd_id`, `target_device_id=2`, `target_boot_id`, session and seq.
3. B returns DELIVERY_ACK, ACCEPTED, then COMPLETED with `ref_msg_type=SYNC_SESSION`, original command ID and `result=READY`.
4. Gateway marks B online only after matching READY. New connection/boot does not resume an interrupted job or batch automatically.

Both sides send application HEARTBEAT messages every 1 s, with increasing `heartbeat_seq` and device state. B heartbeats also include `boot_id`. Missing valid heartbeat/handshake for 3 s is a communication failure. TCP ACKs do not replace application heartbeats.

## Configuration

Gateway sends SET_INSPECTION_CONFIG with common envelope plus `cmd_id`, `parent_cmd_id` when present, `config_version`, `inspection_time_ms`, `rule_n`, `rule_k`. The paired SET_PRODUCTION_CONFIG sent over USB to A carries its production cycle time. The parent SET_BATCH_CONFIG completes only after both devices confirm CONFIG_APPLIED.

| Field | Existing valid range |
|---|---|
| `inspection_time_ms`, A `cycle_time_ms` | Integer 1–3,600,000ms |
| `rule_n` | Integer 1–2,147,483,647 |
| `rule_k` | Signed 32-bit integer |
| `target_parts` | Integer 1–1000; locked during an active batch |

B replies DELIVERY_ACK, ACCEPTED and COMPLETED/CONFIG_APPLIED referencing the original config command. A pending configuration holds new dispatch. A new configuration may apply while accepted work finishes: an active job retains its original N/K/duration snapshot. Jobs dispatched after the change use the new inspection version. A part's earlier USB production configuration can therefore differ from its later inspection configuration during a runtime update; identifiers and per-operation versions must be checked at their correct boundaries.

B computes `FAIL iff (int64(part_id)+int64(K)) % int64(N) == 0`, otherwise PASS, after the job's stored inspection duration. This is the project's rule-based inspection; it is not a camera/sensor measurement.

## Inspection lifecycle

| Direction/message | Additional fields | Meaning |
|---|---|---|
| Gateway→B INSPECT_PART | `batch_id, part_id, job_id, config_version` | Submit one logical inspection. |
| B→Gateway DELIVERY_ACK | `job_id, ref_msg_type=INSPECT_PART` | Application message received; does not prove acceptance. |
| B→Gateway ACCEPTED | Same reference | Valid job accepted; not yet a verdict. |
| B→Gateway REJECTED | Reference plus `error_code` and optional reason | Request not accepted; the Gateway follows its Fault/abort policy. |
| B→Gateway INSPECTION_RESULT | `batch_id, part_id, job_id, config_version, result=PASS/FAIL, inspection_elapsed_ms` | Completed B-computed inspection. |
| Gateway→B DELIVERY_ACK | `job_id, ref_msg_type=INSPECTION_RESULT` | Receipt after safe result commit, or acknowledgement of an already committed identical result. |

ACKs carry the original operation identifier and current session; batch/part/config references come from the matching original request. ACKs are not themselves acknowledged. Configuration completion is COMPLETED/CONFIG_APPLIED; inspection completion is INSPECTION_RESULT, not a generic COMPLETED/VERDICT message.

## Gateway coordination and persistence

The Gateway serializes admission and SQLite transactions. A valid PART_PRODUCED is committed with the corresponding permit/part and creates a QUEUED inspection job. FIFO ordering uses job ID; at most one job is DISPATCHING/IN_PROGRESS, with **five waiting positions**. A reserved production permit occupies the admission budget and only one permit may be outstanding. Full waiting capacity prevents issuing another permit; it does not silently discard produced parts.

The Gateway verifies session, message schema/type, operation identity, batch, part, config version and verdict. The same transaction writes a completed inspection/report and increments Inspected and Accepted/Rejected once. Result receipt follows successful commit. Identical duplicate results are acknowledged without another increment; conflicting results are rejected. No manual count edits are required.

Completion requires verified PRODUCTION_FINISHED from A, no pending permit, no queued/active/unresolved inspections, no pending config, target produced and inspected counts, and reconciled verdict totals. Maintain `Accepted+Rejected=Inspected≤Produced≤Target`.

## Timeouts and bounded retries

| Mechanism | Actual implementation |
|---|---|
| Gateway initial delivery deadline |1s after original send. |
| After DELIVERY_ACK, before acceptance |2s allowance for acceptance. |
| First ACCEPTED | Completion deadline=`acceptance time+inspection_time+2s`. |
| Gateway retransmission interval |1s; same logical request, fresh sequence. |
| Gateway maximum sends |4 total = original+3 retransmissions; no fifth attempt. |
| B result receipt deadline |1s between result reports;4 total sends before safe disconnect. |
| B partial frame timeout | 2 s. Gateway also bounds readiness/heartbeat loss at 3 s. |
| B reconnect backoff | Starts 1 s, doubles to 10 s maximum; does not resume old work. |

Gateway request retries and B result retries are separate mechanisms. Results older than the job duration+2s from acceptance/first send are held LATE_UNVERIFIED; the core requires a verified same-ID request retry and matching result before late reconciliation. An old session/aborted operation is not made current by retransmission.

## Duplicate and stale rules

B caches accepted jobs per session. Repeated job ID with different batch/part/config is a conflict. An identical active request returns its status; an identical completed request returns the saved result without scheduling the inspection again. A retry must not allocate a new job ID.

B discards invalid session/sequence messages and rejects configuration conflicts. Gateway guards old sessions before applying results, and its core rejects unknown/stale/aborted operations and conflicting report contents. A previously committed duplicate is different from a stale-session rejection; both have separate regression evidence.

## Controls and safe recovery

Start arms A before work admission. Pause settles accepted work and holds further dispatch while preserving the queue; Resume continues that same batch. B has no new pause/resume wire command: Gateway coordination implements that behavior. Stop settles outstanding active work and marks the partial batch ABORTED, preserving committed counts.

Communication failure/retry exhaustion enters FAULT, aborts the active batch, retires queued/active work appropriately and invalidates sessions. Fresh HELLO/SYNC/READY establishes online devices, but does not clear FAULT. RESET_FAULT requires both verified fresh sessions, followed by settings application and a new human-started batch. An aborted batch stays ABORTED.

## Limits and security

Per B session, accepted jobs are capped at 1000 and config commands at 256, without eviction. Safe session renewal is required at capacity. IDs must not wrap. The selected production path remains plaintext TCP on an isolated authorized lab network; this finalization adds no TLS or authentication. It does not claim broker security proves inspection-link security. Physical timing, deployed-build verification and hardware fault recovery remain Prompt 5 work.
