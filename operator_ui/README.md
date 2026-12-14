# Operator dashboard benchmark preview

Open `operator_ui/index.html` in a browser or use the normal Gateway startup described in the root README. Choose **Benchmark setup** on the dashboard. The preview works offline and sends no benchmark or production requests.

- **Single run** shows the six protocol choices, payload size, requested rate, condition, and repetition. A fixture marks all result rows `SIMULATED`. The timing shown by the fixture is illustrative.
- **Full suite** exercises all 216 configurations in accelerated browser time. Each run displays up to 500 requests.
- **Cancel simulation** stops the preview from dispatching further requests, displays `DRAINING`, and then settles as `CANCELLED`. Select **Download summary CSV** after completion or cancellation. For a cancelled suite the CSV includes prior completed runs and the final partial run.
- Production still uses the existing HTTP and WebSocket endpoints with the normal Gateway.

## Gateway integration

Use the runner snapshot and summary schema when the Gateway can serve benchmark data. The UI needs the current run and suite IDs, run lifecycle, total and dispatched request counts, readiness, and a reference to each available export. A cancellation acknowledgement should keep the run in progress until the server reports a terminal state. Keep `SIMULATED` evidence separate from hardware results.

For MQTT, the Gateway contract needs the WSS endpoint and trust setup, operator authentication and event correlation, and a session plus freshness timestamp on retained status. Display delivery, application acceptance, and final completion independently. Keep the production HTTP and WebSocket paths available during migration. Physical runs, trusted WSS connections and broker authorization still need end-to-end verification with the team's Gateway and broker.

## Proposed HTTP contract v1

Advertise `benchmark_api_version: 1` on the existing status snapshot to enable the Gateway source selector. A start requires a fresh connection with `state: IDLE`, `operating_mode: BENCHMARKING`, and `benchmark_ready: true`. The Gateway should enforce the same constraints.

| Request | Response |
| --- | --- |
| GET /api/benchmark/runs/current | `{ "run": null }` or the active run. |
| GET /api/benchmark/runs/current?request_id=â€¦ | Resolve an uncertain start to its original run. |
| POST /api/benchmark/runs | Accept `request_id` and `scope` (single or suite), with `config` for single runs. Return `{ "run": â€¦ }`. Persist request IDs so retries cannot start a second run. |
| GET /api/benchmark/runs/{id} | Return `{ "run": â€¦ }` with current progress. |
| POST /api/benchmark/runs/{id}/cancel | Return current state. Report CANCELLED only after settling the run. |

Single-run config uses `protocol`, `payload_len`, `request_rate`, `condition`, and `repetition`, matching the benchmark engine. A run includes `run_id`, `run_number`, `total_runs`, `protocol`, `status`, `expected_count`, `dispatched`, `evidence_kind`, and optional `statistics` and `error`. Statistics use the runner's count and timing fields. A terminal run may include `artifacts` entries with a `label` and same-origin path under `/api/benchmark/runs/{id}/artifacts/`. Use that collection for available result CSV, plots, captures, and logs.

Connection losses keep the last run visible with a stale marker. A timed-out start is reconciled by request ID rather than automatically submitted again. The frontend contract was exercised with a local HTTP/WebSocket fixture. The production Gateway must implement it before enabling the capability flag.

## MQTT over WSS

Serve the dashboard through FastAPI so it can load the pinned MQTT.js and operator client assets. The open-file preview supports the local benchmark simulation. Use the broker hostname and WebSocket path supplied by the Gateway team, a browser-trusted WSS certificate, and the assigned operator account. Under **MQTT operator connection**, connect, wait for live status, then select **MQTT over WSS** as the command transport. HTTP remains the default.

The MQTT 3.1.1 client authenticates using the entered operator username and password and publishes to `mct431/operator/commands` with QoS 1 and retain disabled. Commands use the same command names and fields as HTTP plus `schema_version: 1` and a stable `request_id`. The password field is cleared after each connection attempt. Credentials stay in client memory for that connection.

The Gateway publishes command events to `mct431/operator/events` with `schema_version`, `request_id`, numeric `cmd_id`, and an `event` or `msg_type` such as DELIVERY_ACK, ACCEPTED, or COMPLETED. Results and reasons are optional. Deduplicate at the Gateway by authenticated operator and request ID, and return saved stages when the same request arrives again. A transport PUBACK is displayed separately from Gateway stages.

The Gateway publishes live snapshots to `mct431/gateway/status` with `schema_version: 1`, `session_id`, UTC ISO-8601 `timestamp`, `state`, and `operating_mode`. Refresh live status more often than the browser's 15-second freshness limit. A retained snapshot can update a known live session, and the first status on a connection must be live. The MQTT panel marks a lost or expired connection stale. An uncertain command can be retried explicitly with the original request ID and operator account.

## Verification

Run `node --test operator_ui/tests/operator-mqtt.test.mjs` for the MQTT client checks and `python -m unittest discover -s tests/gateway` for production Gateway regressions. The browser was also checked with a local HTTP/WebSocket Gateway fixture and a separate TLS MQTT 3.1.1 fixture. The TLS fixture used a test-only certificate in an isolated Edge process. It verified refusal of incorrect credentials, successful WSS login, one correlated command, distinct application stages, and stale status after disconnection. Hardware results and team-broker ACL evidence are pending.

## Connected offline Python engine

Use `gateway.benchmark.web:app` on port 8002 to run the actual Python benchmark engine with simulated responders. It implements the proposed run endpoints, persistent request IDs, suite/cancel handling and export downloads. See [the offline integration guide](../docs/milestone2-offline-dashboard.md). Hardware and team-broker integration remain pending.

Choose **Aya C++ station on this laptop** on the offline server to exercise the actual native C++ TCP/UDP/Modbus responders. These runs are labelled NATIVE_ESP32B and include control and wire logs. See [the integration guide](../docs/milestone2-aya-integration.md).
