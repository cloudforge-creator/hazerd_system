"""SQLite storage (WBS 3.4, 9.6). Thread-safe: the monitoring loop and the web dashboard share it."""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from typing import Callable

from src.migrations import CURRENT_SCHEMA_VERSION, migrate, schema_version

TABLES = {"sensor_readings", "hazard_events", "alerts", "system_events", "users", "personnel", "face_embeddings",
          "personnel_events"}


class Storage:
    def __init__(self, path: str = ":memory:", *, clock: Callable[[], float] | None = None):
        if path != ":memory:":
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.clock = clock
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock:
            try:
                self.schema_version = migrate(self.db)
            except BaseException:
                self.db.close()
                raise

    def ready(self) -> bool:
        """Bound lock acquisition for a lightweight readiness probe."""
        if not self.lock.acquire(timeout=0.1):
            return False
        try:
            return (schema_version(self.db) == CURRENT_SCHEMA_VERSION
                    and self.db.execute("SELECT 1").fetchone()[0] == 1)
        except sqlite3.Error:
            return False
        finally:
            self.lock.release()

    # -- generic helpers (used by UserStore too) --
    def execute(self, sql: str, args=()):
        with self.lock:
            cur = self.db.execute(sql, args)
            self.db.commit()
            return cur

    def query(self, sql: str, args=()) -> list:
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    # -- domain methods --
    def log_cycle(self, reading, decision) -> None:
        self.execute(
            "INSERT INTO sensor_readings(ts,source,gas_raw,temperature,humidity,flame,faults,"
            "level,score,predicted_score) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (reading.timestamp, reading.source, reading.gas_raw, reading.temperature,
             reading.humidity, reading.flame, ";".join(reading.faults),
             decision.level.value, decision.score, decision.predicted_score))

    def log_event(self, decision) -> None:
        self.execute("INSERT INTO hazard_events(ts,level,score,reasons,actions) VALUES(?,?,?,?,?)",
                     (decision.timestamp, decision.level.value, decision.score,
                      ";".join(decision.reasons), ";".join(decision.actions)))

    def add_alert(self, ts: float, level: str, message: str) -> int:
        return self.execute("INSERT INTO alerts(ts,level,message) VALUES(?,?,?)",
                            (ts, level, message)).lastrowid

    def acknowledge_alert(self, alert_id: int) -> bool:
        return self.execute("UPDATE alerts SET status='ACKNOWLEDGED' WHERE id=? AND status='ACTIVE'",
                            (alert_id,)).rowcount > 0

    def log_system(self, kind: str, detail: str = "") -> None:
        self.execute("INSERT INTO system_events(ts,kind,detail) VALUES(?,?,?)", (self.clock() if self.clock is not None else time.time(), kind, detail))

    def recent_alerts(self, n: int = 50, active_only: bool = False) -> list:
        where = "WHERE status='ACTIVE' " if active_only else ""
        return self.query(f"SELECT * FROM alerts {where}ORDER BY id DESC LIMIT ?", (n,))

    def recent_events(self, n: int = 50) -> list:
        return self.query("SELECT * FROM hazard_events ORDER BY id DESC LIMIT ?", (n,))

    def recent_readings(self, n: int = 100) -> list:
        return self.query("SELECT * FROM sensor_readings ORDER BY id DESC LIMIT ?", (n,))

    def recent_people_events(self, n: int = 50) -> list:
        return self.query("SELECT * FROM personnel_events ORDER BY id DESC LIMIT ?", (n,))

    def recent_system(self, n: int = 50) -> list:
        return self.query("SELECT * FROM system_events ORDER BY id DESC LIMIT ?", (n,))

    def prune_readings(self, keep_rows: int) -> int:
        """Keep only the newest `keep_rows` sensor readings (by id, so it is clock-independent).
        Alerts, hazard events and system events are small and are kept."""
        return self.execute("DELETE FROM sensor_readings WHERE id <= (SELECT MAX(id) FROM sensor_readings) - ?",
                            (int(keep_rows),)).rowcount

    def count(self, table: str) -> int:
        assert table in TABLES
        return self.query(f"SELECT COUNT(*) AS c FROM {table}")[0]["c"]

    def close(self) -> None:
        with self.lock:
            self.db.close()
