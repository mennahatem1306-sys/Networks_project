"""Actual C++ responder integration. Build it first; no physical board is used."""

import io
import json
from pathlib import Path
import tempfile
import time
import unittest
import zipfile

from fastapi.testclient import TestClient

from gateway.benchmark.adapters.aya_native import AyaNativeAdapter, native_executable
from gateway.benchmark.atr import create_atr, validate_atr
from gateway.benchmark.config import RunConfig
from gateway.benchmark.framing import tcp_encode
from gateway.benchmark.runner import BenchmarkRunner
from gateway.benchmark.web import create_app


@unittest.skipUnless(native_executable().is_file(), "Build Aya's native executable first")
class AyaNativeTests(unittest.TestCase):
    def test_runner_all_three_protocols_and_payload_sizes(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = BenchmarkRunner(Path(directory) / "engine.sqlite")
            try:
                for protocol in ("tcp", "udp", "modbus"):
                    for size in (16, 64, 128):
                        with self.subTest(protocol=protocol, payload_len=size):
                            adapter = AyaNativeAdapter(directory=directory)
                            config = RunConfig(protocol=protocol, payload_len=size, request_rate=50, request_count=8)
                            result = runner.wait(runner.start_run(config, adapter))
                            self.assertEqual(result["status"], "COMPLETED")
                            self.assertEqual(result["statistics"]["valid_count"], 8)
                            self.assertEqual(result["evidence_kind"], "NATIVE_ESP32B")
                            trace = (adapter.log_directory / "native-control.jsonl").read_text()
                            self.assertIn('"operating_mode": "PRODUCTION"', trace)
            finally:
                runner.close()

    def test_modes_crc_rejection_and_canonical_echoes(self):
        with tempfile.TemporaryDirectory() as directory:
            for size in (16, 64, 128):
                adapter = AyaNativeAdapter(directory=directory)
                try:
                    adapter.prepare(RunConfig(protocol="tcp", payload_len=size), 12)
                    adapter.peer.send("INSPECT_PART", job_id=55, part_id=55, batch_id=1, config_version=1)
                    adapter.peer.wait("REJECTED", job_id=55, error_code="BENCHMARK_ACTIVE")
                    for seq in (0, 219, 499):
                        record = create_atr(12, seq, size)
                        adapter.send_atr(record, (12, seq))
                        limit = time.monotonic() + 2
                        responses = []
                        while not responses and time.monotonic() < limit:
                            responses = adapter.poll(time.perf_counter_ns())
                            time.sleep(0.001)
                        self.assertEqual([r.record for r in responses], [record])
                    damaged = bytearray(create_atr(12, 3, size))
                    damaged[8] ^= 1
                    adapter.connection.sendall(tcp_encode(bytes(damaged)))
                    adapter.connection.sendall(tcp_encode(create_atr(11, 4, size)))
                    adapter.send_atr(create_atr(12, 5, size), (12, 5))
                    end = time.monotonic() + 0.15
                    replies = []
                    while time.monotonic() < end:
                        replies.extend(adapter.poll(time.perf_counter_ns()))
                        time.sleep(0.001)
                    self.assertEqual([validate_atr(r.record).seq for r in replies], [5])
                finally:
                    adapter.close()

    def test_native_dashboard_cancel_preserves_cpp_logs(self):
        with tempfile.TemporaryDirectory() as directory, TestClient(create_app(directory)) as client:
            response = client.post("/api/benchmark/runs", json=dict(request_id="native-cancel",
                responder="aya-native", scope="single", config=dict(protocol="udp", payload_len=64,
                request_rate=50, condition="normal", repetition=1)))
            self.assertEqual(response.status_code, 202)
            job = response.json()["run"]["run_id"]
            limit = time.monotonic() + 10
            while client.get(f"/api/benchmark/runs/{job}").json()["run"]["dispatched"] < 3:
                self.assertLess(time.monotonic(), limit)
                time.sleep(0.01)
            client.post(f"/api/benchmark/runs/{job}/cancel")
            limit = time.monotonic() + 10
            while True:
                run = client.get(f"/api/benchmark/runs/{job}").json()["run"]
                if run["status"] in ("CANCELLED", "FAILED"):
                    break
                self.assertLess(time.monotonic(), limit)
                time.sleep(0.01)
            self.assertEqual(run["status"], "CANCELLED")
            self.assertEqual(run["evidence_kind"], "NATIVE_ESP32B")
            link = next(a["path"] for a in run["artifacts"] if a["path"].endswith("evidence.zip"))
            with zipfile.ZipFile(io.BytesIO(client.get(link).content)) as archive:
                names = archive.namelist()
                self.assertTrue(any(n.endswith("native-wire.jsonl") for n in names))
                self.assertTrue(any(n.endswith("native-control.jsonl") for n in names))
                control = next(n for n in names if n.endswith("native-control.jsonl"))
                self.assertIn('"drained": true', archive.read(control).decode())

    def test_native_api_refuses_stubbed_mqtt_and_suites(self):
        with tempfile.TemporaryDirectory() as directory, TestClient(create_app(directory)) as client:
            for protocol in ("usb", "mqtt_q0", "mqtt_q1"):
                response = client.post("/api/benchmark/runs", json=dict(request_id=protocol,
                    responder="aya-native", config=dict(protocol=protocol, payload_len=16,
                    request_rate=50, condition="normal", repetition=1)))
                self.assertEqual(response.status_code, 422)
            self.assertEqual(client.post("/api/benchmark/runs", json=dict(request_id="suite",
                responder="aya-native", scope="suite")).status_code, 422)


if __name__ == "__main__":
    unittest.main()
