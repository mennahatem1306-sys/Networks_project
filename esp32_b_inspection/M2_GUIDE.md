# Aya's ESP32 B walkthrough

This branch adds five wireless benchmark cases to the inspection station. Start with the TCP example, then follow the same record through each adapter. The older M1 guides describe production.

## 1. Follow one request through the code

1. Open main/inspection_station.cpp. The board connects to the Gateway on 5001. HELLO identifies the boot, SYNC_SESSION binds the board to a session, and READY tells the Gateway it can send commands. The heartbeat stays active during benchmarks.
2. Find selectMode(). The Gateway must first check the whole batch is idle, free of faults and drained. The board also refuses a switch during an inspection or while a result is unconfirmed. SET_MODE selects exactly one adapter. A live benchmark rejects production jobs and configuration changes. Only a drained return to PRODUCTION ends that run. Session loss closes benchmark sockets and clears fault settings.
3. Find begin() and poll() in main/benchmark.cpp. The first opens the selected transport. The second processes a bounded amount of work, then returns so the station can check its heartbeat. MQTT readiness waits for the matching subscription acknowledgement.
4. Open main/benchmark_tcp.h. Frame::push remembers how many bytes have arrived. TCP can split a single message across reads or join several messages. First collect four bytes, then exactly the declared ATR. The prefix does not include itself.
5. Follow this example from Menna's atr_16_0 through main/benchmark_atr.h.

~~~text
00 00 00 1A                   TCP length, 26 bytes
00 0C                         test_id 12
00 00 00 00                   seq 0
00 10                         payload size 16
00 01 02 03 04 05 06 07
08 09 0A 0B 0C 0D 0E 0F       payload
3C 80                         CRC of the 8-byte header and 16 payload bytes
~~~

A byte is eight bits. Big-endian means the most significant byte comes first. A 16-byte payload needs 26 bytes for the complete ATR and 30 bytes on this TCP stream. For 64 and 128 payload bytes the ATR sizes are 74 and 138. CRC-16/CCITT-FALSE starts at 0xFFFF with polynomial 0x1021. The standard check for ASCII 123456789 is 0x29B1. The board also checks every payload byte against (seq + index) modulo 256, checks the active run and requires seq 0 through 499.

6. Run::process in main/benchmark.h records the size seen for each sequence. A valid repeat is safe to echo again. Changing the size with the same ID is a conflict. Receiving 499 before 2 is legal. This never calls inspectionFails() or changes the production job cache.
7. main/benchmark_tcp.cpp writes the prefix and ATR back unchanged in normal operation. A partial frame expires after one second. Invalid framing or a short write closes the connection. The Gateway measures time until it receives a complete valid echo. The board does not calculate RTT.

## 2. Understand the five cases

| Case | Board action | Where to read |
| --- | --- | --- |
| TCP | Connect to Gateway 5003 and echo length-prefixed ATRs | benchmark_tcp.cpp |
| UDP | Listen on 5002, reply to the sending address and port, no retry | benchmark_server.cpp |
| MQTT QoS 0 | Subscribe and publish at most once, retain false | benchmark_mqtt.cpp |
| MQTT QoS 1 | Subscribe and publish at least once, tolerate duplicate IDs | benchmark_mqtt.cpp |
| Modbus TCP | Listen on 502, store each ATR in one of eight slots | benchmark_server.cpp and benchmark_modbus.h |

MQTT uses TLS on 8883. Topics are mct431/benchmark/esp32b/q0/request and q0/response under the same prefix, or q1 for QoS 1. A broker PUBACK alone cannot prove the board checked the data. The MQTT event callback places whole messages in an eight-item queue. The main loop validates and publishes them.

For Modbus, slot 2 starts at 320 because each slot occupies 160 registers. Write 13 registers for a 26-byte ATR using FC16 at 320, commit a fresh token with FC06 at 389, poll status at 390 with FC03, check the completed ID and register count, then read 13 registers at 400. Release the same token at 469 with FC06. An occupied slot rejects different data. A stale token cannot release a newer record. The board implements these three functions directly over lwIP so writes can be checked before they touch the registers. It does not use ESP-Modbus. Confirm this choice and the proposed values in m2_contract.json with Fady.

## 3. Gateway integration proposal

The following fields extend the existing M1 length-prefixed JSON envelope on 5001. Keep schema_version 1, device_id 0, current session_id and an increasing seq. Use a new increasing cmd_id for every change and a new nonzero 16-bit test_id per run. Do not reuse IDs across cancellations.

~~~json
{"schema_version":1,"device_id":0,"session_id":42,"seq":5,"msg_type":"SET_MODE","cmd_id":101,"operating_mode":"BENCHMARKING","protocol":"tcp","test_id":12,"fault_profile":"NORMAL"}
~~~

Start the 5003 listener before requesting TCP. Wait for DELIVERY_ACK, ACCEPTED and COMPLETED with result READY. Treat REJECTED or session loss as a failed transition. Continue sending heartbeats every second. Once all requests are settled or expired, send the following with updated IDs.

~~~json
{"schema_version":1,"device_id":0,"session_id":42,"seq":6,"msg_type":"SET_MODE","cmd_id":102,"operating_mode":"PRODUCTION","drained":true}
~~~

The Gateway owns the global idle, cancellation, draining and permission checks. The board trusts its declaration of drained work. The 5001 connection is the existing unencrypted M1 control channel. Run on an isolated lab network. Only the configured Gateway IPv4 is accepted for UDP and Modbus. Confirm status names, session lifecycle, tokens, poll timing, topics and fault representation before team integration.

## 4. Build and try it on a board

Use ESP-IDF 6.1.1, ArduinoJson 7.4.3 and ESP-MQTT 1.1.0. The checked target is a classic ESP32 with 4 MB flash. Confirm the actual chip and flash capacity before flashing. Use a fresh build directory for M2. The larger single-app partition differs from the old M1 layout.

1. From an ESP-IDF terminal open esp32_b_inspection. Run idf.py menuconfig. Under Inspection Station enter the Wi-Fi network and Gateway PC LAN IPv4. Keep port 5001. Keep sdkconfig private. Check the large single-app partition and certificate date validation if carrying over an old configuration.
2. For MQTT, copy main/mqtt_local.example.h to main/mqtt_local.h. Use the broker hostname matching the certificate, trusted CA PEM, unique board account and client ID. Use a reachable NTP server. Empty settings deliberately disable MQTT. Never share the populated header, sdkconfig or compiled firmware with credentials. Fady must allow only the board's request subscriptions and response publications.
3. After adding or removing the private header use a fresh build directory and disable the compiler cache in that PowerShell session with `$env:CCACHE_DISABLE="1"`. Run `idf.py -B build build` and `idf.py -B build -p COM5 flash monitor`, replacing COM5 with the real board port. If build already exists, choose a fresh directory outside this repository instead. No board was flashed during software testing.
4. On the Gateway PC stop competing test listeners. In a second terminal run one command at a time, replacing the example IPv4 with the configured Gateway address. The board reconnects after each script exits.

~~~powershell
python tools/m2_smoke.py 192.168.137.1 tcp
python tools/m2_smoke.py 192.168.137.1 tcp --faults
python tools/m2_smoke.py 192.168.137.1 udp
python tools/m2_smoke.py 192.168.137.1 modbus
python tools/m2_smoke.py 192.168.137.1 mqtt_q0
python tools/m2_smoke.py 192.168.137.1 mqtt_q1
python tools/test_gateway.py --host 192.168.137.1 --scenario normal
~~~

MQTT tests require Python paho-mqtt 2.x plus Gateway environment variables M2_BROKER, M2_CA_FILE, M2_GATEWAY_USER and M2_GATEWAY_PASSWORD. Use the Gateway account, separate from the device account. Check broker logs for failed subscriptions and verify the clock if TLS fails. Never turn off certificate verification. The smoke tests assume Python assertions are enabled. They send eight mixed-size records to exercise the code. Formal runs use one size and a unique test ID.

## 5. Demonstrate faults and collect evidence

The fault_profile field defaults to NORMAL. Select FAULT for all four triggers, or OMIT, DUPLICATE, CORRUPT or DISCONNECT for an isolated test. Only the first valid arrival at each trigger injects the fault. A repeat returns the valid ATR. In a designated fault run, seq 100 suppresses the response, 150 sends two, 200 flips the first payload bit without updating CRC and 300 takes the transport offline for about two seconds before reopening. Keep the 5001 heartbeat alive. Reconnection may add delay. For Modbus, omission leaves an accepted slot for the owner to release after timeout. Duplication repeats the full response-read ADU with its original transaction ID. Capture at the socket because a client library may discard the repeat. The planned link interruption resets the slot bank. The Gateway must retire outstanding records and start fresh transactions on reconnect.

For each case capture UART output, the Gateway command trace and annotated Wireshark traffic. Use tcp.port == 5003, udp.port == 5002, tcp.port == 502 or tcp.port == 8883. TLS captures need corresponding application and broker logs. Record denied credentials and topic permissions with Fady in the lab. Show the Modbus register states, duplicate commit and rejected busy write. Record the end-of-run minimum free heap and main-task stack watermark on the real board. The heap minimum is since boot. Repeat in production with changed N/K and a duplicate job. For example N=3 and K=1 makes part 2 fail because (2+1) modulo 3 is zero.

Menna runs the full matrix. Each condition sends 500 requests, at most eight outstanding, each with a 1000 ms deadline. Compare 10 and 50 requests/s, three sizes, three repeats, normal and fault. The five wireless cases account for 180 runs. USB adds 36. Save achieved rates, raw CSV and database rows. Do not treat a smoke test as benchmark evidence or choose the production protocol before real measurements.

## 6. Reproduce desktop checks

From esp32_b_inspection after ESP-IDF has downloaded ArduinoJson, use Zig 0.13.0 on Windows or an equivalent C++17 compiler. The native harness links the actual inspection loop, TCP framing, UDP and Modbus code to Windows socket and clock substitutes. MQTT and device memory measurements are stubbed in this harness.

~~~powershell
zig c++ -std=c++17 -Imain tests/benchmark_test.cpp -o "$env:TEMP/aya_m2_test.exe"
& "$env:TEMP/aya_m2_test.exe"
zig c++ -std=c++17 -Itests/host -Imain -Imanaged_components/bblanchon__arduinojson/src tests/host/windows.cpp main/inspection_station.cpp main/benchmark.cpp main/benchmark_tcp.cpp main/benchmark_server.cpp -lws2_32 -o "$env:TEMP/aya_loop.exe"
python tests/run_loopback.py "$env:TEMP/aya_loop.exe"
python -m unittest discover -s tools -p test_tools.py
~~~

The desktop checks cover 1,500 reordered frames and repeats, malformed records, fault decisions, eight concurrent slots, stale releases, TCP faults and reconnection, UDP and Modbus echoes, mode isolation, production rules, heartbeat loss and result retry exhaustion. Hardware, Wi-Fi, secure MQTT and the full team suite remain separate acceptance steps.
