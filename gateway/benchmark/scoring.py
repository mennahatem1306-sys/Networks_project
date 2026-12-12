"""Proposed scoring rubric. Team review precedes any hardware recommendation."""

import json
from statistics import mean

CANDIDATES = ("tcp", "mqtt_q1", "modbus")
WEIGHTS = dict(reliability=0.30, latency=0.20, recovery=0.15, timing=0.10,
               throughput=0.10, maintainability=0.10, security=0.05)
GATES = ("identifiers", "three_stages", "deduplication", "bounded_retries",
         "stale_rejection", "fault_recovery", "live_config", "real_batch")


def normalized(values, higher=True):
    smallest, largest = min(values.values()), max(values.values())
    if largest == smallest:
        return {key: 100.0 for key in values}
    return {key: 100 * ((value - smallest) if higher else (largest - value)) / (largest - smallest)
            for key, value in values.items()}


def rank_candidates(summaries, production_gates):
    """Requires a balanced, completed hardware matrix plus signed manual criteria."""
    eligible = []
    for candidate in CANDIDATES:
        entry = production_gates.get(candidate, {})
        if all(entry.get("gates", {}).get(gate) is True for gate in GATES):
            for key in ("maintainability", "security"):
                score = entry.get(key)
                if type(score) not in (int, float) or not 0 <= score <= 100:
                    raise ValueError(f"{candidate} needs reviewed {key} score from 0 to 100")
            if not entry.get("evidence_ref"):
                raise ValueError("Production gates require an evidence reference")
            eligible.append(candidate)
    if not eligible:
        raise ValueError("No candidate has passed all production gates")
    selected = {p: [r for r in summaries if r["protocol"] == p] for p in eligible}
    expected = {(length, rate, repeat, condition) for length in (16, 64, 128)
                for rate in (10, 50) for repeat in (1, 2, 3) for condition in ("normal", "fault")}
    for protocol, rows in selected.items():
        keys = [(r["payload_bytes"], r["requested_rate_msg_s"], r["repetition"], r["condition"]) for r in rows]
        if set(keys) != expected or len(keys) != len(expected):
            raise ValueError(f"{protocol} requires exactly 36 matched hardware runs")
        if any(r["evidence_kind"] != "HARDWARE" or r["status"] != "COMPLETED" for r in rows):
            raise ValueError("Protocol recommendations require completed hardware evidence")
        if any(any(r[field] is None for field in ("p95_rtt_ms", "sample_sd_rtt_ms", "jitter_ms", "goodput_bytes_s", "achieved_rate_msg_s"))
               or (r["condition"] == "fault" and r["recovery_seconds"] is None) for r in rows):
            raise ValueError("Missing measurements cannot be scored as zero")
    # Equal weighting across the same payload/rate/repetition/condition cells.
    inputs = {
        "reliability": {p: mean(r["success_percent"] for r in rows) for p, rows in selected.items()},
        "latency": {p: mean(r["p95_rtt_ms"] for r in rows) for p, rows in selected.items()},
        "recovery": {p: mean(r["recovery_seconds"] for r in rows if r["condition"] == "fault") for p, rows in selected.items()},
        "sd": {p: mean(r["sample_sd_rtt_ms"] for r in rows) for p, rows in selected.items()},
        "jitter": {p: mean(r["jitter_ms"] for r in rows) for p, rows in selected.items()},
        "goodput": {p: mean(r["goodput_bytes_s"] for r in rows) for p, rows in selected.items()},
        "rate": {p: mean(r["achieved_rate_msg_s"] for r in rows) for p, rows in selected.items()},
    }
    scores = {key: normalized(values, key not in ("latency", "recovery", "sd", "jitter"))
              for key, values in inputs.items()}
    ranking = []
    for protocol in eligible:
        components = {key: scores[key][protocol] for key in ("reliability", "latency", "recovery")}
        components.update(timing=(scores["sd"][protocol] + scores["jitter"][protocol]) / 2,
                          throughput=(scores["goodput"][protocol] + scores["rate"][protocol]) / 2,
                          maintainability=production_gates[protocol]["maintainability"],
                          security=production_gates[protocol]["security"])
        ranking.append(dict(protocol=protocol, components=components,
                            total=sum(WEIGHTS[key] * value for key, value in components.items())))
    return sorted(ranking, key=lambda item: (-item["total"], -item["components"]["reliability"],
                                              -item["components"]["latency"], item["protocol"]))
