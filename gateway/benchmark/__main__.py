"""Offline benchmark CLI. No hardware transport is selected by this command."""

import argparse
import json
from pathlib import Path

from .adapters.localhost_tcp import LocalhostTCPAdapter
from .adapters.simulated import SimulatedAdapter
from .adapters.aya_native import AyaNativeAdapter
from .config import PROTOCOLS, RunConfig, experiment_matrix
from .export import export_run
from .fixtures import generate
from .runner import BenchmarkRunner
from .scheduler import RealClock, VirtualClock


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    matrix = commands.add_parser("matrix", help="Write all 216 experiment configurations")
    matrix.add_argument("--output", required=True)
    fixtures = commands.add_parser("fixtures", help="Generate canonical JSON/C++ vectors")
    fixtures.add_argument("--output", required=True)
    run = commands.add_parser("run", help="Run a software responder")
    run.add_argument("--adapter", choices=("simulated", "localhost-tcp", "aya-native"), default="simulated")
    run.add_argument("--native-executable", help="Aya's desktop C++ executable (not ESP32 firmware)")
    run.add_argument("--protocol", choices=PROTOCOLS, default="tcp")
    run.add_argument("--payload", type=int, default=16)
    run.add_argument("--rate", type=int, default=10)
    run.add_argument("--count", type=int, default=500)
    run.add_argument("--condition", choices=("normal", "fault"), default="normal")
    run.add_argument("--full-suite", action="store_true")
    run.add_argument("--output", required=True)
    plot = commands.add_parser("plot", help="Plot existing exported summaries")
    plot.add_argument("--output", required=True)
    export = commands.add_parser("export", help="Regenerate settled run exports from the database")
    export.add_argument("--output", required=True)
    export.add_argument("--run-id", type=int, required=True)
    score = commands.add_parser("score", help="Evaluate hardware candidates after reviewed production gates")
    score.add_argument("--output", required=True)
    score.add_argument("--gates", required=True)
    args = parser.parse_args()
    target = Path(args.output)
    target.mkdir(parents=True, exist_ok=True)
    if args.command in ("export", "score"):
        runner = BenchmarkRunner(target / "benchmark_results.sqlite")
        try:
            if args.command == "export":
                print(export_run(runner, args.run_id, target))
            else:
                from .scoring import rank_candidates
                ids = runner.store.rows("SELECT run_id FROM benchmark_runs ORDER BY run_id")
                ranking = rank_candidates([runner.summary(row["run_id"]) for row in ids],
                                          json.loads(Path(args.gates).read_text(encoding="utf-8")))
                (target / "protocol-ranking.json").write_text(json.dumps(ranking, indent=2), encoding="utf-8")
                print(json.dumps(ranking))
        finally:
            runner.close()
        return
    if args.command == "fixtures":
        print(len(generate(target)["valid"]), "canonical vectors generated")
        return
    if args.command == "matrix":
        (target / "experiment-matrix.json").write_text(
            json.dumps([config.as_dict() for config in experiment_matrix()], indent=2), encoding="utf-8")
        print("216 configurations, 108000 requests")
        return
    if args.command == "plot":
        from .plotting import plot
        print(plot(target))
        return
    if args.full_suite and args.adapter != "simulated":
        parser.error("--full-suite currently exercises the software simulator only")
    configs = experiment_matrix() if args.full_suite else [
        RunConfig(args.protocol, args.payload, args.rate, condition=args.condition, request_count=args.count)]
    clock = VirtualClock() if args.adapter == "simulated" else RealClock()
    runner = BenchmarkRunner(target / "benchmark_results.sqlite", clock)
    try:
        for config in configs:
            adapter = (SimulatedAdapter(clock) if args.adapter == "simulated" else
                       AyaNativeAdapter(args.native_executable, target) if args.adapter == "aya-native" else
                       LocalhostTCPAdapter())
            run_id = runner.start_run(config, adapter)
            snapshot = runner.wait(run_id)
            folder = export_run(runner, run_id, target)
            if isinstance(adapter, AyaNativeAdapter):
                adapter.copy_evidence(folder)
            print(json.dumps(snapshot), flush=True)
            if snapshot["status"] != "COMPLETED":
                raise SystemExit(1)
    except KeyboardInterrupt:
        if runner.active_run is not None:
            run_id = runner.active_run
            runner.cancel_run(run_id)
            runner.wait(run_id)
            folder = export_run(runner, run_id, target)
            if isinstance(adapter, AyaNativeAdapter):
                adapter.copy_evidence(folder)
        raise SystemExit(130)
    finally:
        runner.close()


if __name__ == "__main__":
    main()
