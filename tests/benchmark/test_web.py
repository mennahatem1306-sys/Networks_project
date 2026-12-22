"""Exercise the UI contract against the actual engine, without serial hardware."""

import csv
import io
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient

from gateway.benchmark.config import RunConfig, experiment_matrix
from gateway.benchmark.scheduler import VirtualClock
from gateway.benchmark.web import create_app


class SlowVirtualClock(VirtualClock):
    def wait_ns(self, duration):
        super().wait_ns(duration)
        if self.now % 100_000_000 < max(duration, 1):
            time.sleep(0.001)


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = create_app(self.temp.name, SlowVirtualClock())
        self.client = TestClient(self.app)
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def start(self, request_id="test", condition="normal", **extra):
        return self.client.post("/api/benchmark/runs", json=dict(request_id=request_id,
            scope="single", config=dict(protocol="usb", payload_len=16, request_rate=50,
                                        condition=condition, repetition=1), **extra))

    def settle(self, job_id):
        limit = time.monotonic() + 30
        while time.monotonic() < limit:
            run = self.client.get(f"/api/benchmark/runs/{job_id}").json()["run"]
            if run["status"] in ("COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"):
                return run
            time.sleep(0.01)
        self.fail("Run did not settle")

    def test_offline_status_websocket_and_assets(self):
        status = self.client.get("/api/status").json()
        self.assertTrue(status["software_only"])
        self.assertFalse(status["esp32_a_online"])
        with self.client.websocket_connect("/ws/status") as socket:
            self.assertEqual(socket.receive_json()["benchmark_api_version"], 1)
        self.assertIn("Benchmark setup", self.client.get("/").text)
        self.assertEqual(self.client.get("/operator-assets/operator-mqtt.js").status_code, 200)
        self.assertEqual(self.client.post("/api/commands", json={}).status_code, 409)

    def test_normal_run_uses_engine_and_exports_original_records(self):
        response = self.start()
        self.assertEqual(response.status_code, 202)
        run = self.settle(response.json()["run"]["run_id"])
        self.assertEqual(run["status"], "COMPLETED")
        self.assertEqual(run["statistics"]["valid_count"], 500)
        self.assertEqual(run["evidence_kind"], "SIMULATED")
        bundle = next(a for a in run["artifacts"] if a["path"].endswith("evidence.zip"))
        with zipfile.ZipFile(io.BytesIO(self.client.get(bundle["path"]).content)) as archive:
            raw = next(n for n in archive.namelist() if n.endswith("/raw.csv"))
            rows = list(csv.DictReader(io.StringIO(archive.read(raw).decode())))
            self.assertEqual(len(rows), 500)
            self.assertEqual({r["evidence_kind"] for r in rows}, {"SIMULATED"})
            events = next(n for n in archive.namelist() if n.endswith("/events.csv"))
            self.assertIn("record_hex", archive.read(events).decode())

    def test_repeated_start_reconciles_without_new_run(self):
        first = self.start().json()["run"]["run_id"]
        self.assertEqual(self.start().json()["run"]["run_id"], first)
        self.assertEqual(self.start("other").status_code, 409)
        conflict = self.start(condition="fault")
        self.assertEqual(conflict.status_code, 409)
        current = self.client.get("/api/benchmark/runs/current?request_id=test").json()["run"]
        self.assertEqual(current["run_id"], first)
        self.client.post(f"/api/benchmark/runs/{first}/cancel")
        self.settle(first)

    def test_cancel_drains_and_exports_partial_run(self):
        job = self.start().json()["run"]["run_id"]
        limit = time.monotonic() + 10
        while self.client.get(f"/api/benchmark/runs/{job}").json()["run"]["dispatched"] < 2:
            self.assertLess(time.monotonic(), limit)
            time.sleep(0.01)
        response = self.client.post(f"/api/benchmark/runs/{job}/cancel").json()["run"]
        self.assertEqual(response["status"], "DRAINING")
        final = self.settle(job)
        self.assertEqual(final["status"], "CANCELLED")
        self.assertLess(final["dispatched"], 500)
        self.assertTrue(final["artifacts"])

    def test_faults_are_measured_by_python_engine(self):
        run = self.settle(self.start(condition="fault").json()["run"]["run_id"])
        metrics = run["statistics"]
        self.assertEqual(run["status"], "COMPLETED")
        self.assertEqual(metrics["duplicate_count"], 1)
        self.assertEqual(metrics["corrupt_count"], 1)
        self.assertLess(metrics["valid_count"], 500)
        self.assertGreaterEqual(metrics["recovery_seconds"], 2)

    def test_invalid_settings_and_artifact_paths(self):
        self.assertEqual(self.start(extra="unexpected").status_code, 422)
        payload = dict(request_id="bad", scope="single", config=dict(protocol="usb", payload_len=17,
                      request_rate=50, condition="normal", repetition=1))
        self.assertEqual(self.client.post("/api/benchmark/runs", json=payload).status_code, 422)
        self.assertEqual(self.client.get("/api/benchmark/runs/999").status_code, 404)
        job = self.start().json()["run"]["run_id"]
        self.client.post(f"/api/benchmark/runs/{job}/cancel")
        self.settle(job)
        self.assertEqual(self.client.get(f"/api/benchmark/runs/{job}/artifacts/secret.txt").status_code, 404)
        self.assertEqual(self.client.get(f"/api/benchmark/runs/{job}/artifacts/run-99999/raw.csv").status_code, 404)

    def test_suite_orchestrates_multiple_runs_and_aggregates_csv(self):
        # Small requests keep this contract test quick; production UI runs always use 500.
        configs = [RunConfig(protocol=p, request_count=2, request_rate=50) for p in ("usb", "tcp")]
        with patch("gateway.benchmark.web.experiment_matrix", return_value=configs):
            response = self.client.post("/api/benchmark/runs", json=dict(request_id="suite", scope="suite"))
            run = self.settle(response.json()["run"]["run_id"])
            self.assertEqual((run["total_runs"], run["completed_runs"]), (2, 2))
            summary = next(a for a in run["artifacts"] if a["path"].endswith("/summary.csv") and "/run-" not in a["path"])
            rows = list(csv.DictReader(io.StringIO(self.client.get(summary["path"]).text)))
            self.assertEqual(len(rows), 2)
        self.assertEqual(len(experiment_matrix()), 216)
        self.assertTrue(all(c.request_count == 500 for c in experiment_matrix()))

    def test_completed_request_persists_across_server_restart(self):
        run = self.settle(self.start().json()["run"]["run_id"])
        # Requests from the first dashboard release had no responder field.
        service = self.app.state.benchmarks
        payload = json.loads(service.job(run["run_id"])["payload"])
        payload.pop("responder")
        service.execute("UPDATE jobs SET payload=? WHERE id=?", (json.dumps(payload), run["run_id"]))
        self.client.__exit__(None, None, None)
        self.client.__enter__()
        self.assertEqual(self.start().json()["run"]["run_id"], run["run_id"])
        self.assertEqual(self.client.get("/api/benchmark/runs/current").json()["run"]["status"], "COMPLETED")


if __name__ == "__main__":
    unittest.main()
