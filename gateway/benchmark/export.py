"""Reproducible per-run CSV/JSON output from the benchmark database."""

import csv
import json
from pathlib import Path

from .faults import fault_configuration
from .metrics import ALGORITHM_VERSION


def write_csv(path, rows, fields):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def export_run(runner, run_id, directory):
    run = runner.store.run(run_id)
    if run["status"] not in {"COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED"}:
        raise ValueError("Settle the run before exporting")
    summary = runner.summary(run_id)
    target = Path(directory) / f"run-{run_id:05d}"
    target.mkdir(parents=True, exist_ok=True)
    raw = []
    for request in runner.store.requests(run_id):
        raw.append(dict(test_id=run["test_id"], protocol=run["protocol"],
            condition=run["condition"], repetition=run["repetition"], payload_bytes=run["payload_len"],
            requested_rate_msg_s=run["request_rate"], achieved_rate_msg_s=summary["achieved_rate_msg_s"],
            evidence_kind=run["evidence_kind"], **request))
    raw_fields = ("run_id", "test_id", "protocol", "condition", "repetition", "payload_bytes",
                  "requested_rate_msg_s", "achieved_rate_msg_s", "evidence_kind", "seq",
                  "scheduled_time_ns", "dispatch_time_ns", "deadline_time_ns", "status",
                  "response_time_ns", "rtt_ms", "crc_valid", "payload_valid", "duplicate", "late",
                  "missing", "out_of_order", "error_code", "fault_type", "transport_info", "source_log_ref")
    write_csv(target / "raw.csv", raw, raw_fields)
    write_csv(target / "summary.csv", [summary], tuple(summary))
    for table, name, fields in (
        ("benchmark_events", "events.csv", ("event_id", "run_id", "seq", "event_type", "time_ns", "source", "transport", "reason", "metadata")),
        ("fault_events", "faults.csv", ("event_id", "run_id", "seq", "fault_type", "enabled_at_ns", "planned_end_ns", "completed_at_ns", "recovery_at_ns", "effect")),
        ("security_events", "security.csv", ("event_id", "run_id", "principal", "event_type", "topic", "allowed", "evidence_ref")),
    ):
        write_csv(target / name, runner.store.rows(f"SELECT * FROM {table} WHERE run_id=?", (run_id,)), fields)
    configuration = dict(run=run, configuration=json.loads(run["config_json"]),
                         algorithm_version=ALGORITHM_VERSION, fault_schedule=fault_configuration(),
                         goodput_interval="first actual dispatch to final request response/deadline settlement",
                         terminal_observation_grace_ms=1000,
                         rtt_clock="gateway monotonic nanoseconds",
                         identity="non-reused test_id within this database; seq within a run")
    (target / "benchmark_configuration.json").write_text(json.dumps(configuration, indent=2), encoding="utf-8")
    return target
