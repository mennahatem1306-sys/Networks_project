"""Regression checks for the benchmark contract and consequential state rules."""

from binascii import crc_hqx
from contextlib import closing
import csv
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest

from gateway.benchmark.atr import create_atr, validate_atr
from gateway.benchmark.adapters import Response
from gateway.benchmark.adapters.localhost_tcp import LocalhostTCPAdapter
from gateway.benchmark.adapters.simulated import SimulatedAdapter
from gateway.benchmark.config import RunConfig, experiment_matrix
from gateway.benchmark.database import BenchmarkStore
from gateway.benchmark.export import export_run
from gateway.benchmark.fixtures import generate
from gateway.benchmark.framing import SlipDecoder, TCPDecoder, from_registers, slip_encode, tcp_encode, to_registers
from gateway.benchmark.metrics import percentile95, summarize
from gateway.benchmark.scoring import GATES, rank_candidates
from gateway.benchmark.runner import BenchmarkRunner
from gateway.benchmark.scheduler import RealClock, VirtualClock


class ContractTests(unittest.TestCase):
    def test_crc_and_all_vectors(self):
        self.assertEqual(crc_hqx(b"123456789", 0xFFFF), 0x29B1)
        with TemporaryDirectory() as directory:
            vectors = generate(directory)
        for fixture in vectors["valid"]:
            record = bytes.fromhex(fixture["record_hex"])
            self.assertEqual(record, create_atr(fixture["test_id"], fixture["seq"], fixture["payload_len"]))
            self.assertTrue(validate_atr(record, 12).valid)
            self.assertEqual(len(record), fixture["payload_len"] + 10)
        for fixture in vectors["invalid"]:
            result = validate_atr(bytes.fromhex(fixture["record_hex"]), fixture.get("expected_test_id"))
            self.assertEqual(result.error, fixture["expected_error"])
        self.assertEqual(create_atr(12, 0, 16)[:8].hex(), "000c000000000010")

    def test_ranges(self):
        for parameters in ((0, 0, 16), (65536, 0, 16), (True, 0, 16), (1, -1, 16), (1, 0, 17)):
            with self.assertRaises(ValueError):
                create_atr(*parameters)

    def test_fragmented_adjacent_framing(self):
        records = [create_atr(12, seq, length) for seq in (0, 192, 219) for length in (16, 64, 128)]
        for decoder, encoder in ((SlipDecoder(), slip_encode), (TCPDecoder(), tcp_encode)):
            output = []
            for byte in b"".join(encoder(record) for record in records):
                output.extend(decoder.feed(bytes([byte])))
            self.assertEqual(output, records)
        decoder = SlipDecoder()
        self.assertEqual(decoder.feed(b"\xc0\xdb\x11junk\xc0" + slip_encode(records[0])), [records[0]])
        with self.assertRaises(ValueError):
            TCPDecoder().feed(b"\x00\x00\xff\xff")
        for record in records:
            self.assertEqual(from_registers(to_registers(record), len(record)), record)

    def test_matrix_and_percentile(self):
        matrix = experiment_matrix()
        self.assertEqual(len(matrix), 216)
        self.assertEqual(len({config.config_hash for config in matrix}), 216)
        self.assertEqual(sum(config.request_count for config in matrix), 108000)
        self.assertEqual(percentile95(list(range(1, 21))), 19)

    def test_statistic_denominators_and_jitter_gaps(self):
        config = RunConfig(request_count=4)
        run = dict(run_id=1, test_id=1, protocol="tcp", payload_len=16, request_rate=10,
                   condition="normal", repetition=1, status="COMPLETED", evidence_kind="SIMULATED",
                   end_ns=2_000_000_000, config_json=json.dumps(config.as_dict()))
        requests = [dict(seq=seq, status="SUCCESS", rtt_ms=rtt, dispatch_time_ns=seq * 100_000_000,
                         scheduled_time_ns=seq * 100_000_000, missing=0)
                    for seq, rtt in ((0, 10), (1, 20), (3, 40))]
        requests.insert(2, dict(seq=2, status="TIMEOUT", rtt_ms=None, dispatch_time_ns=200_000_000,
                                scheduled_time_ns=200_000_000, missing=1))
        summary = summarize(run, requests, [], [])
        self.assertAlmostEqual(summary["mean_rtt_ms"], 70 / 3)
        self.assertEqual(summary["median_rtt_ms"], 20)
        self.assertEqual(summary["p95_rtt_ms"], 40)
        self.assertAlmostEqual(summary["sample_sd_rtt_ms"], 15.2752523)
        self.assertEqual(summary["jitter_ms"], 10)
        self.assertEqual(summary["jitter_pair_count"], 1)
        self.assertEqual(summary["goodput_bytes_s"], 24)
        self.assertEqual(summary["success_percent"], 75)

    def test_scoring_refuses_software_as_hardware(self):
        config = RunConfig()
        rows = [dict(protocol="tcp", payload_bytes=length, requested_rate_msg_s=rate, repetition=repeat,
                     condition=condition, status="COMPLETED", evidence_kind="SIMULATED")
                for length in (16, 64, 128) for rate in (10, 50) for repeat in (1, 2, 3)
                for condition in ("normal", "fault")]
        gates = {"tcp": dict(gates={key: True for key in GATES}, maintainability=80,
                             security=80, evidence_ref="unit-test-fixture")}
        with self.assertRaisesRegex(ValueError, "hardware evidence"):
            rank_candidates(rows, gates)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.clock = VirtualClock()
        self.runner = BenchmarkRunner(Path(self.directory.name) / "benchmark.sqlite", self.clock)
        self.addCleanup(self.runner.close)

    def run_case(self, config=None, adapter=None):
        config = config or RunConfig(request_count=12)
        run_id = self.runner.start_run(config, adapter or SimulatedAdapter(self.clock))
        snapshot = self.runner.wait(run_id)
        self.assertEqual(snapshot["status"], "COMPLETED", snapshot)
        return run_id, snapshot["statistics"]

    def test_normal_and_exports(self):
        run_id, summary = self.run_case()
        self.assertEqual(summary["valid_count"], 12)
        self.assertEqual(summary["mean_rtt_ms"], 5)
        self.assertEqual(summary["achieved_rate_msg_s"], 10)
        target = export_run(self.runner, run_id, self.directory.name)
        with (target / "raw.csv").open() as stream:
            self.assertEqual(len(list(csv.DictReader(stream))), 12)
        config = json.loads((target / "benchmark_configuration.json").read_text())
        self.assertEqual(config["run"]["evidence_kind"], "SIMULATED")

    def test_all_four_faults(self):
        run_id, summary = self.run_case(RunConfig(request_rate=50, condition="fault"))
        self.assertEqual(summary["duplicate_count"], 1)
        self.assertEqual(summary["corrupt_count"], 1)
        self.assertGreater(summary["missing_count"], 2)
        self.assertGreaterEqual(summary["recovery_seconds"], 2)
        self.assertLessEqual(summary["max_outstanding"], 8)
        self.assertEqual(summary["dispatched_count"], 500)
        requests = self.runner.store.requests(run_id)
        self.assertIsNone(requests[100]["rtt_ms"])
        self.assertIsNone(requests[200]["rtt_ms"])
        self.assertEqual(requests[150]["status"], "SUCCESS")
        faults = self.runner.store.rows("SELECT * FROM fault_events WHERE run_id=?", (run_id,))
        self.assertEqual(len(faults), 4)

    def test_late_response_and_out_of_order(self):
        adapter = SimulatedAdapter(self.clock, delays={0: 1_100_000_000, 1: 250_000_000})
        run_id, summary = self.run_case(adapter=adapter)
        requests = self.runner.store.requests(run_id)
        self.assertEqual(requests[0]["status"], "TIMEOUT")
        self.assertIsNone(requests[0]["rtt_ms"])
        self.assertTrue(requests[0]["late"])
        self.assertGreater(summary["out_of_order_count"], 0)
        self.assertEqual(summary["valid_count"], 11)

    def test_capacity_pacing(self):
        run_id, summary = self.run_case(RunConfig(request_count=30, request_rate=50),
                                      SimulatedAdapter(self.clock, latency_ns=1_500_000_000))
        self.assertEqual(summary["valid_count"], 0)
        self.assertEqual(summary["max_outstanding"], 8)
        self.assertLess(summary["achieved_rate_msg_s"], 50)
        self.assertGreater(summary["max_schedule_lag_ms"], 0)
        self.assertTrue(all(row["rtt_ms"] is None for row in self.runner.store.requests(run_id)))

    def test_stale_response_with_high_sequence(self):
        class OldReply(SimulatedAdapter):
            def prepare(inner, config, test_id):
                metadata = super().prepare(config, test_id)
                inner.enqueue(self.clock.now_ns(), create_atr(test_id + 1, 400, 16))
                return metadata
        _, summary = self.run_case(adapter=OldReply(self.clock))
        self.assertEqual(summary["stale_count"], 1)
        self.assertEqual(summary["valid_count"], 12)

    def test_cancel_drain_without_success_after_cancel(self):
        runner = self.runner
        class CancelResponder(SimulatedAdapter):
            def send_atr(inner, record, key):
                receipt = super().send_atr(record, key)
                if key[1] == 2:
                    runner.cancel_event.set()
                return receipt
        run_id = runner.start_run(RunConfig(request_count=30), CancelResponder(self.clock, latency_ns=500_000_000))
        snapshot = runner.wait(run_id)
        self.assertEqual(snapshot["status"], "CANCELLED")
        self.assertEqual(snapshot["dispatched"], 3)
        self.assertEqual(snapshot["outstanding"], 0)
        self.assertEqual(snapshot["statistics"]["valid_count"], 0)
        self.assertEqual(snapshot["statistics"]["late_count"], 3)

    def test_restart_marks_active_runs_interrupted(self):
        run_id, _ = self.runner.store.create_run(RunConfig(), "SIMULATED")
        self.runner.close()
        reopened = BenchmarkStore(self.runner.store.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.run(run_id)["status"], "INTERRUPTED")
        new_id, test_id = reopened.create_run(RunConfig(), "SIMULATED")
        self.assertEqual((new_id, test_id), (run_id + 1, 2))

    def test_production_database_rejected(self):
        path = Path(self.directory.name) / "production.sqlite"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE batches (batch_id INTEGER)")
        with self.assertRaises(ValueError):
            BenchmarkStore(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall(), [("batches",)])

    def test_adapter_failure_persisted(self):
        class Broken(SimulatedAdapter):
            def prepare(inner, config, test_id):
                raise OSError("controlled setup failure")
        run_id = self.runner.start_run(RunConfig(), Broken(self.clock))
        snapshot = self.runner.wait(run_id)
        self.assertEqual(snapshot["status"], "FAILED")
        self.assertIn("controlled setup failure", self.runner.store.run(run_id)["error"])

    def test_no_recovery_is_failed_with_blank_recovery(self):
        class Unrecoverable(SimulatedAdapter):
            def inject_fault(inner, fault):
                super().inject_fault(fault)
                if fault.fault_type == "disconnect":
                    inner.unavailable_until = 10**20
        run_id = self.runner.start_run(RunConfig(request_count=310, condition="fault"),
                                       Unrecoverable(self.clock))
        snapshot = self.runner.wait(run_id)
        self.assertEqual(snapshot["status"], "FAILED")
        self.assertIsNone(snapshot["statistics"]["recovery_seconds"])

    def test_send_error_is_preserved(self):
        class SendError(SimulatedAdapter):
            def send_atr(inner, record, key):
                raise OSError("controlled unavailable transport")
        run_id, summary = self.run_case(adapter=SendError(self.clock))
        self.assertEqual(summary["valid_count"], 0)
        self.assertEqual(summary["failed_count"], 12)
        self.assertTrue(all(row["status"] == "SEND_ERROR" and row["rtt_ms"] is None
                            for row in self.runner.store.requests(run_id)))

    def test_real_localhost_tcp(self):
        runner = BenchmarkRunner(Path(self.directory.name) / "tcp.sqlite", RealClock())
        self.addCleanup(runner.close)
        run_id = runner.start_run(RunConfig(request_count=12, request_rate=50), LocalhostTCPAdapter())
        snapshot = runner.wait(run_id, timeout=10)
        self.assertEqual(snapshot["status"], "COMPLETED", snapshot)
        self.assertEqual(snapshot["statistics"]["valid_count"], 12)
        self.assertEqual(snapshot["evidence_kind"], "LOCALHOST_TCP")

    def test_second_controller_cannot_interrupt_active_database(self):
        with self.assertRaises(RuntimeError):
            BenchmarkStore(self.runner.store.path)
        self.run_case()


if __name__ == "__main__":
    unittest.main()
