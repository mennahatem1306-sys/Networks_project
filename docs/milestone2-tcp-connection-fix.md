# ESP32 B TCP benchmark connection fix

## Problem and cause

The first physical TCP benchmark (dashboard run 40, test 43) finished its
500-request schedule with no valid responses: 494 `SEND_ERROR` records reported
`TCP benchmark peer unavailable`, and six requests timed out. This is a failed
measurement despite the scheduler's `COMPLETED` status.

A separate diagnostic capture showed ESP32 B initiating TCP connections to
Gateway port 5003 and sending FIN almost immediately after the handshake.
The production/control connection on port 5001 remained a separate channel.

`TcpConnection::available()` used `ioctl(FIONREAD)`. In the installed ESP-IDF
6.1.1 lwIP source, this operation is compiled out when both `LWIP_SO_RCVBUF`
and `LWIP_FIONREAD_LINUXMODE` are zero. The hardware SDK configuration disables
`CONFIG_LWIP_SO_RCVBUF`; the Linux-mode option defaults to zero. An unsupported
ioctl returns `ENOSYS`, which the firmware treated as a fatal socket error.

## Change

`esp32_b_inspection/main/platform.cpp` now peeks at up to 256 bytes using
nonblocking `recv(MSG_PEEK | MSG_DONTWAIT)` instead. Peeking does not consume
the bytes; the existing four-byte length-prefix reader still consumes and
validates them. No-data and interrupted-read conditions keep the connection
open, while EOF and fatal errors close it. Targeted socket-close diagnostics
were also added.

The change does not alter ATR fields, CRC, benchmark pacing, deadlines,
fault-injection schedule, production identifiers, or stored counters.
ESP32 B was rebuilt with ESP-IDF 6.1.1 and flashed on COM14; flash hashes were
verified. The Gateway was restarted with the same databases and an updated
firmware-build label containing the changed source's hash.

## Evidence handling

Hardware captures, ESP32 B logs, upload verification, and original API results
are saved outside the repository in
`outputs/MCT431-M2-TCP-Connection-Fix/` in the parent workspace.
Runs 41, 42 and 43 are cancelled diagnostic attempts, not completed repetitions.
Run 40 is retained as the unsuccessful pre-fix measurement. Existing USB runs
are preserved under their original firmware labels.

The first verification after the change received real valid TCP echoes. That
short cancelled diagnostic also contains timeout/cancellation records and is
not evidence of a complete successful benchmark. A separate full-length
validation was then performed as dashboard run 44, test ID 50, with TCP,
16-byte payloads, requested 10 msg/s, Normal, repetition 1. Its 500 unique
requests all returned `SUCCESS`, `crc_valid=1`, and `payload_valid=1`.
Missing, duplicate, late, corrupt, stale, and out-of-order counts were zero.
Actual dispatch rate was 9.5126 msg/s, mean RTT 95.5104 ms, and P95 RTT
237.3639 ms. The scheduler completed with no error. This complete run can serve
as the first post-fix TCP repetition; the pre-fix run must not be pooled with it.

`fixed-full-validation.pcapng`, `fixed-full-validation-esp32b.log`,
`fixed-full-validation-run.json`, and `fixed-full-validation-evidence.zip`
contain its original evidence. A subsequent heartbeat timeout put the Gateway
in FAULT after completion; this is recorded separately from the completed
measurement. Fault was reset and Benchmarking readiness was reapplied before
checking both devices again. The socket fix does not establish the cause of
that separate heartbeat interruption or change its timeout policy.

## Software checks

The ESP-IDF build and `git diff --check` succeeded. Of 34 existing benchmark
tests, 33 passed initially; the dashboard export test exceeded its 30-second
settlement limit under concurrent load and passed when rerun alone (25.750 s).
That rerun does not establish that the full suite is free of timing sensitivity.
