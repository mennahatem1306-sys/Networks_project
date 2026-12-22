# Anomalies, exclusions and evidence limitations

## Preserved unfavorable observations

- TCP Run60: primary, 498 valid responses, two timeouts and two late events. It is not replaced or assigned artificial RTT values.
- Lifecycle COMPLETED does not mean 500 successes: only 56/216 primary runs achieved 500/500 on-time valid responses.
- Only 43/216 primary runs achieved at least 95% of their requested sending rate. Compare achieved rate and queue/backpressure evidence before interpreting throughput.
- 25 descriptive spread flags remain in `repetition_spread_flags.csv`. All repetitions remain in the graphs and summary. Variation can change apparent comparisons; no outliers were deleted.
- MQTT QoS0 duplicate hooks in Runs182 and193 have no observed duplicate event. These fault-observation gaps do not invalidate all their request measurements, but do prevent claiming every injected duplicate was observed.
- MQTT QoS1 Run234 has two duplicate events. Late repeated observations remain counted: Run205 seq320, Run208 seq271, Run209 seq304, Run211 seq278 and Run216 seq101 each appear twice as late events. Unique-sequence counts are also supplied.

## Incomplete and diagnostic attempts

Cancelled: 19, 38, 41, 42, 43, 64, 155, 188. Failed: 34, 47, 145, 147, 176, 212. These attempts remain in the inventory and all-attempt metrics, including partial request data. Six failed attempts have no original ZIP and are labelled accordingly; a read-only database export is not an original evidence ZIP.

- Run34: USB benchmark interrupted by ESP32 B's TCP control disconnection. A cross-device readiness dependency affected a USB measurement; this is not proof that USB transport itself failed.
- Run47: mode-transition rejection before adapter/sample preparation.
- Runs145,176,212: recorded handshake/heartbeat timeout; database error alone does not establish the network's root cause.
- Run147: Modbus 0x9006, an FC16 exception response with exception06 (device busy), associated with an occupied-slot condition. Do not label this simply an invalid function.
- Run40: COMPLETED pre-fix TCP diagnostic, zero valid responses, 494 send errors, six timeouts. The documented unsupported FIONREAD implementation explains cohort exclusion. Retained separately.

Additional completed attempts: Run55 versus primary54; Run69 versus primary68; Run86 versus primary85; Run194 versus primary193. `additional_attempt_sensitivity.csv` presents both sets of values. The primary policy is earliest eligible completion, not best success or lowest RTT.

## Missing or limited evidence

- 36 primary USB runs lack continuous original inbound raw SLIP UART logs. Outbound receipt bytes and decoded responses are available; these do not prove original receive-side SLIP escaping.
- 17 primary TCP runs lack associated original PCAP: 45,46,48,49,50,51,52,53,54,56,57,58,59,60,61,62,63. Across all attempts, 19 missing-PCAP entries also include40 and55.
- Runs68/85 have filtered original packets recovered from a shared capture, with explicit source/frame references. Run44 uses the documented full-validation capture mapping. No packets were synthesized.
- Available captures were parsed and hashed, but the audit does not assert packet-by-packet correspondence for every request in every run. MQTT captures contain TLS ciphertext; application ID/QoS interpretation comes from application/broker evidence, not visual plaintext packet inspection.
- Empty security exports cannot establish authentication failures, ACL enforcement or all production safety gates. Those checks need separate evidence before an overall project-complete claim.
- Firmware labels are present, but independent per-run firmware binary attestation is not. Actual unknown binary versions are not invented.
- All dashboard job payloads retain an offline `responder=simulated` default. The live-route adapter factory overrides this field; engine records and COM8/network-peer adapter metadata identify the hardware execution path. Dashboard configurations/statuses match all235 engine runs. This metadata naming ambiguity is disclosed rather than silently cleaned in source records.

## Comparability and causal limits

The dataset spans three recorded firmware/build phases and multiple network sessions. Protocols were collected in blocks rather than randomized together. A timing difference can therefore include firmware, radio scheduling, network load, broker/TLS, watchdog, host scheduling or application pacing effects.

Earlier diagnostics observed TCP retransmissions and ACK delays longer than a three-second watchdog, and a later quieter interval improved connectivity. This supports investigating network timing; it does not prove congestion as the sole cause. A transport TCP ACK RTT is not the application ATR RTT measured here.

MQTT timeout/late counts describe the full broker/TLS/application path. QoS1 delivery mechanisms do not automatically guarantee application deadline success. Lower RTT among only surviving successful responses does not establish better reliability. Missing/late/corrupt/duplicate categories can overlap and should not be added as exclusive failed-request counts.

The results are suitable for qualified descriptive analysis. Retain these caveats in any later protocol selection; no selection is made in this audit. No automatic reruns are proposed or performed to erase evidence gaps.
