# Milestone 2 gateway

The integrated repository includes Fady’s Gateway, Menna’s runner and offline adapters, Bassem’s dashboard, Zeina’s Milestone 2 ESP32 A firmware and Aya’s Milestone 2 ESP32 B firmware. Aya’s M2 code is already included; do not replace it with the older Milestone 1 folder. The physical firmware baselines are A `ac06dc8` and B `a77d6d2`. See [the team integration record](milestone2-team-integration.md) for the checks performed on this combined version.

The live app is `gateway.main:app`. The [separate software app](milestone2-benchmark.md) remains available at `gateway.benchmark.web:app`. The live app requires board readiness and never substitutes simulated replies. See the [verification record](milestone2-gateway-verification.md) for what was exercised.

## Start on a Windows lab PC

Use a private lab network. Restrict inbound traffic to the required peers. The existing production REST and status WebSocket routes have no user authentication. HTTPS encrypts the connection, and broker accounts control only MQTT. Keep this service off public networks.

1. Install Python 3.11, uv and the [Windows Mosquitto package](https://mosquitto.org/download/) with WebSockets support. Use one broker instance. The launcher starts its own process, so its ports must be free.
2. From the repository root set the actual gateway interface IP, executable directory, USB port and flashed build identifiers. The following values are examples.

```powershell
uv venv --python 3.11 .venv
uv pip install -r gateway/requirements.txt -r tests/benchmark/requirements.txt
$python = '.\.venv\Scripts\python.exe'
$mosq = 'C:\Program Files\mosquitto'
$private = Join-Path $env:LOCALAPPDATA 'MCT431\lab-tls'
$ip = '192.168.137.1'
$env:MCT431_SERIAL_PORT = 'COM8'
$env:MCT431_FIRMWARE_BUILD = 'A-ac06dc8_B-a77d6d2'
& $python -m gateway.provision --directory $private --host $ip --passwd "$mosq\mosquitto_passwd.exe"
Get-FileHash -Algorithm SHA256 (Join-Path $private 'ca.pem')
```

3. Provision once into a new private folder **outside the checkout**. Compare the SHA-256 file hash with the gateway operator through a trusted channel before importing `ca.pem` into the lab browser's trusted authorities. Use a dedicated profile or lab machine and remove trust after the exercise. The server certificate covers the exact IPv4 address. Keep certificate validation enabled and synchronize clocks. Provision a fresh folder and redistribute trust and credentials after an address change, compromise or at the 90-day expiry.
4. Only give the browser operator the `operator.json` credentials. For B use Aya's `main/mqtt_local.example.h` as the template for the ignored `mqtt_local.h`. Set the host to the certificate IP, a reachable NTP server, the `esp32b.json` credentials, a unique client ID and the complete public CA PEM. Configure B's control connection to the same gateway IP. Follow Aya's build instructions. Keep the populated header, firmware containing credentials, server key, passwords, private JSON files and broker log out of Git and evidence ZIPs.
5. Start the gateway with the same environment and folder. Use one Uvicorn worker. Reuse this command for subsequent launches.

```powershell
& $python -m gateway.secure --directory $private --mosquitto "$mosq\mosquitto.exe"
```

Open `https://192.168.137.1:8001/` at the configured IP and enter `wss://192.168.137.1:9002/mqtt` in the MQTT panel. Wait for a live status update. Ctrl+C stops the gateway and its child broker. The launcher reads `gateway.json` into process environment variables (`M2_BROKER`, `M2_MQTT_PORT`, `M2_CA_FILE`, `M2_GATEWAY_USER`, `M2_GATEWAY_PASSWORD`, `M2_BENCHMARK_USER`, `M2_BENCHMARK_PASSWORD`, `MCT431_INSPECTION_HOST`). It does not install a service.

For the original local HTTP/WS interface without MQTT, use a fresh shell with `M2_BROKER` unset. Set `MCT431_INSPECTION_HOST` to the interface B connects to, and set `MCT431_SERIAL_PORT`. Run `python -m uvicorn gateway.main:app --host 127.0.0.1 --port 8001` from the activated environment. Use only one gateway at a time.

## Endpoint catalog

| Endpoint | Contract |
| --- | --- |
| `GET /`, `GET /operator-assets/...` | Integrated operator dashboard and local scripts |
| `GET /api/status`, `WS /ws/status` | Initial snapshot, changed snapshots and command or batch events over WS/WSS |
| `POST /api/command-ids` | Reserve a positive `cmd_id` before a REST command |
| `POST /api/commands`, `GET /api/commands/{cmd_id}` | Submit a version 1 command and retrieve its durable stage history |
| `GET /api/batches/{batch_id}` | Read production counters and results |
| `POST /api/mock/fault` | Disabled in the live app, returns 409 |
| `POST /api/benchmark/runs` | Start one configuration or the full suite, returns 202 with `run.run_id` |
| `GET /api/benchmark/runs/current?request_id=...` | Recover the latest dashboard job, optionally by request ID |
| `GET /api/benchmark/runs/{id}` | Job status, current engine run, counters, statistics and artifact paths |
| `POST /api/benchmark/runs/{id}/cancel` | Stop dispatch and drain outstanding work |
| `GET /api/benchmark/runs/{id}/artifacts/{filename}` | Use paths returned by the settled job, including child CSVs and bundled evidence when available |

REST uses `schema_version=1`, `cmd_id` and `msg_type`. Supported commands are `SELECT_MODE`, `SET_BATCH_CONFIG`, `START_BATCH`, `PAUSE_BATCH`, `RESUME_BATCH`, `STOP_BATCH` and `RESET_FAULT`. A 202 is pending. Check the terminal event before continuing. A 409 covers state conflicts including `NOT_READY`, `INVALID_STATE`, `MODE_UNAVAILABLE`, `TRANSITION_PENDING`, `BENCHMARK_BUSY` or `REQUEST_ID_CONFLICT`. Unknown resources return 404, malformed requests 422 and an unavailable control loop 503 on status and command submission.

### Example run

Wait for `IDLE` and both online flags. Reserve a REST command ID and substitute it for 42.

```json
{"schema_version":1,"msg_type":"SELECT_MODE","cmd_id":42,"operating_mode":"BENCHMARKING"}
```

After `COMPLETED` and `benchmark_ready=true`, post the following body to `/api/benchmark/runs`.

```json
{"request_id":"lab-usb-01","scope":"single","config":{"protocol":"usb","payload_len":128,"request_rate":50,"condition":"normal","repetition":1}}
```

Choose `usb`, `tcp`, `udp`, `mqtt_q0`, `mqtt_q1` or `modbus`. Use 16, 64 or 128 bytes, 10 or 50 messages/s, `normal` or `fault` and repetition 1–3. A suite uses a new `request_id` and `"scope":"suite"` without `config` for 216 configurations. Each run sends 500 distinct records, at most eight outstanding with a 1000 ms deadline and no application retry. Menna's runner owns pacing, validation, timing and exports.

A job progresses through `QUEUED`, `PREPARING`, `READY`, `RUNNING` and `DRAINING` to `COMPLETED`, `CANCELLED`, `FAILED` or `INTERRUPTED`. Read the final statistics even for completed jobs. A fault profile can complete with losses. Wait until `benchmark_active=false`, then select `PRODUCTION` with a fresh command ID. Reapply configuration if required.

## Device contract

| Peer | Data path |
| --- | --- |
| A over USB | 115200 8N1, one SLIP decoder. ATR test ID 0 carries production/control JSON. Nonzero IDs carry binary benchmark records. |
| B to gateway TCP 5001 | Existing length-prefixed JSON for control, heartbeat and provisional production inspection |
| B to gateway TCP 5003 | Separate connection, four-byte big-endian length before each binary ATR |
| Gateway to B UDP 5002 | One binary ATR per datagram |
| Gateway to B Modbus TCP 502 | Unit 1, eight 160-register slots. FC16 stage at 0, FC06 commit at 69, FC03 status at 70 and response at 80, FC06 release at 149. Wait for release before reuse. |
| Gateway and B to broker TCP 8883 | MQTT 3.1.1 with TLS and separate benchmark and board accounts |

Mode selection requires IDLE, both current sessions, no unfinished batch, configuration, transition or benchmark job. The gateway creates two child `SET_MODE` commands with separate command IDs and the current session IDs. Both devices must deliver `DELIVERY_ACK`, `ACCEPTED` and `COMPLETED` with `result=READY` before the parent commits. The first benchmark handshake uses a reserved nonzero test ID, `fault_profile=NORMAL` and `protocol=udp` on B. This probe sends no measurements and consumes no production counters.

Each run arms the measured station with a fresh `test_id` and `NORMAL` or `FAULT`. B needs `protocol` and an explicit drained return to production before changing transports. On release B receives `drained=true`. Production stays blocked by the gateway's global mode until the operator changes it. Match responses by `(test_id, seq)`. Discard inactive USB benchmark traffic, classify stale or corrupt data in the runner, and never turn benchmark records into production parts.

A control fault invalidates the sessions and stops dispatch. Wait for cleanup, reconnect both stations, investigate the cause and explicitly issue `RESET_FAULT`. Restart retires the old mode and marks unfinished work interrupted or unresolved. Do not resume an old test ID. Keep the benchmark dataset between launches. At test ID exhaustion, archive it and establish new device sessions before starting a new dataset.

## Broker and evidence

[Broker template](../config/security/mosquitto.conf.in) and [ACL](../config/security/acl) use separate passwords for four roles. Keep exactly one writer on the operator command topic. MQTT 3.1.1 does not forward a verified publisher name to the subscriber. The gateway binds that topic to the only authorized writer, `operator`, and rejects identity claims inside the payload. For multiple operators, assign separate ACL-restricted topics and implement a principal mapping first.

| Topic | Writer → reader | QoS and retention |
| --- | --- | --- |
| `mct431/operator/commands` | operator → gateway | 1, off |
| `mct431/operator/events` | gateway → operator | 1, off |
| `mct431/gateway/status` | gateway → operator | 0, retained with UTC timestamp and gateway session |
| `mct431/benchmark/esp32b/q0/request` or `q1/request` | benchmark → esp32b | 0 or 1, off |
| `mct431/benchmark/esp32b/q0/response` or `q1/response` | esp32b → benchmark | 0 or 1, off |

MQTT commands replace the REST `cmd_id` with a stable `request_id`. For example, send `{"schema_version":1,"msg_type":"START_BATCH","request_id":"operator-000123","target_parts":10}`. Reuse that ID only for the same command. SQLite records the authenticated principal, request ID, normalized body and assigned command ID. Replays return the saved history without dispatch. Broker PUBACK appears in `broker.log`. Application events report `DELIVERY_ACK`, `ACCEPTED` and then `COMPLETED`, or a rejection or failure. Never infer execution from a broker acknowledgement.

The production DB defaults to `%LOCALAPPDATA%\MCT431\team-gateway.sqlite3` (`MCT431_DATABASE`). Inspect `message_events` for `MQTT_REQUEST` and `MQTT_REJECTION`. Broker-side denials stay in the private broker log. `MCT431_BENCHMARK_DIR` defaults to `m2-hardware` next to the production DB. It holds separate job and benchmark databases, per-run CSVs, configuration and evidence bundles. During a run, `security.csv` links received application requests and denials to the production audit. Keep sanitized broker evidence separately.

Configuration references include the [Mosquitto configuration manual](https://mosquitto.org/man/mosquitto-conf-5.html) and [Paho client API](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html).
