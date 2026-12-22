"""Shared dashboard API for live Gateway adapters and offline software responders.

Start with: python -m uvicorn gateway.benchmark.web:app --host 127.0.0.1 --port 8002
"""

import asyncio
from contextlib import asynccontextmanager, closing
import csv
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
from threading import Event, RLock, Thread
import zipfile

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .adapters.simulated import SimulatedAdapter
from .adapters.aya_native import AyaNativeAdapter, NATIVE_LOGS, native_executable
from .config import RunConfig, experiment_matrix
from .export import export_run
from .runner import BenchmarkRunner, FINAL
from .scheduler import RealClock

ROOT = Path(__file__).resolve().parents[2]
EXPORT_FILES = {"raw.csv", "summary.csv", "events.csv", "faults.csv", "security.csv",
                "benchmark_configuration.json", *NATIVE_LOGS}


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    request_id: str = Field(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")
    scope: str = "single"
    config: dict | None = None
    responder: str = "simulated"

    @model_validator(mode="after")
    def valid_configuration(self):
        if self.responder not in ("simulated", "aya-native"):
            raise ValueError("Unknown offline responder")
        if self.responder == "aya-native" and (self.scope != "single" or
                not self.config or self.config.get("protocol") not in ("tcp", "udp", "modbus")):
            raise ValueError("Aya desktop runs support single TCP, UDP or Modbus runs; MQTT is stubbed")
        if self.scope not in ("single", "suite"):
            raise ValueError("scope must be single or suite")
        if self.scope == "suite":
            if self.config is not None:
                raise ValueError("A suite uses the fixed 216-configuration matrix")
        else:
            fields = {"protocol", "payload_len", "request_rate", "condition", "repetition"}
            if self.config is None or set(self.config) != fields:
                raise ValueError("Single runs require exactly the five benchmark settings")
            RunConfig(**self.config)
        return self


def problem(status, code, reason):
    return HTTPException(status, detail={"error_code": code, "reason": reason})


class DashboardBenchmarks:
    """Serializes UI jobs; each job contains one run or the complete matrix.

    Request IDs and child-run references survive restarts in a separate UI database.
    The engine database remains dedicated to its existing measurement schema.
    """

    def __init__(self, directory, clock=None, *, adapter_factory=None, hardware_gate=None,
                 firmware_build=None):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        if adapter_factory is not None and hardware_gate is None:
            raise ValueError("Hardware runs require a gateway readiness check")
        self.runner = BenchmarkRunner(self.directory / "benchmark_results.sqlite", clock or RealClock(),
                                      hardware_gate=hardware_gate)
        self.adapter_factory = adapter_factory
        self.firmware_build = firmware_build
        self.database = self.directory / "dashboard_requests.sqlite"
        self.lock = RLock()
        self.cancel = Event()
        self.worker = None
        self.active = None
        self.closed = False
        with closing(sqlite3.connect(self.database)) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
                    payload TEXT NOT NULL, status TEXT NOT NULL, error TEXT);
                CREATE TABLE IF NOT EXISTS members (
                    job_id INTEGER NOT NULL, position INTEGER NOT NULL,
                    engine_run_id INTEGER NOT NULL, PRIMARY KEY(job_id, position));
                UPDATE jobs SET status='INTERRUPTED', error='Gateway restarted'
                    WHERE status NOT IN ('COMPLETED','CANCELLED','FAILED','INTERRUPTED');
            """)

    def rows(self, sql, parameters=()):
        with closing(sqlite3.connect(self.database, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, parameters)]

    def execute(self, sql, parameters=()):
        with closing(sqlite3.connect(self.database, timeout=10)) as db, db:
            return db.execute(sql, parameters).lastrowid

    def job(self, job_id):
        rows = self.rows("SELECT * FROM jobs WHERE id=?", (job_id,))
        if not rows:
            raise problem(404, "RUN_NOT_FOUND", "Unknown dashboard run")
        return rows[0]

    def start(self, request):
        payload = json.dumps(request.model_dump(exclude={"request_id"}), sort_keys=True)
        with self.lock:
            if self.adapter_factory and "responder" in request.model_fields_set:
                raise problem(422, "OFFLINE_RESPONDER_FORBIDDEN", "Responder selection belongs to the offline app only")
            previous = self.rows("SELECT * FROM jobs WHERE request_id=?", (request.request_id,))
            if previous:
                saved = json.loads(previous[0]["payload"])
                saved.setdefault("responder", "simulated")
                if saved != json.loads(payload):
                    raise problem(409, "REQUEST_ID_CONFLICT", "This request ID already has different settings")
                return self.snapshot(previous[0]["id"])
            if self.closed or self.active is not None:
                raise problem(409, "BENCHMARK_BUSY", "Wait for the current benchmark to settle")
            if self.adapter_factory:
                self.runner.hardware_gate()
            elif request.responder == "aya-native" and not native_executable().is_file():
                raise problem(503, "NATIVE_RESPONDER_UNAVAILABLE", "Build Aya's native harness first")
            job_id = self.execute("INSERT INTO jobs(request_id,payload,status) VALUES (?,?,'QUEUED')",
                                  (request.request_id, payload))
            self.active = job_id
            self.cancel.clear()
            self.worker = Thread(target=self._run, args=(job_id,), daemon=True)
            self.worker.start()
            return self.snapshot(job_id)

    def configurations(self, job):
        payload = json.loads(job["payload"])
        configs = experiment_matrix() if payload["scope"] == "suite" else [RunConfig(**payload["config"])]
        if self.adapter_factory:
            return [replace(c, firmware_build=self.firmware_build or "unreported") for c in configs]
        return configs

    def _run(self, job_id):
        try:
            configs = self.configurations(self.job(job_id))
            with self.lock:
                if not self.cancel.is_set():
                    self.execute("UPDATE jobs SET status='RUNNING' WHERE id=?", (job_id,))
            for position, config in enumerate(configs, 1):
                with self.lock:
                    if self.cancel.is_set():
                        break
                    payload = json.loads(self.job(job_id)["payload"])
                    adapter = (self.adapter_factory(config) if self.adapter_factory else
                               AyaNativeAdapter(directory=self.directory) if payload.get("responder") == "aya-native" else
                               SimulatedAdapter(self.runner.clock))
                    run_id = self.runner.start_run(config, adapter)
                    self.execute("INSERT INTO members VALUES (?,?,?)", (job_id, position, run_id))
                self.runner.wait(run_id)
                folder = export_run(self.runner, run_id, self.directory)
                if isinstance(adapter, AyaNativeAdapter):
                    adapter.copy_evidence(folder)
                if self.runner.snapshot(run_id)["status"] == "FAILED":
                    raise RuntimeError(self.runner.store.run(run_id)["error"] or "Benchmark failed")
                if self.cancel.is_set():
                    break
            with self.lock:
                self.execute("UPDATE jobs SET status=? WHERE id=?",
                             ("CANCELLED" if self.cancel.is_set() else "COMPLETED", job_id))
                self._bundle(job_id)
        except Exception as error:
            self.execute("UPDATE jobs SET status='FAILED', error=? WHERE id=?", (str(error), job_id))
        finally:
            with self.lock:
                self.active = None

    def _bundle(self, job_id):
        target = self.directory / f"dashboard-{job_id:05d}"
        target.mkdir(exist_ok=True)
        members = self.rows("SELECT * FROM members WHERE job_id=? ORDER BY position", (job_id,))
        summaries = [dict(self.runner.summary(row["engine_run_id"]), run_number=row["position"])
                     for row in members]
        if summaries:
            with (target / "summary.csv").open("w", newline="", encoding="utf-8") as stream:
                writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
                writer.writeheader()
                writer.writerows(summaries)
        with zipfile.ZipFile(target / "evidence.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("dashboard-request.json", json.dumps(self.job(job_id), indent=2))
            if summaries:
                archive.write(target / "summary.csv", "summary.csv")
            for member in members:
                folder = export_run(self.runner, member["engine_run_id"], self.directory)
                for name in sorted(EXPORT_FILES):
                    if (folder / name).is_file():
                        archive.write(folder / name, f"{folder.name}/{name}")

    def snapshot(self, job_id):
        with self.lock:
            job = self.job(job_id)
            configs = self.configurations(job)
            members = self.rows("SELECT * FROM members WHERE job_id=? ORDER BY position", (job_id,))
            child_status = {}
            if members:
                marks = ",".join("?" for _ in members)
                child_status = {row["run_id"]: row["status"] for row in self.runner.store.rows(
                    f"SELECT run_id,status FROM benchmark_runs WHERE run_id IN ({marks})",
                    tuple(row["engine_run_id"] for row in members))}
            current = members[-1] if members else None
            position = current["position"] if current else 1
            config = configs[position - 1]
            run = self.runner.snapshot(current["engine_run_id"]) if current else {}
            status = job["status"]
            if status == "RUNNING" and run.get("status") not in FINAL:
                status = run.get("status", "PREPARING")
            result = dict(run, run_id=job_id, engine_run_id=current["engine_run_id"] if current else None,
                          request_id=job["request_id"], run_number=position, total_runs=len(configs),
                          completed_runs=sum(value == "COMPLETED" for value in child_status.values()),
                          protocol=config.protocol, config=config.as_dict(), expected_count=config.request_count,
                          dispatched=run.get("dispatched", 0), status=status,
                          evidence_kind=run.get("evidence_kind", "HARDWARE" if self.adapter_factory else
                              "NATIVE_ESP32B" if json.loads(job["payload"]).get("responder") == "aya-native" else "SIMULATED"),
                          responder="hardware" if self.adapter_factory else json.loads(job["payload"]).get("responder", "simulated"),
                          error=job["error"], artifacts=[])
            if status in FINAL:
                folder = self.directory / f"dashboard-{job_id:05d}"
                for name in ("summary.csv", "evidence.zip"):
                    if (folder / name).is_file():
                        result["artifacts"].append(dict(label="All runs: " + name,
                            path=f"/api/benchmark/runs/{job_id}/artifacts/{name}"))
                for member in members:
                    child = member["engine_run_id"]
                    if child_status[child] in FINAL:
                        for name in sorted(EXPORT_FILES):
                            if not (self.directory / f"run-{child:05d}" / name).is_file():
                                continue
                            result["artifacts"].append(dict(label=f"Run {member['position']}: {name}",
                                path=f"/api/benchmark/runs/{job_id}/artifacts/run-{child:05d}/{name}"))
            return result

    def current(self, request_id=None):
        with self.lock:
            rows = (self.rows("SELECT id FROM jobs WHERE request_id=?", (request_id,)) if request_id else
                    self.rows("SELECT id FROM jobs ORDER BY id DESC LIMIT 1"))
            return self.snapshot(rows[0]["id"]) if rows else None

    def cancel_job(self, job_id):
        with self.lock:
            self.job(job_id)
            if self.active == job_id:
                self.cancel.set()
                self.execute("UPDATE jobs SET status='DRAINING' WHERE id=?", (job_id,))
                if self.runner.active_run is not None:
                    self.runner.cancel_run(self.runner.active_run)
            return self.snapshot(job_id)

    def artifact(self, job_id, filename):
        with self.lock:
            job = self.job(job_id)
            if job["status"] not in FINAL:
                raise problem(409, "RUN_ACTIVE", "Wait for the run to settle before downloading")
            if filename in ("summary.csv", "evidence.zip"):
                path = self.directory / f"dashboard-{job_id:05d}" / filename
            else:
                pieces = filename.split("/")
                members = self.rows("SELECT engine_run_id FROM members WHERE job_id=?", (job_id,))
                folders = {f"run-{row['engine_run_id']:05d}" for row in members}
                if len(pieces) != 2 or pieces[0] not in folders or pieces[1] not in EXPORT_FILES:
                    raise problem(404, "ARTIFACT_NOT_FOUND", "Unknown export")
                run_id = int(pieces[0][4:])
                export_run(self.runner, run_id, self.directory)
                path = self.directory / pieces[0] / pieces[1]
            if not path.is_file():
                raise problem(404, "ARTIFACT_NOT_FOUND", "This export is unavailable")
            return path

    def close(self):
        with self.lock:
            self.closed = True
            if self.active is not None:
                self.cancel_job(self.active)
            worker = self.worker
        if worker:
            worker.join()  # Let deadlines and terminal logging settle before releasing the DB.
        self.runner.close()


def register_routes(app):
    @app.post("/api/benchmark/runs", status_code=202)
    async def start(request: StartRequest):
        return {"run": app.state.benchmarks.start(request)}

    @app.get("/api/benchmark/runs/current")
    def current(request_id: str | None = None):
        return {"run": app.state.benchmarks.current(request_id)}

    @app.get("/api/benchmark/runs/{job_id}")
    def get_run(job_id: int):
        return {"run": app.state.benchmarks.snapshot(job_id)}

    @app.post("/api/benchmark/runs/{job_id}/cancel")
    def cancel(job_id: int):
        return {"run": app.state.benchmarks.cancel_job(job_id)}

    @app.get("/api/benchmark/runs/{job_id}/artifacts/{filename:path}")
    def artifact(job_id: int, filename: str):
        path = app.state.benchmarks.artifact(job_id, filename)
        return FileResponse(path, filename=path.name)


def create_app(directory=None, clock=None):
    default = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MCT431" / "m2-offline"
    directory = Path(directory or os.environ.get("MCT431_BENCHMARK_OUTPUT", str(default)))

    @asynccontextmanager
    async def lifespan(app):
        app.state.benchmarks = DashboardBenchmarks(directory, clock)
        try:
            yield
        finally:
            await asyncio.to_thread(app.state.benchmarks.close)

    app = FastAPI(title="MCT431 Offline Benchmark Dashboard", lifespan=lifespan)
    app.mount("/operator-assets", StaticFiles(directory=ROOT / "operator_ui" / "assets"))

    def status():
        return dict(msg_type="STATUS_UPDATE", schema_version=1, state="IDLE",
                    operating_mode="BENCHMARKING", benchmark_api_version=1, benchmark_ready=True,
                    software_only=True, mock=False, esp32_a_online=False, esp32_b_online=False,
                    native_responder_ready=native_executable().is_file(),
                    batch_id=None, batch_status=None, config_version=0, target_parts=0,
                    produced_total=0, inspected_total=0, accepted_total=0, rejected_total=0,
                    queue_waiting=0, active_job_id=None, outstanding_permit_part_id=None,
                    mode_note="Offline Python engine; simulated replies. No physical boards or MQTT broker.")

    @app.get("/")
    def dashboard():
        return FileResponse(ROOT / "operator_ui" / "index.html")

    @app.get("/api/status")
    def get_status():
        return status()

    @app.websocket("/ws/status")
    async def websocket(socket: WebSocket):
        await socket.accept()
        try:
            while True:
                await socket.send_json(status())
                try:
                    await asyncio.wait_for(socket.receive_text(), timeout=1)
                except asyncio.TimeoutError:
                    pass
        except (WebSocketDisconnect, RuntimeError):
            pass

    register_routes(app)

    @app.post("/api/command-ids")
    @app.post("/api/commands")
    def production_disabled():
        raise problem(409, "OFFLINE_BENCHMARK_ONLY", "Production commands require the hardware Gateway")

    return app


app = create_app()
