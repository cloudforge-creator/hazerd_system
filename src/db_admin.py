"""Backup, verify and restore SQLite snapshots without overwriting databases.

Commands are deliberately local/offline. Online backup is supported through
SQLite's backup API; restore creates a new file for an operator to review.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import time
from typing import Callable

from src.migrations import CURRENT_SCHEMA_VERSION, schema_version, validate_current


def _read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2.0)


def digest_file(path: Path) -> str:
    checksum = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            checksum.update(block)
    return checksum.hexdigest()


def inspect_snapshot(path: Path, expected_sha256: str | None = None) -> dict:
    if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("verification requires a standalone snapshot without sidecars")
    checksum = digest_file(path)
    if expected_sha256 is not None and checksum != expected_sha256.lower():
        raise ValueError("snapshot SHA-256 mismatch")
    with closing(_read_only(path)) as db:
        result = [row[0] for row in db.execute("PRAGMA integrity_check")]
        if result != ["ok"]:
            raise ValueError("SQLite integrity check failed")
        version = schema_version(db)
        if not 0 <= version <= CURRENT_SCHEMA_VERSION:
            raise ValueError(f"unsupported snapshot schema version {version}")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users", "sensor_readings", "alerts"} <= tables:
            raise ValueError("not a recognized hazard database snapshot")
        if version == CURRENT_SCHEMA_VERSION:
            validate_current(db)
    return {"schema_version": version, "sha256": checksum, "size_bytes": path.stat().st_size}


def _assert_unused(path: Path) -> None:
    # Refuse stale sidecars too: an old journal or WAL must never accidentally
    # become associated with a newly restored file.
    for suffix in ("", "-wal", "-shm", "-journal"):
        name = path.with_name(path.name + suffix)
        if name.exists() or name.is_symlink():
            raise FileExistsError(f"refusing to overwrite existing destination or sidecar: {name}")


def _publish_new(destination: Path, writer: Callable[[Path], None],
                 expected_sha256: str | None = None) -> dict:
    destination = destination.absolute()
    _assert_unused(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=".snapshot-", suffix=".db", dir=destination.parent)
    os.close(fd)
    temporary = Path(temp_name)
    try:
        writer(temporary)
        metadata = inspect_snapshot(temporary, expected_sha256)
        with temporary.open("rb") as handle:
            os.fsync(handle.fileno())
        _assert_unused(destination)
        # Atomic no-clobber publication on filesystems supporting hard links.
        # On unsupported filesystems fail closed; do not fall back to overwrite.
        os.link(temporary, destination)
        return {**metadata, "path": str(destination)}
    finally:
        for suffix in ("", "-wal", "-shm", "-journal"):
            temporary.with_name(temporary.name + suffix).unlink(missing_ok=True)


def backup(source: Path, destination: Path, timeout_s: float = 30.0) -> dict:
    if timeout_s <= 0:
        raise ValueError("backup timeout must be positive")
    deadline = time.monotonic() + timeout_s

    def copy_database(temporary: Path) -> None:
        def progress(_status, _remaining, _total):
            if time.monotonic() > deadline:
                raise TimeoutError("SQLite backup deadline exceeded")
        with closing(_read_only(source)) as src, closing(sqlite3.connect(temporary)) as dst:
            src.backup(dst, pages=128, progress=progress, sleep=0.1)
            # Publish a standalone file even if the source uses WAL.
            dst.execute("PRAGMA journal_mode=DELETE").fetchone()

    return _publish_new(destination, copy_database)


def restore(source: Path, destination: Path, expected_sha256: str) -> dict:
    if len(expected_sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in expected_sha256):
        raise ValueError("restore requires the backup's 64-character SHA-256")
    if any(Path(str(source) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
        raise ValueError("restore source must be a standalone snapshot without sidecars")
    # Check the bytes of the copied file, then integrity/version, before it is
    # visible at the target. The source is an immutable operator-managed backup.
    return _publish_new(destination, lambda target: shutil.copyfile(source, target), expected_sha256)


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    check = sub.add_parser("verify")
    check.add_argument("--source", type=Path, required=True)
    check.add_argument("--sha256")
    for action in ("backup", "restore"):
        cmd = sub.add_parser(action)
        cmd.add_argument("--source", type=Path, required=True)
        cmd.add_argument("--out", type=Path, required=True)
        if action == "restore":
            cmd.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "verify":
            result = inspect_snapshot(args.source, args.sha256)
        elif args.action == "backup":
            result = backup(args.source, args.out)
        else:
            result = restore(args.source, args.out, args.sha256)
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise SystemExit(f"database operation failed: {exc}") from exc
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
