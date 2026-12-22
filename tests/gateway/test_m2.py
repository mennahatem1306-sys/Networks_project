"""Hardware-free integration guards. No physical measurements or credentials."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from fastapi import HTTPException
from pydantic import TypeAdapter

from gateway.benchmark.database import BenchmarkStore
from gateway.benchmark.config import RunConfig
from gateway.bridge import TeamGateway
from gateway.main import CommandRequest
from gateway.transports.mqtt_link import OperatorCommands, COMMANDS


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "production.db"
        self.store = BenchmarkStore(Path(temp.name) / "benchmark.sqlite")
        self.addCleanup(self.store.close)
        self.open()

    def open(self):
        self.g = TeamGateway("unused", ("127.0.0.1", 0), self.path)
        self.addCleanup(self.g.close)
        self.g.benchmarks = SimpleNamespace(active=None, runner=SimpleNamespace(store=self.store))
        self.g._dispatch = Mock()
        self.processor = OperatorCommands(self.g, TypeAdapter(CommandRequest))
        for device, link in self.g.links.items():
            link.session = self.g.open_session(device)[0]
            self.g.online(device, link.session)

    def mode(self, target="BENCHMARKING"):
        return self.g.submit(dict(schema_version=1, cmd_id=self.g.reserve_id(),
                                  msg_type="SELECT_MODE", operating_mode=target))

    def request(self, device):
        return self.g._dispatch.call_args_list[device-1].args[0]

    def event(self, device, event, **extra):
        request = self.request(device)
        return self.g.receive(dict(device_id=device, session_id=request["session_id"],
                                   cmd_id=request["cmd_id"], schema_version=1, msg_type=event,
                                   ref_msg_type="SET_MODE", **extra), 1)

    def ready(self, device):
        for stage in ("DELIVERY_ACK", "ACCEPTED", "COMPLETED"):
            fields = {"result": "READY"} if stage == "COMPLETED" else {}
            self.assertTrue(self.event(device, stage, **fields).success)

    def test_mode_commits_after_both_ready_and_never_during_draining(self):
        parent = self.mode()
        self.assertEqual(self.request(1)["test_id"], self.request(2)["test_id"])
        self.assertNotIn("protocol", self.request(1))
        self.assertEqual(self.request(2)["protocol"], "udp")
        self.assertFalse(self.event(1, "COMPLETED", result="READY").success)
        self.assertEqual(self.mode()["error"]["error_code"], "TRANSITION_PENDING")
        self.ready(2)
        self.assertEqual(self.g.snapshot()["operating_mode"], "PRODUCTION")
        with self.assertRaises(HTTPException):
            self.g.require_ready()
        self.ready(1)
        self.g.require_ready()
        self.assertEqual([e["event"] for e in self.g.command_status(parent["cmd_id"])["events"]],
                         ["DELIVERED", "ACCEPTED", "COMPLETED"])
        self.g.benchmarks.active = 3
        self.assertEqual(self.mode("PRODUCTION")["error"]["error_code"], "BENCHMARK_BUSY")
        self.assertEqual(self.store.rows("SELECT * FROM benchmark_runs"), [])
        self.assertEqual(self.g.snapshot()["produced_total"], 0)

    def test_rejection_faults_both_links(self):
        self.mode()
        self.ready(1)
        self.event(2, "REJECTED", error_code="BUSY")
        s = self.g.snapshot()
        self.assertEqual(s["state"], "FAULT")
        self.assertFalse(s["benchmark_ready"] or s["esp32_b_online"] or s["esp32_a_online"])
        self.assertEqual(self.mode()["error"]["error_code"], "INVALID_STATE")

    def test_heartbeat_fault_blocks_reset_until_worker_exits(self):
        self.mode()
        self.ready(1)
        self.ready(2)
        self.g.benchmarks.active = 1
        self.g.adapter = SimpleNamespace(failure=None)
        self.assertFalse(self.g.snapshot()["benchmark_ready"])
        self.g.fault(1, "HEARTBEAT_TIMEOUT")
        self.assertEqual(self.g.adapter.failure, "HEARTBEAT_TIMEOUT")
        for device, link in self.g.links.items():
            link.session = self.g.open_session(device)[0]
            self.g.online(device, link.session)
        self.assertFalse(self.g.snapshot()["can_reset_fault"])
        reset = dict(schema_version=1, msg_type="RESET_FAULT")
        blocked = self.g.submit(dict(reset, cmd_id=self.g.reserve_id()))
        self.assertEqual(blocked["error"]["error_code"], "BENCHMARK_BUSY")
        self.g.benchmarks.active = self.g.adapter = None
        self.assertEqual(self.g.snapshot()["state"], "FAULT")
        self.assertTrue(self.g.snapshot()["can_reset_fault"])
        self.g.submit(dict(reset, cmd_id=self.g.reserve_id()))
        self.assertEqual(self.g.snapshot()["state"], "IDLE")
        self.assertEqual(self.g.snapshot()["operating_mode"], "PRODUCTION")

    def test_restart_during_transition(self):
        cmd = self.mode()["cmd_id"]
        self.ready(1)
        self.g.close()
        self.open()
        self.assertEqual(self.g.snapshot()["state"], "FAULT")
        self.assertEqual(self.g.command_status(cmd)["events"][-1]["event"], "FAILED")

    def test_rekey_after_restart_cannot_resume_benchmark(self):
        self.mode()
        self.ready(1)
        self.ready(2)
        old = self.request(1)["test_id"]
        self.g.close()
        self.open()
        self.assertFalse(self.g.snapshot()["benchmark_ready"])
        self.mode()
        self.assertGreater(self.request(1)["test_id"], old)

    def mqtt(self, **fields):
        data = dict(schema_version=1, request_id="operator-1", msg_type="SELECT_MODE",
                    operating_mode="BENCHMARKING")
        return self.processor.process(SimpleNamespace(topic=COMMANDS, qos=1, retain=False,
                                      payload=json.dumps(data | fields).encode()))

    def test_mqtt_three_stages_and_durable_replay(self):
        self.assertEqual(self.mqtt(), [])
        self.ready(1)
        self.ready(2)
        self.g._collect_events()
        stages = [self.processor.correlate(e) for e in self.g.events]
        self.assertEqual([e["event"] for e in stages], ["DELIVERY_ACK", "ACCEPTED", "COMPLETED"])
        self.assertEqual(self.mqtt(operating_mode="PRODUCTION")[0]["error_code"], "REQUEST_ID_CONFLICT")
        self.g.close()
        self.open()
        self.assertEqual(self.mqtt(), stages)
        self.g._dispatch.assert_not_called()

    def test_mqtt_invalid_and_unauthorized_logged(self):
        run, _ = self.store.create_run(RunConfig(), "SIMULATED")
        self.g.benchmarks.runner.active_run = run
        self.assertEqual(self.mqtt(principal="operator")[0]["event"], "REJECTED")
        self.assertEqual(self.mqtt(cmd_id=33)[0]["event"], "REJECTED")
        for topic, qos, retained in ((COMMANDS, 0, False), ("other", 1, False), (COMMANDS, 1, True)):
            packet = SimpleNamespace(topic=topic, qos=qos, retain=retained, payload=b"{}")
            self.assertEqual(self.processor.process(packet)[0]["error_code"], "UNAUTHORIZED_ENVELOPE")
        self.g._dispatch.assert_not_called()
        audits = self.store.rows("SELECT * FROM security_events WHERE run_id=?", (run,))
        self.assertEqual(len(audits), 5)
        self.assertTrue(all(not r["allowed"] and r["evidence_ref"] for r in audits))
        with self.g.core.storage.transaction(write=False) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM message_events WHERE msg_type='MQTT_REJECTION'").fetchone()[0], 5)
            self.assertEqual(db.execute("SELECT count(*) FROM commands").fetchone()[0], 0)
