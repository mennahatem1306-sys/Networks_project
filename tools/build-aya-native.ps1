param([string]$ArduinoJsonInclude = $env:MCT431_ARDUINOJSON_INCLUDE, [string]$CompilerPython = '')
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
if (-not $ArduinoJsonInclude) {
    $ArduinoJsonInclude = Join-Path (Get-Location) 'esp32_b_inspection/managed_components/bblanchon__arduinojson/src'
}
if (-not (Test-Path -LiteralPath (Join-Path $ArduinoJsonInclude 'ArduinoJson.h'))) {
    throw 'Pass -ArduinoJsonInclude pointing to the ArduinoJson 7.4.3 src directory installed by ESP-IDF. No ESP32 is required.'
}
if (-not $CompilerPython) {
    $existingCompiler = Join-Path (Split-Path -Parent (Get-Location)) 'firmware-host-env/Scripts/python.exe'
    $CompilerPython = if (Test-Path -LiteralPath $existingCompiler) { $existingCompiler } else { 'python' }
}
New-Item -ItemType Directory -Force -Path 'build/aya-native' | Out-Null
& $CompilerPython -m ziglang c++ -std=c++17 -Iesp32_b_inspection/tests/host -Iesp32_b_inspection/main "-I$ArduinoJsonInclude" esp32_b_inspection/tests/host/windows.cpp esp32_b_inspection/main/inspection_station.cpp esp32_b_inspection/main/benchmark.cpp esp32_b_inspection/main/benchmark_tcp.cpp esp32_b_inspection/main/benchmark_server.cpp -lws2_32 -o build/aya-native/aya_loop.exe
if ($LASTEXITCODE -ne 0) { throw 'Aya native application build failed' }
& $CompilerPython -m ziglang c++ -std=c++17 -Iesp32_b_inspection/main esp32_b_inspection/tests/benchmark_test.cpp esp32_b_inspection/tests/atr_compile_checks.cpp -o build/aya-native/unit.exe
if ($LASTEXITCODE -ne 0) { throw 'Aya unit checks build failed' }
& './build/aya-native/unit.exe'
if ($LASTEXITCODE -ne 0) { throw 'Aya unit checks failed' }
& $CompilerPython -m ziglang c++ -std=c++17 tests/benchmark/check_aya_vectors.cpp -o build/aya-native/vectors.exe
if ($LASTEXITCODE -ne 0) { throw 'Cross-team vector check build failed' }
& './build/aya-native/vectors.exe'
if ($LASTEXITCODE -ne 0) { throw 'Cross-team vectors failed' }
Write-Host 'Desktop C++ responder ready. MQTT is stubbed; no physical board was built or flashed.'
