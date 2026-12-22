# Completeness and unresolved evidence

Packaging preserves the evidence that exists. It cannot retroactively supply absent wire logs, captures or firmware attestations.

| Check | Assessment | Evidence / limitation |
|---|---|---|
| Current final source and configuration templates | PASS | Existing executable layout retained; local secrets excluded |
| Six-protocol hardware matrix | PASS | 216 unique configurations; 108,000 request records; separate additional attempts |
| Original benchmark ZIPs | PASS for all 216 primary runs | 229 across 235 attempts; six additional/failed/interrupted attempts lack original ZIP |
| Raw CSV integrity and identifiers | PASS | 500 unique sequences per official run; original CRC/payload fields retained |
| All benchmark packet captures | MISSING | Step1 inventory reports 19 attempt-associated PCAP gaps, including 17 primary TCP configurations |
| Continuous inbound USB wire logs | MISSING | 36 primary USB runs lack continuous original inbound SLIP logs; outbound records and measured data remain |
| Fault hook observation | MISSING / qualified | Two MQTT QoS0 primary runs lack observation of their duplicate hook; results retained |
| Exact running firmware binary attestation | MISSING | Recorded build labels/source hashes are available; no independent per-run binary hash claim |
| Prompt4 Operator MQTT security | PASS with documented scope | Actual TLS/WSS, broker ACL/authentication and validation evidence; connectivity case retains scope qualification |
| Prompt5 production tests | PASS with qualifications | All ten cases documented; Tests03,07,08 retain original qualified conclusions |
| Physical duplicate-execution instrumentation | MISSING | Test08 has repeated requests/cache timing/one committed result, but no independent B execution-start/count UART trace |
| Recovery stability | Unresolved | USB driver/write errors and heartbeat timeouts preserved; no unqualified unattended-production claim |
| Stale-result test scope | Qualified | Exact original bytes replayed through a labelled synthetic local TCP peer; not a new physical stale B transmission |
| Original captures and SQLite provenance | PASS for available files | SHA256, location map and per-test annotations; Test10 reuses the Test08 capture and is not a new experiment |
| Historical capture readability | FAIL / partial file preserved | M1 `R05-Validation/R05-6-Live.pcapng` ends mid-packet; tshark reads 25,773 preceding packets, then returns exit 14. Its bytes are retained unchanged and it is not described as a complete capture. The other 319 distinct captures read successfully. |
| Publication | PENDING APPROVAL | No commit, push, Release upload, PR or merge during preparation |

Originals are never edited to remove an unfavorable result. Sanitized publication copies, excluded private/cache files and any unreadable/missing originals are separately indexed. Public CA certificates may be included, never private keys or live credentials. Benchmark performance, technical capability and demonstrated production functionality remain separate claims. Custom TCP was explicitly approved by the team after the revised protocol comparison.
