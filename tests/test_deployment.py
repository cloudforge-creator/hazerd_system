"""Phase 6 software-only migrations, snapshot safety, config, and HTTP process tests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys

import pytest

from scripts.smoke_deploy import smoke
from src.dashboard import create_app, load_secret_key
from src.db_admin import backup, digest_file, inspect_snapshot, restore, main as db_main
from src.deployment import DeploymentSettings, main as deploy_main
from src.migrations import CURRENT_SCHEMA_VERSION, MIGRATIONS, schema_version
from src.pipeline import HazardSystem
from src.runner import LiveState
from src.simulator import SimulatedSensorReader
from src.storage import Storage
from src.users import UserStore
from src.version import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_version_and_fresh_schema(tmp_path):
    assert (ROOT / "VERSION").read_text().strip() == __version__ == "0.6.0"
    with closing(Storage(str(tmp_path / "new.db"))) as db:
        assert db.schema_version == CURRENT_SCHEMA_VERSION and db.ready()
        assert db.count("users") == 0
    assert not db.ready()


def test_version_one_database_migrates_with_data_preserved(tmp_path):
    path = tmp_path / "v1.db"
    with closing(sqlite3.connect(path)) as db:
        MIGRATIONS[1](db)
        db.execute("PRAGMA user_version=1")
        db.execute("INSERT INTO users(username,password_hash,role) VALUES('operator','fixture-hash','viewer')")
        db.commit()
    with closing(Storage(str(path))) as st:
        assert st.query("SELECT username,auth_epoch FROM users") == [{"username": "operator", "auth_epoch": 0}]
        assert st.schema_version == 2
    with closing(Storage(str(path))) as st:
        assert st.count("users") == 1


def test_future_schema_refused_without_mutation(tmp_path):
    path = tmp_path / "future.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE sentinel(x)")
        db.execute("PRAGMA user_version=999")
        db.commit()
    with pytest.raises(ValueError, match="unsupported"):
        Storage(str(path))
    with closing(sqlite3.connect(path)) as db:
        assert schema_version(db) == 999
        assert db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall() == [("sentinel",)]


def test_migration_failure_rolls_back_ddl_and_version(tmp_path, monkeypatch):
    path = tmp_path / "failed.db"
    def fail(db):
        db.execute("ALTER TABLE users ADD COLUMN auth_epoch INTEGER NOT NULL DEFAULT 0")
        raise RuntimeError("injected migration failure")
    monkeypatch.setitem(MIGRATIONS, 2, fail)
    with pytest.raises(RuntimeError, match="injected"):
        Storage(str(path))
    with closing(sqlite3.connect(path)) as db:
        assert schema_version(db) == 0
        assert not db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()


def test_incomplete_legacy_schema_fails_closed(tmp_path):
    path = tmp_path / "malformed.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT)")
        db.execute("INSERT INTO users VALUES(1,'keep')")
        db.commit()
    with pytest.raises(ValueError, match="missing required columns"):
        Storage(str(path))
    with closing(sqlite3.connect(path)) as db:
        assert schema_version(db) == 0
        assert db.execute("SELECT * FROM users").fetchall() == [(1, "keep")]


def test_concurrent_migration_serializes(tmp_path):
    path = tmp_path / "concurrent.db"
    def start():
        with closing(Storage(str(path))) as db:
            return db.schema_version
    with ThreadPoolExecutor(max_workers=4) as ex:
        assert list(ex.map(lambda _: start(), range(4))) == [2] * 4


def test_online_wal_backup_restore_preserves_records_and_hash(tmp_path):
    source, snapshot, recovered = [tmp_path / name for name in ("source.db", "backup.db", "recovered.db")]
    with closing(Storage(str(source))) as st:
        st.db.execute("PRAGMA journal_mode=WAL").fetchone()
        UserStore(st).create("operator", "fixture-password", "viewer")
        st.add_alert(1000, "WARNING", "fixture")
        assert Path(str(source) + "-wal").exists()
        metadata = backup(source, snapshot)
        st.add_alert(1001, "CRITICAL", "later")
        assert st.count("alerts") == 2
        assert inspect_snapshot(snapshot, metadata["sha256"])["schema_version"] == 2
    out = restore(snapshot, recovered, metadata["sha256"])
    assert out["sha256"] == metadata["sha256"] == digest_file(recovered)
    with closing(Storage(str(recovered))) as db:
        assert db.count("alerts") == 1
        assert UserStore(db).verify("operator", "fixture-password")["role"] == "viewer"


@pytest.mark.parametrize("action", ["backup", "restore"])
def test_snapshot_operations_never_overwrite_existing_files(tmp_path, action):
    source, snapshot, destination = [tmp_path / name for name in ("s.db", "snapshot.db", "target.db")]
    with closing(Storage(str(source))):
        pass
    meta = backup(source, snapshot)
    destination.write_bytes(b"preserve this")
    with pytest.raises(FileExistsError):
        if action == "backup":
            backup(source, destination)
        else:
            restore(snapshot, destination, meta["sha256"])
    assert destination.read_bytes() == b"preserve this"


def test_restore_bad_digest_and_sidecar_rejected(tmp_path):
    source, target = tmp_path / "source.db", tmp_path / "target.db"
    with closing(Storage(str(source))):
        pass
    with pytest.raises(ValueError, match="SHA-256"):
        restore(source, target, "0" * 64)
    assert not target.exists() and not list(tmp_path.glob(".snapshot-*"))
    Path(str(target) + "-wal").touch()
    with pytest.raises(FileExistsError):
        restore(source, target, digest_file(source))
    assert not target.exists()


def test_snapshot_rejects_missing_or_unrecognized_database(tmp_path):
    with pytest.raises(sqlite3.Error):
        backup(tmp_path / "missing.db", tmp_path / "new.db")
    foreign = tmp_path / "foreign.db"
    with closing(sqlite3.connect(foreign)) as db:
        db.execute("CREATE TABLE other(a)")
        db.commit()
    with pytest.raises(ValueError, match="not a recognized"):
        backup(foreign, tmp_path / "new.db")
    assert not (tmp_path / "new.db").exists() and not list(tmp_path.glob(".snapshot-*"))


def test_db_admin_cli_verify_and_restore(tmp_path, capsys):
    src, out, restored = [tmp_path / name for name in ("s.db", "b.db", "r.db")]
    with closing(Storage(str(src))):
        pass
    db_main(["backup", "--source", str(src), "--out", str(out)])
    digest = json.loads(capsys.readouterr().out)["sha256"]
    db_main(["verify", "--source", str(out), "--sha256", digest])
    assert json.loads(capsys.readouterr().out)["sha256"] == digest
    db_main(["restore", "--source", str(out), "--out", str(restored), "--sha256", digest])
    assert json.loads(capsys.readouterr().out)["sha256"] == digest
    with pytest.raises(SystemExit, match="database operation failed"):
        db_main(["restore", "--source", str(out), "--out", str(restored), "--sha256", digest])


@pytest.mark.parametrize("override", [
    {"HAZARD_MODE": "hardware"}, {"HAZARD_SCENARIO": "unknown"},
    {"HAZARD_WEB_PORT": "0"}, {"HAZARD_WEB_PORT": "65536"}, {"HAZARD_WEB_PORT": "nan"},
    {"HAZARD_SEED": "-1"}, {"HAZARD_DATA_DIR": " "}, {"HAZARD_BIND_HOST": "example.com"},
    {"HAZARD_SECURE_COOKIE": "maybe"},
])
def test_invalid_deployment_settings_refused(override):
    with pytest.raises(ValueError):
        DeploymentSettings.from_env(override)


def test_deploy_config_forces_sim_and_redacts_secrets(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("HAZARD_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HAZARD_SECRET", "private-fixture-key-" * 3)
    monkeypatch.setenv("HAZARD_SECURE_COOKIE", "true")
    settings = DeploymentSettings.from_env(os.environ)
    args = settings.app_args()
    assert {"--sim", "--no-ml", "--no-notify", "--dashboard", "--secure-cookie"} <= set(args)
    assert not {"--http-ingest", "--port", "--camera"} & set(args)
    deploy_main(["config"])
    data = capsys.readouterr().out
    assert "private-fixture-key" not in data and json.loads(data)["mode"] == "simulation"


@pytest.fixture
def no_secret_env(monkeypatch):
    monkeypatch.delenv("HAZARD_SECRET", raising=False)
    monkeypatch.delenv("HAZARD_SECRET_FILE", raising=False)


def test_generated_session_secret_is_persistent_and_concurrent(tmp_path, no_secret_env):
    path = tmp_path / "key"
    with ThreadPoolExecutor(max_workers=4) as ex:
        keys = list(ex.map(lambda _: load_secret_key(str(path)), range(4)))
    assert len(set(keys)) == 1 and len(keys[0]) == 64
    assert path.read_text() == keys[0]
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600


def test_mounted_secret_and_weak_conflicting_settings(tmp_path, no_secret_env, monkeypatch):
    path = tmp_path / "mounted"
    path.write_text("example-key-" * 4)
    monkeypatch.setenv("HAZARD_SECRET_FILE", str(path))
    assert load_secret_key(str(tmp_path / "unused")) == path.read_text()
    monkeypatch.setenv("HAZARD_SECRET", "y" * 32)
    with pytest.raises(ValueError, match="configure only"):
        load_secret_key()
    monkeypatch.delenv("HAZARD_SECRET_FILE")
    monkeypatch.setenv("HAZARD_SECRET", "weak")
    with pytest.raises(ValueError, match="32"):
        load_secret_key()


def test_readiness_distinct_from_liveness_and_hazard_level(tmp_path):
    clock = [1000.0]
    with closing(Storage()) as db:
        system = HazardSystem(SimulatedSensorReader("fire"), storage=db, monotonic=lambda: clock[0])
        live = LiveState()
        app = create_app(system, live, UserStore(db), "test-key", secure_cookie=True)
        client = app.test_client()
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503
        system.start()
        for _ in range(80):
            live.update(*system.step())
        assert live.decision.level.value == "CRITICAL"
        assert client.get("/readyz").get_json() == {"status": "ready"}
        r = client.get("/api/v1/readiness")
        assert r.status_code == 200 and r.headers["X-API-Version"] == "1"
        clock[0] += 3
        assert client.get("/readyz").status_code == 503
        live.update(*system.step())
        assert client.get("/readyz").status_code == 200
        db.db.execute("PRAGMA user_version=999")
        assert client.get("/readyz").status_code == 503
        assert "Secure" in client.get("/login").headers["Set-Cookie"]
        system.stop()


@pytest.mark.skipif(os.name != "posix", reason="POSIX SIGTERM process integration")
def test_deployment_subprocess_restart_and_shutdown(tmp_path, no_secret_env):
    # The real HTTP and SIGTERM path runs on the Linux CI matrix. This
    # integration is selected by CI on POSIX; Windows uses Ctrl+C manually.
    data = tmp_path / "data"
    data.mkdir()
    db_path = data / "hazard.db"
    with closing(Storage(str(db_path))) as db:
        UserStore(db).create("smoke-user", "local-fixture-password", "admin")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "PYTHONPATH": str(ROOT), "HAZARD_DATA_DIR": str(data),
           "HAZARD_BIND_HOST": "127.0.0.1", "HAZARD_WEB_PORT": str(port),
           "HAZARD_MODE": "simulation", "HAZARD_SCENARIO": "normal", "HAZARD_SECURE_COOKIE": "false",
           "PYTHONUNBUFFERED": "1"}
    for _ in range(2):
        with (tmp_path / "deployment.log").open("a") as log:
            proc = subprocess.Popen([sys.executable, "-m", "src.deployment", "serve"], cwd=tmp_path,
                                    env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                result = smoke(f"http://127.0.0.1:{port}", "smoke-user", "local-fixture-password", timeout=30)
                assert result["authenticated"]
            finally:
                proc.terminate()
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        assert proc.returncode == 0, (tmp_path / "deployment.log").read_text()
    with closing(Storage(str(db_path))) as db:
        assert db.count("sensor_readings") >= 2
        assert len([e for e in db.recent_system(100) if e["kind"] == "stop"]) == 2
