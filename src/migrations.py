"""Transactional, forward-only SQLite schema migrations.

Unversioned (user_version=0) legacy databases are adopted in place. Migration
DDL and version changes use one BEGIN IMMEDIATE transaction; future versions
are rejected before any DDL is attempted.
"""
from __future__ import annotations

import sqlite3

CURRENT_SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS sensor_readings(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, source TEXT, gas_raw INTEGER,
  temperature REAL, humidity REAL, flame INTEGER, faults TEXT,
  level TEXT, score REAL, predicted_score REAL);
CREATE TABLE IF NOT EXISTS hazard_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, level TEXT, score REAL,
  reasons TEXT, actions TEXT);
CREATE TABLE IF NOT EXISTS alerts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, level TEXT, message TEXT,
  status TEXT DEFAULT 'ACTIVE');
CREATE TABLE IF NOT EXISTS system_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS personnel(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, designation TEXT NOT NULL,
  employee_id TEXT, disabled INTEGER NOT NULL DEFAULT 0, consent_ts REAL, created_ts REAL);
CREATE TABLE IF NOT EXISTS face_embeddings(
  id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER NOT NULL, embedding BLOB NOT NULL, created_ts REAL);
CREATE TABLE IF NOT EXISTS personnel_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL, kind TEXT, track_id INTEGER, person_id INTEGER,
  name TEXT, designation TEXT, zone TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT UNIQUE COLLATE NOCASE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','viewer')),
  disabled INTEGER NOT NULL DEFAULT 0,
  created_ts REAL);
"""

_REQUIRED_COLUMNS = {
    "sensor_readings": {"id", "ts", "source", "gas_raw", "temperature", "humidity", "flame", "faults", "level", "score", "predicted_score"},
    "hazard_events": {"id", "ts", "level", "score", "reasons", "actions"},
    "alerts": {"id", "ts", "level", "message", "status"},
    "system_events": {"id", "ts", "kind", "detail"},
    "personnel": {"id", "name", "designation", "employee_id", "disabled", "consent_ts", "created_ts"},
    "face_embeddings": {"id", "person_id", "embedding", "created_ts"},
    "personnel_events": {"id", "ts", "kind", "track_id", "person_id", "name", "designation", "zone", "detail"},
    "users": {"id", "username", "password_hash", "role", "disabled", "auth_epoch", "created_ts"},
}


def schema_version(db: sqlite3.Connection) -> int:
    return int(db.execute("PRAGMA user_version").fetchone()[0])


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    # Table names are constants defined in this module, not user input.
    return {row[1] for row in db.execute(f"PRAGMA table_info({table})")}


def validate_current(db: sqlite3.Connection) -> None:
    for table, required in _REQUIRED_COLUMNS.items():
        if not required <= _columns(db, table):
            raise ValueError(f"database schema missing required columns: {table}")


def _v1(db: sqlite3.Connection) -> None:
    # This string contains only static CREATE TABLE statements; executescript
    # would implicitly commit, so execute them individually.
    for sql in SCHEMA.split(";"):
        if sql.strip():
            db.execute(sql)


def _v2(db: sqlite3.Connection) -> None:
    # Phase 5 legacy databases may already contain auth_epoch but user_version=0.
    if "auth_epoch" not in _columns(db, "users"):
        db.execute("ALTER TABLE users ADD COLUMN auth_epoch INTEGER NOT NULL DEFAULT 0")


MIGRATIONS = {1: _v1, 2: _v2}


def migrate(db: sqlite3.Connection) -> int:
    if db.in_transaction:
        raise RuntimeError("migration requires a connection without an active transaction")
    db.execute("BEGIN IMMEDIATE")
    try:
        version = schema_version(db)
        if not 0 <= version <= CURRENT_SCHEMA_VERSION:
            raise ValueError(f"unsupported database schema version {version}; do not downgrade in place")
        for target in range(version + 1, CURRENT_SCHEMA_VERSION + 1):
            MIGRATIONS[target](db)
            db.execute(f"PRAGMA user_version={target}")
        validate_current(db)
        db.commit()
        return CURRENT_SCHEMA_VERSION
    except BaseException:
        db.rollback()
        raise
