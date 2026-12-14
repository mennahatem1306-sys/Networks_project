"""Separate durable benchmark storage. Production tables are never opened."""

from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from threading import Lock

SCHEMA = """
CREATE TABLE IF NOT EXISTS readiness_probes (test_id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS benchmark_runs (
 run_id INTEGER PRIMARY KEY, test_id INTEGER UNIQUE NOT NULL,
 protocol TEXT NOT NULL, payload_len INTEGER NOT NULL, request_rate INTEGER NOT NULL,
 condition TEXT NOT NULL, repetition INTEGER NOT NULL, status TEXT NOT NULL,
 start_utc TEXT, end_utc TEXT, start_ns INTEGER, end_ns INTEGER,
 config_hash TEXT NOT NULL, config_json TEXT NOT NULL, evidence_kind TEXT NOT NULL,
 adapter_metadata TEXT, error TEXT
);
CREATE TABLE IF NOT EXISTS benchmark_requests (
 run_id INTEGER NOT NULL REFERENCES benchmark_runs, seq INTEGER NOT NULL,
 scheduled_time_ns INTEGER NOT NULL, dispatch_time_ns INTEGER NOT NULL,
 deadline_time_ns INTEGER NOT NULL, status TEXT NOT NULL,
 response_time_ns INTEGER, rtt_ms REAL, crc_valid INTEGER, payload_valid INTEGER,
 duplicate INTEGER NOT NULL DEFAULT 0, late INTEGER NOT NULL DEFAULT 0,
 missing INTEGER NOT NULL DEFAULT 0, out_of_order INTEGER NOT NULL DEFAULT 0,
 error_code TEXT, fault_type TEXT, transport_info TEXT, source_log_ref TEXT,
 PRIMARY KEY(run_id,seq)
);
CREATE TABLE IF NOT EXISTS benchmark_events (
 event_id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES benchmark_runs,
 seq INTEGER, event_type TEXT NOT NULL, time_ns INTEGER NOT NULL,
 source TEXT NOT NULL, transport TEXT NOT NULL, reason TEXT, metadata TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fault_events (
 event_id INTEGER PRIMARY KEY, run_id INTEGER NOT NULL REFERENCES benchmark_runs,
 seq INTEGER NOT NULL, fault_type TEXT NOT NULL, enabled_at_ns INTEGER NOT NULL,
 planned_end_ns INTEGER, completed_at_ns INTEGER, recovery_at_ns INTEGER,
 effect TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS security_events (
 event_id INTEGER PRIMARY KEY, run_id INTEGER REFERENCES benchmark_runs,
 principal TEXT, event_type TEXT NOT NULL, topic TEXT, allowed INTEGER,
 evidence_ref TEXT
);
CREATE INDEX IF NOT EXISTS request_status ON benchmark_requests(run_id,status);
"""
ACTIVE = ("QUEUED", "PREPARING", "READY", "RUNNING", "DRAINING")


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class BenchmarkStore:
    _owners = set()
    _owner_guard = Lock()

    def __init__(self, filename):
        self.path = Path(filename).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._owner_guard:
            if self.path in self._owners:
                raise RuntimeError("A benchmark controller already owns this database")
            self._owners.add(self.path)
        self._owned = True
        self._lockfile = None
        try:
            self._acquire_file_lock()
            self._initialize()
        except Exception:
            self.close()
            raise

    def _acquire_file_lock(self):
        self._lockfile = self.path.with_suffix(self.path.suffix + ".lock").open("a+b")
        self._lockfile.seek(0, 2)
        if self._lockfile.tell() == 0:
            self._lockfile.write(b"0")
            self._lockfile.flush()
        self._lockfile.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(self._lockfile.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(self._lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def close(self):
        if self._lockfile is not None:
            self._lockfile.close()
            self._lockfile = None
        if self._owned:
            with self._owner_guard:
                self._owners.discard(self.path)
            self._owned = False

    def _initialize(self):
        # Refuse a production or unrelated database instead of adding benchmark tables.
        with closing(sqlite3.connect(self.path)) as db, db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            permitted = {"benchmark_runs", "benchmark_requests", "benchmark_events",
                         "fault_events", "security_events", "readiness_probes"}
            if tables - permitted:
                raise ValueError("Use a separate, dedicated benchmark database")
            db.executescript(SCHEMA)
            placeholders = ",".join("?" for _ in ACTIVE)
            db.execute(f"""UPDATE benchmark_requests SET status='INTERRUPTED', rtt_ms=NULL
                WHERE status='PENDING' AND run_id IN
                (SELECT run_id FROM benchmark_runs WHERE status IN ({placeholders}))""", ACTIVE)
            db.execute(f"""UPDATE benchmark_runs SET status='INTERRUPTED', end_utc=?,
                error='Process restarted before run completed' WHERE status IN ({placeholders})""",
                       (utc(), *ACTIVE))

    @contextmanager
    def transaction(self):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def rows(self, sql, parameters=()):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, parameters)]

    @staticmethod
    def _next_id(db):
        value = db.execute("""SELECT coalesce(max(test_id),0)+1 FROM
            (SELECT max(test_id) test_id FROM benchmark_runs UNION ALL
             SELECT max(test_id) FROM readiness_probes)""").fetchone()[0]
        if value > 65535:
            raise ValueError("test_id exhausted; archive dataset and start new device sessions")
        return value

    def reserve_probe(self):
        # READY checks need real, non-reusable IDs but are never measurements.
        with self.transaction() as db:
            value = self._next_id(db)
            db.execute("INSERT INTO readiness_probes VALUES (?)", (value,))
            return value

    def create_run(self, config, evidence_kind):
        with self.transaction() as db:
            test_id = self._next_id(db)
            cursor = db.execute("""INSERT INTO benchmark_runs
                (test_id,protocol,payload_len,request_rate,condition,repetition,status,
                 config_hash,config_json,evidence_kind)
                VALUES (?,?,?,?,?,?,'QUEUED',?,?,?)""",
                (test_id, config.protocol, config.payload_len, config.request_rate, config.condition,
                 config.repetition, config.config_hash, json.dumps(config.as_dict()), evidence_kind))
            return cursor.lastrowid, test_id

    def run(self, run_id):
        rows = self.rows("SELECT * FROM benchmark_runs WHERE run_id=?", (run_id,))
        if not rows:
            raise KeyError(run_id)
        return rows[0]

    def requests(self, run_id):
        return self.rows("SELECT * FROM benchmark_requests WHERE run_id=? ORDER BY seq", (run_id,))

    def events(self, run_id):
        return self.rows("SELECT * FROM benchmark_events WHERE run_id=? ORDER BY event_id", (run_id,))
