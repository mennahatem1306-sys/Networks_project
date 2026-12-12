"""Render figures from exported summaries; title all software evidence explicitly."""

import csv
from pathlib import Path


def plot(directory):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    root = Path(directory)
    rows = []
    for summary in sorted(root.glob("run-*/summary.csv")):
        with summary.open(encoding="utf-8") as stream:
            rows.extend(csv.DictReader(stream))
    if not rows:
        raise ValueError("No summary CSV files found")
    target = root / "plots"
    target.mkdir(exist_ok=True)
    for field, unit in (("mean_rtt_ms", "ms"), ("p95_rtt_ms", "ms"), ("jitter_ms", "ms"),
                        ("goodput_bytes_s", "bytes/s"), ("success_percent", "%"), ("recovery_seconds", "s"),
                        ("achieved_rate_msg_s", "messages/s")):
        fig, ax = plt.subplots(figsize=(max(9, min(len(rows), 24)), 5))
        for condition, color in (("normal", "#225ea8"), ("fault", "#ca5a19")):
            selected = [(index, float(row[field])) for index, row in enumerate(rows)
                        if row["condition"] == condition and row[field] != ""]
            if selected:
                ax.bar([index for index, _ in selected], [value for _, value in selected], label=condition, color=color)
        ax.set_xticks(range(len(rows)), [f'{r["evidence_kind"]}\n{r["protocol"]} {r["payload_bytes"]}B {r["requested_rate_msg_s"]}/s\nrun {r["run_id"]}' for r in rows], rotation=45, ha="right")
        ax.set_ylabel(f"{field} ({unit})")
        ax.set_title("SOFTWARE EVIDENCE — " + field + " | " + ", ".join(sorted({r["evidence_kind"] for r in rows})))
        if ax.containers:
            ax.legend()
        fig.tight_layout()
        fig.savefig(target / f"{field}.png", dpi=150)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(10, 5))
    for field in ("missing_count", "corrupt_count", "duplicate_count", "late_count", "out_of_order_count"):
        ax.plot([r["run_id"] for r in rows], [int(r[field]) for r in rows], marker="o", label=field)
    ax.set(xlabel="Run ID", ylabel="Event/request count", title="SOFTWARE EVIDENCE — Error classifications")
    ax.legend()
    fig.tight_layout()
    fig.savefig(target / "error_counts.png", dpi=150)
    plt.close(fig)
    return target
