"""Versioned statistics from persisted unique valid responses."""

import json
import math
from statistics import mean, median, stdev

ALGORITHM_VERSION = "mct431-m2-metrics-v1"


def percentile95(values):
    return sorted(values)[max(0, math.ceil(0.95 * len(values)) - 1)] if values else None


def summarize(run, requests, events, faults):
    valid = [row for row in requests if row["status"] == "SUCCESS"]
    rtts = [row["rtt_ms"] for row in valid]
    by_seq = {row["seq"]: row["rtt_ms"] for row in valid}
    differences = [abs(by_seq[seq] - by_seq[seq - 1]) for seq in sorted(by_seq) if seq - 1 in by_seq]
    dispatched = [row["dispatch_time_ns"] for row in requests]
    seconds = (run["end_ns"] - dispatched[0]) / 1e9 if dispatched and run["end_ns"] is not None else 0
    config = json.loads(run["config_json"])
    elapsed_dispatch = (dispatched[-1] - dispatched[0]) / 1e9 if len(dispatched) >= 2 else 0
    recovery = [(fault["recovery_at_ns"] - fault["enabled_at_ns"]) / 1e9 for fault in faults
                if fault["fault_type"] == "disconnect" and fault["recovery_at_ns"] is not None]
    return dict(
        run_id=run["run_id"], test_id=run["test_id"], protocol=run["protocol"],
        payload_bytes=run["payload_len"], requested_rate_msg_s=run["request_rate"],
        condition=run["condition"], repetition=run["repetition"], status=run["status"],
        evidence_kind=run["evidence_kind"], algorithm_version=ALGORITHM_VERSION,
        expected_count=config["request_count"], dispatched_count=len(requests),
        valid_count=len(valid), failed_count=sum(row["status"] in ("TIMEOUT", "SEND_ERROR") for row in requests),
        success_percent=100 * len(valid) / config["request_count"],
        mean_rtt_ms=mean(rtts) if rtts else None, median_rtt_ms=median(rtts) if rtts else None,
        p95_rtt_ms=percentile95(rtts), sample_sd_rtt_ms=stdev(rtts) if len(rtts) >= 2 else None,
        jitter_ms=mean(differences) if differences else None, jitter_pair_count=len(differences),
        achieved_rate_msg_s=(len(requests) - 1) / elapsed_dispatch if elapsed_dispatch > 0 else None,
        observation_seconds=seconds, goodput_bytes_s=len(valid) * run["payload_len"] / seconds if seconds > 0 else None,
        recovery_seconds=max(recovery) if recovery else None,
        missing_count=sum(row["missing"] for row in requests),
        duplicate_count=sum(event["event_type"] == "DUPLICATE" for event in events),
        late_count=sum(event["event_type"] == "LATE" for event in events),
        corrupt_count=sum(event["event_type"] == "CORRUPT" for event in events),
        out_of_order_count=sum(event["event_type"] == "OUT_OF_ORDER" for event in events),
        stale_count=sum(event["event_type"] == "STALE" for event in events),
        max_schedule_lag_ms=max(((r["dispatch_time_ns"] - r["scheduled_time_ns"]) / 1e6 for r in requests), default=0),
        max_outstanding=max((json.loads(event["metadata"]).get("outstanding", 0) for event in events), default=0),
    )
