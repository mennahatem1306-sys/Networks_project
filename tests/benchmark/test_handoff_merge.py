"""Boundaries between Fady's live Gateway and the preserved offline applications."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from fastapi import HTTPException

from gateway.benchmark.config import RunConfig
from gateway.benchmark.runner import BenchmarkRunner
from gateway.benchmark.web import DashboardBenchmarks, StartRequest


class HandoffTests(unittest.TestCase):
    def test_live_service_rejects_offline_responder_overrides(self):
        with tempfile.TemporaryDirectory() as directory:
            factory, gate = Mock(), Mock()
            service = DashboardBenchmarks(directory, adapter_factory=factory, hardware_gate=gate)
            try:
                for name in ("simulated", "aya-native"):
                    request = StartRequest(request_id=name, responder=name, config=dict(protocol="tcp",
                        payload_len=16, request_rate=50, condition="normal", repetition=1))
                    with self.assertRaises(HTTPException) as failure:
                        service.start(request)
                    self.assertEqual(failure.exception.status_code, 422)
                self.assertEqual(service.rows("SELECT * FROM jobs"), [])
                factory.assert_not_called()
                gate.assert_not_called()
            finally:
                service.close()

    def test_live_start_waits_for_readiness_without_allocating_a_job(self):
        with tempfile.TemporaryDirectory() as directory:
            gate = Mock(side_effect=HTTPException(409, detail="NOT_READY"))
            factory = Mock()
            service = DashboardBenchmarks(directory, adapter_factory=factory, hardware_gate=gate)
            try:
                request = StartRequest(request_id="not-ready", config=dict(protocol="tcp", payload_len=16,
                    request_rate=50, condition="normal", repetition=1))
                with self.assertRaises(HTTPException):
                    service.start(request)
                self.assertEqual(service.rows("SELECT * FROM jobs"), [])
                self.assertEqual(service.runner.store.rows("SELECT * FROM benchmark_runs"), [])
                factory.assert_not_called()
            finally:
                service.close()

    def test_hardware_runner_requires_an_approved_gate(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = BenchmarkRunner(Path(directory) / "engine.sqlite")
            try:
                with self.assertRaises(ValueError):
                    runner.start_run(RunConfig(), SimpleNamespace(evidence_kind="HARDWARE"))
                self.assertEqual(runner.store.rows("SELECT * FROM benchmark_runs"), [])
                probe = runner.store.reserve_probe()
                _, run_id = runner.store.create_run(RunConfig(), "SIMULATED")
                self.assertGreater(run_id, probe)
            finally:
                runner.close()


if __name__ == "__main__":
    unittest.main()
