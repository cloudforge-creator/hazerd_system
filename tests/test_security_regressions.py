"""Authorization regression tests against real accounts and in-memory storage."""
from urllib.parse import urlencode

import pytest

from src.dashboard import create_app
from src.pipeline import HazardSystem
from src.runner import LiveState
from src.simulator import SimulatedSensorReader
from src.storage import Storage
from src.users import UserStore
from tests.test_dashboard import token


@pytest.fixture
def env(tmp_path):
    storage = Storage()
    users = UserStore(storage)
    users.create("operator", "operator-pass-123", "admin")
    sim = SimulatedSensorReader("normal")
    sim.send = lambda command: None
    system = HazardSystem(sim, storage=storage)
    system.start()
    live = LiveState()
    live.update(*system.step())
    app = create_app(system, live, users, "test-only-key",
                     runtime_config_path=str(tmp_path / "config.json"))
    app.testing = True
    yield app, users, system
    system.stop()
    storage.close()


def sign_in(app, password="operator-pass-123", next_url="/"):
    c = app.test_client()
    resp = c.post("/login?" + urlencode({"next": next_url}), data={
        "username": "operator", "password": password, "csrf_token": token(c)})
    assert resp.status_code == 302
    return c, resp


@pytest.mark.parametrize("change", ["disable", "demote", "password"])
def test_account_change_invalidates_existing_session_and_blocks_mutation(env, change):
    app, users, system = env
    c, _ = sign_in(app)
    csrf = token(c, "/")
    assert c.get("/api/v1/status").status_code == 200
    if change == "disable":
        users.disable("operator")
    elif change == "demote":
        users.set_role("operator", "viewer")
    else:
        users.set_password("operator", "updated-pass-456")
    assert c.post("/control/reset", data={"csrf_token": csrf}).status_code == 302
    assert c.get("/api/v1/status").status_code == 401
    assert not any(e["kind"] == "relay_reset" for e in system.storage.recent_system(20))
    if change == "demote":
        refreshed, _ = sign_in(app)
        assert refreshed.get("/users").status_code == 403
    elif change == "password":
        refreshed, _ = sign_in(app, "updated-pass-456")
        assert refreshed.get("/api/v1/status").status_code == 200


@pytest.mark.parametrize("csrf", ["é", "安全", "invalid", ""])
def test_malformed_csrf_is_rejected_without_server_error(env, csrf):
    c, _ = sign_in(env[0])
    assert c.post("/control/reset", data={"csrf_token": csrf}).status_code == 400


@pytest.mark.parametrize("destination", ["//evil.example", "/\\evil.example", "/%2Fevil.example",
                                         "/\tevil.example", "/\r\n/evil.example", "https://evil.example"])
def test_login_rejects_untrusted_redirects(env, destination):
    _, response = sign_in(env[0], next_url=destination)
    assert response.headers["Location"] == "/"


def test_session_cookie_has_opaque_revision_and_tampering_fails(env):
    app, _, _ = env
    c, _ = sign_in(app)
    with c.session_transaction() as session:
        assert len(session["auth_tag"]) == 64
        assert "password_hash" not in session
    cookie = c.get_cookie(app.config["SESSION_COOKIE_NAME"])
    assert cookie.http_only and cookie.same_site == "Lax"
    c.set_cookie(app.config["SESSION_COOKIE_NAME"], "corrupted." + cookie.value)
    assert c.get("/api/v1/status").status_code == 401



@pytest.mark.parametrize("changes", ["disable_enable", "demote_promote"])
def test_old_session_does_not_revive_when_account_state_returns(env, changes):
    app, users, _ = env
    c, _ = sign_in(app)
    if changes == "disable_enable":
        users.disable("operator")
        users.enable("operator")
    else:
        users.set_role("operator", "viewer")
        users.set_role("operator", "admin")
    assert c.get("/api/v1/status").status_code == 401
    refreshed, _ = sign_in(app)
    assert refreshed.get("/api/v1/status").status_code == 200


def test_existing_database_migrates_auth_epoch_without_losing_users(tmp_path):
    import sqlite3
    from werkzeug.security import generate_password_hash
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE COLLATE NOCASE NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL, disabled INTEGER NOT NULL DEFAULT 0, created_ts REAL)")
        db.execute("INSERT INTO users(username,password_hash,role) VALUES(?,?,?)",
                   ("legacy", generate_password_hash("legacy-password"), "viewer"))
    storage = Storage(str(path))
    try:
        users = UserStore(storage)
        original = users.verify("legacy", "legacy-password", session_secret="test-key")
        assert original and storage.query("SELECT auth_epoch FROM users") == [{"auth_epoch": 0}]
        users.disable("legacy")
        users.enable("legacy")
        assert users.session_identity("legacy", "test-key")["session_tag"] != original["session_tag"]
        assert storage.query("SELECT auth_epoch FROM users") == [{"auth_epoch": 2}]
    finally:
        storage.close()
    again = Storage(str(path))
    try:
        assert again.query("SELECT auth_epoch FROM users") == [{"auth_epoch": 2}]
    finally:
        again.close()
