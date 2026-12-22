"""Both stations' portable C++ loops, gateway, API and scheduler. No physical measurements."""
import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from time import monotonic, sleep
from unittest.mock import patch

from fastapi.testclient import TestClient
from gateway import main
from gateway.bridge import TeamGateway
from gateway.transports.benchmark_link import DeviceAdapter


class NativeSerial:
    def __init__(self, executable, trace=None):
        self.trace = open(trace, "w", encoding="utf-8") if trace else None
        self.proc = subprocess.Popen([executable], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, encoding="utf-8")
        self.started = monotonic()
        self.buffer = bytearray()
        self.exchange(None)

    def exchange(self, line):
        if line:
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()
        while True:
            reply = self.proc.stdout.readline()
            if not reply:
                raise ConnectionError("Native firmware exited")
            if reply.strip() == "DONE":
                return
            if reply.startswith("TX "):
                raw = bytes.fromhex(reply[3:])
                self.record("A_TO_GATEWAY", raw_hex=raw.hex())
                self.buffer.extend(raw)
            elif reply.startswith("LOG "):
                self.record("NATIVE_DIAGNOSTIC", text=reply.strip())

    def record(self, direction, **fields):
        if self.trace:
            self.trace.write(json.dumps(dict(monotonic_s=monotonic(), direction=direction,
                                            hardware=False, **fields)) + "\n")
            self.trace.flush()

    def now(self):
        return int(1000 * (monotonic() - self.started))

    @property
    def in_waiting(self):
        self.exchange(f"TICK {self.now()}")
        return len(self.buffer)

    def write(self, data):
        self.record("GATEWAY_TO_A", raw_hex=data.hex())
        self.exchange(f"RX {self.now()} {data.hex()}")
        return len(data)

    def read(self, count):
        data = bytes(self.buffer[:count])
        del self.buffer[:count]
        return data

    def close(self):
        self.proc.stdin.close()
        self.proc.wait(5)
        self.proc.stdout.close()
        if self.trace:
            self.trace.close()


def wait_until(query, accept, seconds=20):
    end = monotonic() + seconds
    while monotonic() < end:
        result = query()
        if accept(result):
            return result
        sleep(.05)
    raise TimeoutError(str(result)[:650])


def exercise(client, full):
    def status():
        return client.get("/api/status").json()

    def command(kind, expected="COMPLETED", **fields):
        cmd = client.post("/api/command-ids").json()["cmd_id"]
        reply = client.post("/api/commands", json=dict(schema_version=1, cmd_id=cmd,
                                                      msg_type=kind, **fields))
        assert reply.status_code in (200, 202, 409), reply.text
        final = wait_until(lambda: client.get(f"/api/commands/{cmd}").json(),
                           lambda row: row["events"][-1]["event"] in ("COMPLETED", "FAILED", "REJECTED"))
        assert final["events"][-1]["event"] == expected, final
        if expected == "COMPLETED":
            assert [e["event"] for e in final["events"]] == ["DELIVERED", "ACCEPTED", "COMPLETED"]

    def start(protocol, condition="normal", key=None):
        return client.post("/api/benchmark/runs", json=dict(request_id=key or protocol+condition,
            scope="single", config=dict(protocol=protocol, request_rate=50, payload_len=128,
                                        condition=condition, repetition=1)))

    wait_until(status, lambda s: s["esp32_a_online"] and s["esp32_b_online"])
    print("Both firmware loops READY", flush=True)
    assert start("usb").status_code == 409
    command("SELECT_MODE", operating_mode="BENCHMARKING")
    assert status()["benchmark_ready"]
    command("START_BATCH", "REJECTED", target_parts=10)
    for protocol in ("usb", "tcp", "udp", "modbus"):
        for condition in (("normal", "fault") if full else ("normal",)):
            reply = start(protocol, condition)
            assert reply.status_code == 202, reply.text
            job = reply.json()["run"]["run_id"]
            command("SELECT_MODE", "REJECTED", operating_mode="PRODUCTION")
            result = wait_until(lambda: client.get(f"/api/benchmark/runs/{job}").json()["run"],
                                lambda r: r["status"] in ("FAILED", "COMPLETED"), 120)
            assert result["status"] == "COMPLETED", str(result)[:1200]
            stats = result["statistics"]
            print("Software", protocol, condition, stats["valid_count"], "valid of",
                  result["expected_count"], "duplicate", stats["duplicate_count"], "corrupt",
                  stats["corrupt_count"], "missing", stats["missing_count"], flush=True)
            assert result["evidence_kind"] == "SIMULATED"
            if condition == "normal":
                assert stats["valid_count"] == result["expected_count"], stats
            else:
                assert stats["duplicate_count"] >= 1 and stats["corrupt_count"] == 1, stats
                assert stats["missing_count"] >= 2 and stats["recovery_seconds"] is not None, stats
            assert client.get(result["artifacts"][0]["path"]).status_code == 200
    assert status()["produced_total"] == 0
    job = start("usb", key="cancel").json()["run"]["run_id"]
    url = f"/api/benchmark/runs/{job}"
    wait_until(lambda: client.get(url).json()["run"], lambda r: r["dispatched"] >= 1)
    client.post(url + "/cancel")
    wait_until(lambda: client.get(url).json()["run"], lambda r: r["status"] == "CANCELLED")
    command("SELECT_MODE", operating_mode="PRODUCTION")
    command("SET_BATCH_CONFIG", target_parts=10, cycle_time_ms=50, inspection_time_ms=100, rule_n=3, rule_k=0)
    command("START_BATCH", target_parts=10)
    command("SELECT_MODE", "REJECTED", operating_mode="BENCHMARKING")
    command("PAUSE_BATCH", batch_id=status()["batch_id"])
    command("SELECT_MODE", "REJECTED", operating_mode="BENCHMARKING")
    command("RESUME_BATCH", batch_id=status()["batch_id"])
    final = wait_until(status, lambda s: s["batch_status"] == "COMPLETED")
    assert [final[k + "_total"] for k in ("produced", "inspected", "accepted", "rejected")] == [10,10,7,3]
    print("Cancel, mode isolation, pause/resume and M1 batch verified: 10 produced, 10 inspected, 7 PASS, 3 FAIL")


def main_test():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board_a")
    parser.add_argument("board_b")
    parser.add_argument("--full", action="store_true")
    parser.add_argument("--output", type=Path, help="Save this software dataset, including partial failure evidence")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {
            "MCT431_BENCHMARK_DIR": str(Path(tmp) / "results"), "M2_BROKER": "",
            "MCT431_FIRMWARE_BUILD": "desktop-test"}), patch.object(DeviceAdapter, "evidence_kind", "SIMULATED"):
        main.gateway = TeamGateway("native", ("127.0.0.1", 5001), Path(tmp) / "test.db",
                                   open_port=lambda *a, **kw: NativeSerial(args.board_a, Path(tmp) / "usb-native.jsonl"))
        board_log = (Path(tmp) / "station-b-native.log").open("w", encoding="utf-8")
        board = subprocess.Popen([args.board_b], stdout=board_log, stderr=subprocess.STDOUT)
        try:
            with TestClient(main.app) as client:
                if not args.full:
                    jobs = main.gateway.benchmarks
                    configs = jobs.configurations
                    jobs.configurations = lambda job: [replace(c, request_count=16) for c in configs(job)]
                exercise(client, args.full)
        finally:
            board.terminate()
            board.wait(5)
            board_log.close()
            if args.output:
                shutil.copytree(tmp, args.output.resolve(), ignore=shutil.ignore_patterns("*.lock"))


if __name__ == "__main__":
    main_test()
