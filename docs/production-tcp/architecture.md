# Selected production architecture

```mermaid
flowchart LR
    O["Operator laptop<br/>Browser"] <-->|"HTTP / WebSocket 8001"| API["Gateway API / Operator events"]
    OM["Optional existing Operator MQTT<br/>TLS / broker / ACLs"] <--> API
    API <--> C["Fady Gateway Core<br/>IDs / FIFO / state / retries"]
    C <--> DB[("SQLite<br/>parts / jobs / commands / batches / events")]
    C <--> UA["Zeina USB production adapter<br/>SLIP / ATR / CRC"]
    UA <-->|"USB serial 115200"| A["ESP32 A<br/>Production"]
    C <--> TB["Fady InspectionLink<br/>TCP server 5001<br/>4-byte length + JSON"]
    TB <-->|"Wi-Fi custom TCP<br/>selected production link"| B["Aya ESP32 B<br/>TCP client / job cache<br/>N-K verdict / result retries"]
    POWER["USB power / flashing / monitor"] -.-> B
```

B's USB power connection is not its production data transport. Operator networking and the selected B inspection link have separate roles. Benchmark transports and historical benchmark results remain independent; binary TCP ATR echo uses 5003, never 5001 inspection semantics.

```mermaid
sequenceDiagram
    participant A as ESP32 A
    participant G as Gateway Core + adapters
    participant D as SQLite
    participant B as ESP32 B
    G->>A: PRODUCTION_PERMIT cmd_id / part_id / batch_id
    A-->>G: DELIVERY_ACK, then ACCEPTED
    A-->>G: PART_PRODUCED (same permit and part)
    G->>D: Commit produced part and reserve queued job_id
    D-->>G: Commit successful
    G-->>A: DELIVERY_ACK for production report
    G->>B: INSPECT_PART job_id / part_id / batch / config
    B-->>G: DELIVERY_ACK
    B-->>G: ACCEPTED
    Note over B: Snapshot duration + N/K; inspect once
    B-->>G: INSPECTION_RESULT PASS or FAIL
    G->>D: Validate identity; commit result and counters once
    D-->>G: Commit successful
    G-->>B: DELIVERY_ACK for INSPECTION_RESULT
    Note over G,D: Duplicate result: acknowledge without recounting
```

Implementation ownership is preserved: Aya's station executes the inspection and caches jobs; Fady's adapters/core coordinate admission, lifecycle, recovery and durable results; Menna's new isolated regression harness verifies their connection without replacing either implementation.
