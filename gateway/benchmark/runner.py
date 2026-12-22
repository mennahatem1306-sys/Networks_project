"""Single-run controller, bounded pacing, correlation, deadlines, and settlement."""

import json
from threading import Event, Lock, Thread

from .atr import create_atr, validate_atr
from .database import BenchmarkStore, utc
from .faults import DEFAULT_FAULTS
from .metrics import summarize
from .scheduler import RealClock, Scheduler

FINAL = {"COMPLETED", "CANCELLED", "FAILED", "INTERRUPTED"}


class BenchmarkRunner:
    """One owner per benchmark database; adapters must make poll/send nonblocking."""

    def __init__(self, database, clock=None, *, hardware_gate=None):
        self.hardware_gate = hardware_gate
        self.store = BenchmarkStore(database)
        self.clock = clock or RealClock()
        self.lock = Lock()
        self.cancel_event = Event()
        self.active_run = None
        self.thread = None

    def close(self):
        with self.lock:
            if self.active_run is not None:
                raise RuntimeError("Cancel and wait for the active run before closing")
        self.store.close()

    def start_run(self, config, adapter):
        with self.lock:
            if self.active_run is not None:
                raise RuntimeError("A benchmark run is already active")
            if adapter.evidence_kind == "HARDWARE" and self.hardware_gate:
                self.hardware_gate()
            elif adapter.evidence_kind not in ("SIMULATED", "LOCALHOST_TCP", "NATIVE_ESP32B"):
                raise ValueError("Hardware adapters require the team's mode/readiness integration")
            run_id, test_id = self.store.create_run(config, adapter.evidence_kind)
            self.cancel_event.clear()
            self.active_run = run_id
            self.thread = Thread(target=self._execute, args=(run_id, test_id, config, adapter), daemon=True)
            self.thread.start()
            return run_id

    def wait(self, run_id, timeout=None):
        if self.active_run == run_id and self.thread is not None:
            self.thread.join(timeout)
        return self.snapshot(run_id)

    def cancel_run(self, run_id):
        with self.lock:
            if self.active_run == run_id:
                self.cancel_event.set()
        return self.snapshot(run_id)

    def snapshot(self, run_id):
        run = self.store.run(run_id)
        requests = self.store.requests(run_id)
        return dict(run_id=run_id, test_id=run["test_id"], status=run["status"],
                    expected_count=json.loads(run["config_json"])["request_count"],
                    evidence_kind=run["evidence_kind"], dispatched=len(requests),
                    outstanding=sum(row["status"] == "PENDING" for row in requests),
                    statistics=self.summary(run_id))

    def summary(self, run_id):
        return summarize(self.store.run(run_id), self.store.requests(run_id), self.store.events(run_id),
                         self.store.rows("SELECT * FROM fault_events WHERE run_id=?", (run_id,)))

    def event(self, run_id, kind, now, config, seq=None, reason=None, **metadata):
        with self.store.transaction() as db:
            db.execute("""INSERT INTO benchmark_events
                (run_id,seq,event_type,time_ns,source,transport,reason,metadata) VALUES (?,?,?,?,?,?,?,?)""",
                (run_id, seq, kind, now, "benchmark", config.protocol, reason, json.dumps(metadata)))

    def transition(self, run_id, status, config, **fields):
        with self.store.transaction() as db:
            assignments = ",".join(f"{key}=?" for key in fields)
            suffix = "," + assignments if fields else ""
            db.execute("UPDATE benchmark_runs SET status=?" + suffix + " WHERE run_id=?",
                       (status, *fields.values(), run_id))
        self.event(run_id, status, self.clock.now_ns(), config)

    def _execute(self, run_id, test_id, config, adapter):
        try:
            self.transition(run_id, "PREPARING", config)
            metadata = adapter.prepare(config, test_id)
            self.transition(run_id, "READY", config, adapter_metadata=json.dumps(metadata))
            started = self.clock.now_ns()
            self.transition(run_id, "RUNNING", config, start_ns=started, start_utc=utc())
            self._loop(run_id, test_id, config, adapter, started)
        except Exception as error:
            with self.store.transaction() as db:
                db.execute("UPDATE benchmark_requests SET status='INTERRUPTED' WHERE run_id=? AND status='PENDING'", (run_id,))
            self.transition(run_id, "FAILED", config, error=f"{type(error).__name__}: {error}",
                            end_ns=self.clock.now_ns(), end_utc=utc())
        finally:
            try:
                adapter.close()
            except Exception as error:
                self.transition(run_id, "FAILED", config, error=f"Adapter close failed: {error}",
                                end_utc=utc())
            finally:
                with self.lock:
                    self.active_run = None

    def _loop(self, run_id, test_id, config, adapter, started):
        scheduler = Scheduler(config, started)
        pending = {}
        next_seq = 0
        draining = False
        cancelled = False
        max_received = -1
        faults = {fault.seq: fault for fault in DEFAULT_FAULTS} if config.condition == "fault" else {}
        while True:
            now = self.clock.now_ns()
            cancelled = cancelled or self.cancel_event.is_set()
            # Timestamp at complete-response validation, consistently on the gateway clock.
            for response in adapter.poll(now):
                now = self.clock.now_ns()
                max_received = self._response(run_id, test_id, config, response, pending,
                                               max_received, now, cancelled)
            now = self.clock.now_ns()
            for seq, deadline in list(pending.items()):
                if now >= deadline:
                    with self.store.transaction() as db:
                        db.execute("""UPDATE benchmark_requests SET status=?,missing=1,
                            error_code=coalesce(error_code,'DEADLINE_EXCEEDED') WHERE run_id=? AND seq=?""",
                            ("CANCELLED" if cancelled else "TIMEOUT", run_id, seq))
                    del pending[seq]
                    self.event(run_id, "TIMEOUT", now, config, seq, outstanding=len(pending))
            if (cancelled or next_seq == config.request_count) and not draining:
                self.transition(run_id, "DRAINING", config)
                draining = True
            if draining and not pending:
                # A bounded grace interval records late/duplicate replies after last settlement.
                settled = self.clock.now_ns()
                until = settled + config.deadline_ms * 1_000_000
                while self.clock.now_ns() < until:
                    for response in adapter.poll(self.clock.now_ns()):
                        self._response(run_id, test_id, config, response, pending, max_received,
                                       self.clock.now_ns(), cancelled)
                    self.clock.wait_ns(1_000_000)
                unrecovered = self.store.rows("""SELECT * FROM fault_events WHERE run_id=?
                    AND fault_type='disconnect' AND recovery_at_ns IS NULL""", (run_id,))
                status = "CANCELLED" if cancelled else ("FAILED" if unrecovered else "COMPLETED")
                self.transition(run_id, status, config, end_ns=settled, end_utc=utc(),
                                error="No post-interruption recovery" if unrecovered and not cancelled else None)
                return
            if (not draining and len(pending) < config.max_outstanding and now >= scheduler.due(next_seq)
                    and getattr(adapter, "can_dispatch", True)):
                seq = next_seq
                fault = faults.get(seq)
                if fault:
                    self.event(run_id, "FAULT_INJECTION", now, config, seq, fault_type=fault.fault_type)
                    with self.store.transaction() as db:
                        db.execute("""INSERT INTO fault_events
                            (run_id,seq,fault_type,enabled_at_ns,planned_end_ns,effect)
                            VALUES (?,?,?,?,?,?)""", (run_id, seq, fault.fault_type, now,
                            now + fault.duration_ns if fault.duration_ns else None, "requested"))
                    adapter.inject_fault(fault)
                    if not fault.duration_ns:
                        with self.store.transaction() as db:
                            db.execute("""UPDATE fault_events SET completed_at_ns=?,effect='armed'
                                WHERE run_id=? AND seq=?""", (self.clock.now_ns(), run_id, seq))
                record = create_atr(test_id, seq, config.payload_len)
                dispatch = self.clock.now_ns()
                deadline = dispatch + config.deadline_ms * 1_000_000
                send_error = None
                transport_info = None
                try:
                    receipt = adapter.send_atr(record, (test_id, seq))
                    transport_info = json.dumps(receipt.metadata)
                except (OSError, ValueError) as error:
                    send_error = str(error)
                with self.store.transaction() as db:
                    db.execute("""INSERT INTO benchmark_requests
                        (run_id,seq,scheduled_time_ns,dispatch_time_ns,deadline_time_ns,status,fault_type,
                         transport_info,error_code) VALUES (?,?,?,?,?,?,?,?,?)""",
                        (run_id, seq, scheduler.scheduled(seq), dispatch, deadline,
                         "SEND_ERROR" if send_error is not None else "PENDING",
                         fault.fault_type if fault else None, transport_info, send_error))
                scheduler.dispatched(dispatch)
                if send_error is None:
                    pending[seq] = deadline
                self.event(run_id, "DISPATCH", dispatch, config, seq, outstanding=len(pending),
                           record_hex=record.hex(), schedule_lag_ns=dispatch - scheduler.scheduled(seq))
                if send_error is not None:
                    self.event(run_id, "SEND_ERROR", self.clock.now_ns(), config, seq, reason=send_error)
                next_seq += 1
            self.clock.wait_ns(1_000_000)

    def _response(self, run_id, test_id, config, response, pending, max_received, now, cancelled):
        result = validate_atr(response.record, test_id)
        now = self.clock.now_ns()
        meta = dict(response.metadata, record_hex=response.record.hex())
        if not result.valid:
            kind = "STALE" if result.error == "STALE_TEST_ID" else "CORRUPT"
            self.event(run_id, kind, now, config, result.seq, result.error, **meta)
            if kind == "CORRUPT" and result.test_id == test_id:
                with self.store.transaction() as db:
                    db.execute("""UPDATE benchmark_requests SET crc_valid=?,payload_valid=?,error_code=?
                        WHERE run_id=? AND seq=? AND status='PENDING'""",
                        (result.crc_valid, result.payload_valid, result.error, run_id, result.seq))
            return max_received
        rows = self.store.rows("SELECT * FROM benchmark_requests WHERE run_id=? AND seq=?", (run_id, result.seq))
        if not rows:
            self.event(run_id, "UNEXPECTED", now, config, result.seq, **meta)
            return max_received
        row = rows[0]
        if len(result.payload) != config.payload_len:
            self.event(run_id, "CORRUPT", now, config, result.seq, "WRONG_RUN_PAYLOAD_LENGTH", **meta)
            return max_received
        if row["status"] == "SUCCESS":
            with self.store.transaction() as db:
                db.execute("UPDATE benchmark_requests SET duplicate=1 WHERE run_id=? AND seq=?", (run_id, result.seq))
            self.event(run_id, "DUPLICATE", now, config, result.seq, **meta)
        elif cancelled or row["status"] != "PENDING" or now >= row["deadline_time_ns"]:
            with self.store.transaction() as db:
                db.execute("UPDATE benchmark_requests SET late=1 WHERE run_id=? AND seq=?", (run_id, result.seq))
            self.event(run_id, "LATE", now, config, result.seq, reason="CANCELLED" if cancelled else "DEADLINE_OR_SETTLED", **meta)
        else:
            disorder = result.seq < max_received
            with self.store.transaction() as db:
                db.execute("""UPDATE benchmark_requests SET status='SUCCESS',response_time_ns=?,rtt_ms=?,
                    crc_valid=1,payload_valid=1,out_of_order=?,error_code=NULL,source_log_ref=?
                    WHERE run_id=? AND seq=?""",
                    (now, (now - row["dispatch_time_ns"]) / 1e6, disorder,
                     response.metadata.get("source_log_ref"), run_id, result.seq))
                db.execute("""UPDATE fault_events SET recovery_at_ns=?,completed_at_ns=?,effect='recovered'
                    WHERE run_id=? AND fault_type='disconnect' AND recovery_at_ns IS NULL
                    AND planned_end_ns<=?""", (now, now, run_id, now))
            pending.pop(result.seq, None)
            self.event(run_id, "RESPONSE", now, config, result.seq, outstanding=len(pending), **meta)
            if disorder:
                self.event(run_id, "OUT_OF_ORDER", now, config, result.seq)
            max_received = max(max_received, result.seq)
        return max_received
