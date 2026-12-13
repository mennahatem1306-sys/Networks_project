# ESP32 B software checks ? 14 December 2026

Base revision e7f8a18, local branch feature/m2-esp32b-aya. Read M2_GUIDE.md for commands and m2_contract.json for the proposed Gateway interface.

| Check | Result | Scope |
| --- | --- | --- |
| ESP-IDF 6.1.1 classic ESP32 build | Pass | 0xcbee0 bytes with empty broker credentials |
| 13 December MQTT-enabled link with temporary dummy values and compiler cache off | Pass | 0xe78e0 bytes, 38% of app partition free. No broker connection attempted. |
| Menna's 12 reference records from 7fc0f7f | Pass | 9 in-range requests and 3 maximum uint32 sequence examples valid only at format level |
| C++ unit test | Pass | 1,500 reordered ATRs, repeated IDs, conflict, malformed prefix, faults, eight slots, busy writes and stale release |
| Windows loopback TCP, UDP, Modbus TCP | Pass | 8 echoes per case, rejection of production work during benchmarks, return to production |
| Windows loopback TCP controlled faults | Pass | Omission, duplicate echo, corruption, disconnect and valid response after reconnect |
| Production loopback | Pass | Session sync, fragmented commands, inspection rules, duplicate/conflict and config snapshot |
| Missing heartbeat and result retry exhaustion | Pass | Safe disconnect in both cases |
| Python helper suite | Pass | 7 tests |

The 14 December review compiled the current MQTT translation unit with temporary dummy settings and checked for the MQTT start symbol. The default firmware build has no broker credentials. The current mode contract uses operating_mode and fault_profile like ESP32 A, plus Menna's mqtt_q0 and mqtt_q1 labels. All four isolated profiles and duplicate-trigger suppression passed the C++ checks. The desktop smoke tests also verify rejection of an unknown profile and a premature return to production.

The Windows harness substitutes Winsock, the local clock and a fake boot counter for ESP hardware. It does not simulate an MQTT broker. The original production test attempted to create a conflicting part by adding one to UINT32_MAX. The corrected test uses the previous number at that boundary so the request reaches the duplicate check.

No physical ESP32, live MQTT TLS/ACL test, packet capture, hardware timing, maximum throughput, physical memory watermark or team benchmark results are claimed. Keep these development checks separate from submission measurements.
