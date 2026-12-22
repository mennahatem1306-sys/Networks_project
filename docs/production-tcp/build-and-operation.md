# Build, software verification and manual hardware follow-up

## Firmware and Gateway delivery

No owner runtime source changed: the selected delivery is the existing ESP32 B firmware and Gateway TCP adapter at the reviewed base, with additional specifications and regression tools. No new ESP32 image was flashed or hardware service restarted. Existing working boards do not need a flash solely to select the already implemented TCP path.

The clean worktree preserves the original benchmark worktree and its unrelated uncommitted `gateway/provision.py` certificate change. That change is not overwritten or silently included. If the Operator MQTT path depends on that local change, review it separately with its owner before moving deployments.

## Reproduce software checks

Use an existing Python environment with `gateway/requirements.txt` and the test dependencies installed. No dependency upgrade is required by this finalization. Native tests need an existing Zig C++ toolchain and ArduinoJson 7.4.3 include directory. Run from the repository root; choose a new output folder for every attempt.

```powershell
New-Item -ItemType Directory -Force build/zeina | Out-Null
& $compilerPython -m ziglang c++ -std=c++17 -Wall -Wextra -Werror -Iesp32_a_production tests/esp32_a/host_driver.cpp esp32_a_production/SerialProtocol.cpp esp32_a_production/ProductionStation.cpp -o build/zeina/station.exe
./tools/build-aya-native.ps1 -ArduinoJsonInclude $arduinoJsonSrc -CompilerPython $compilerPython
python tools/verify-production-tcp-software.py --compiler-python $compilerPython --output <new-unit-evidence-folder>
python tests/integration/production_tcp_regression.py --board-a build/zeina/station.exe --board-b build/aya-native/aya_loop.exe --output <new-integration-evidence-folder>
```

Set `$compilerPython` to the installed Python containing `ziglang` and `$arduinoJsonSrc` to ArduinoJson's `src` directory. The `<...>` tokens are placeholders to replace. The native C++ B executable uses Windows substitutes and stubs MQTT; it is not an ESP32 image or Wi-Fi timing measurement.

Optional original **localhost-only** packet capture:

```powershell
python tests/integration/production_tcp_regression.py --board-a build/zeina/station.exe --board-b build/aya-native/aya_loop.exe --output <new-captured-software-evidence-folder> --capture-interface '\Device\NPF_Loopback'
```

The harness allocates private 127.0.0.1 ports, captures only each case's two ports, and stops its own capture by duration. It never attaches to COM8, the deployed 5001 listener, a real ESP or the historical benchmark databases. Its fault suppression/replay exists only in the test proxy and ends with that process. Do not present localhost PCAPs as physical ESP/Wi-Fi evidence.

## ESP32 B device build, only if needed later

Aya's existing ESP-IDF 6.1.1 project targets classic ESP32; verify the real board/flash layout. Use the team's normal ESP-IDF terminal and a fresh build directory. Review `esp32_b_inspection/M2_GUIDE.md`, the existing large single-app partition and managed dependencies. Configure the actual 2.4 GHz Wi-Fi and Gateway LAN IPv4 under Inspection Station; keep the production port 5001. Never use0.0.0.0 as B's destination address.

```powershell
Set-Location esp32_b_inspection
$env:CCACHE_DISABLE = '1'
idf.py -B build-tcp-final menuconfig
idf.py -B build-tcp-final build
```

Only after a deliberate later flash decision, identify B's current USB port and use `idf.py -B build-tcp-final -p <B_COM_PORT> flash monitor`. No flashing occurs in the software verification tools. Preserve the team's optional private MQTT configuration/CA if benchmark or Operator workflows need it; do not publish populated `mqtt_local.h`, sdkconfig passwords or credential-bearing firmware binaries.

## Gateway operation, not automatically executed

Keep the known working Python environment and operator/network configuration. Use exactly one Gateway listener. Preserve the existing production database, using a consistent SQLite backup if moving it; never point software regressions at the live database.

For the selected production route, `MCT431_INSPECTION_PORT=5001`; the Gateway's inspection bind host must be reachable by B. `0.0.0.0` is a possible bind address, while B uses the actual Gateway LAN IPv4. USB A continues to use its verified COM port. The existing entry point is `python -m uvicorn gateway.main:app --host <gateway-bind-address> --port 8001`.

Do not launch a second Gateway to follow this document while the existing one owns the serial port/5001. This finalization has not restarted, migrated or deployed the live system.

## Exact proposed first physical check — human starts it

| Setting | Value |
|---|---|
| Mode | PRODUCTION |
| Target parts |10 |
| Production time |1000ms |
| Inspection time |2000ms |
| N / K |3 /0 |
| B production transport |Custom TCP 5001 |

Before the operator presses Start, confirm both real boards READY, Gateway IDLE, settings APPLIED, no test hooks, raw/decoded A logging, Gateway/SQLite events and a Wi-Fi capture with capture filter `tcp port 5001` or display filter `tcp.port == 5001`. Record exact firmware/build identity, IPs, sessions and original filenames.

**No hardware batch has been started or declared READY here.** The operator initiates it during Prompt 5. Determine expected PASS/FAIL from the actual part IDs and N/K; do not assume IDs restart at 1 or that every ten-part run has exactly the same verdict split. After that baseline, verify runtime settings and the remaining selected-build control/reliability cases with original evidence.
