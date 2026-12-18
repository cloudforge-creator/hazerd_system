"""Phase 2 contract verification; no live camera, hardware, or external services."""
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate

from src.camera_hub import CameraHub
from src.dashboard import create_app
from src.dashboard.api import API_PREFIX, API_VERSION
from src.ingest import QueueSensorReader
from src.personnel.monitor import PersonnelMonitor
from src.pipeline import HazardSystem
from src.runner import LiveState
from src.simulator import SimulatedSensorReader
from src.storage import Storage
from src.users import UserStore

SPEC = json.loads((Path(__file__).resolve().parents[1] / "src/dashboard/openapi.json").read_text())
KEY = "test-device-key-123"
SAMPLE = {"gas": 180, "temp": 27.0, "hum": 55.0, "flame": 0}


def schema_check(schema, payload):
    # Resolve the document's local component references using JSON Schema 2020-12.
    Draft202012Validator({"components": SPEC["components"], **schema}).validate(payload)


def assert_contract(response, path, method="get", status=200):
    assert response.status_code == status
    assert response.headers["X-API-Version"] == API_VERSION
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.mimetype == "application/json"
    operation = SPEC["paths"][path][method]
    contract = operation["responses"].get(str(status), operation["responses"]["default"])
    data = response.get_json()
    # Python's normal JSON decoder accepts nonstandard NaN/Infinity. Require legal JSON.
    def reject_constant(value):
        raise AssertionError(f"nonstandard JSON constant in response: {value}")
    json.loads(response.get_data(as_text=True), parse_constant=reject_constant)
    schema_check(contract["content"]["application/json"]["schema"], data)
    return data


@pytest.fixture
def env(tmp_path):
    storage = Storage()
    sim = SimulatedSensorReader("normal", dt=0.5)
    sim.send = lambda command: None
    system = HazardSystem(sim, storage=storage)
    system.start()
    live = LiveState(mode="SIMULATION (contract test)", ai=["rules only"])
    ingest = QueueSensorReader(timeout=0.01, clock=lambda: 1234.0)
    users = UserStore(storage)
    users.create("test-viewer", "viewer-test-pass", "viewer")
    users.create("test-admin", "admin-test-pass", "admin")
    runner = SimpleNamespace(is_alive=lambda: True)

    def app(**kwargs):
        options = dict(ingest=ingest, device_key=KEY, runner=runner)
        options.update(kwargs)
        obj = create_app(system, live, users, "test-secret",
                         runtime_config_path=str(tmp_path / "config.json"), **options)
        obj.testing = True
        return obj

    yield SimpleNamespace(app=app, live=live, system=system, storage=storage,
                          ingest=ingest, runner=runner)
    system.stop()
    storage.close()


def signed_in(app, role="viewer"):
    client = app.test_client()
    # Authenticate against a real fixture account; set a deterministic CSRF
    # token afterward for the contract test's form assertions.
    username, password = ("test-admin", "admin-test-pass") if role == "admin" else ("test-viewer", "viewer-test-pass")
    with client.session_transaction() as session:
        session["csrf"] = "valid-test-csrf"
    assert client.post("/login", data={"username": username, "password": password,
                                      "csrf_token": "valid-test-csrf"}).status_code == 302
    with client.session_transaction() as session:
        session["csrf"] = "valid-test-csrf"
    return client


def post(client, path="/api/v1/ingest", body=SAMPLE, key=KEY, **kwargs):
    headers = {"Authorization": "Bearer " + key} if key is not None else {}
    return client.post(path, json=body, headers=headers, **kwargs)


def test_openapi_valid_and_matches_mapped_operations(env):
    validate(SPEC)
    app = env.app()
    # Every explicit versioned route must have a contract, and vice versa.
    actual = {(rule.rule.removeprefix(API_PREFIX), method.lower())
              for rule in app.url_map.iter_rules() if rule.rule.startswith(API_PREFIX + "/")
              for method in rule.methods - {"HEAD", "OPTIONS"}}
    expected = {(path, method) for path, operations in SPEC["paths"].items()
                for method in operations}
    assert actual == expected
    assert SPEC["servers"][0]["url"] == API_PREFIX
    assert SPEC["info"]["version"].split(".")[0] == API_VERSION
    for name in ("status", "history", "alerts", "people", "ingest"):
        method = "POST" if name == "ingest" else "GET"
        adapter = app.url_map.bind("localhost")
        assert adapter.match(f"/api/{name}", method=method) == adapter.match(f"{API_PREFIX}/{name}", method=method)
    assert app.url_map.bind("localhost").match("/healthz") == app.url_map.bind("localhost").match(API_PREFIX + "/health")


def test_public_openapi_is_static_and_contract_valid(env):
    c = env.app().test_client()
    payload = assert_contract(c.get(API_PREFIX + "/openapi.json"), "/openapi.json")
    assert payload == SPEC
    assert KEY not in json.dumps(payload)
    assert "test-secret" not in json.dumps(payload)
    assert len(payload["paths"]) == 8


@pytest.mark.parametrize("name", ["status", "history", "alerts", "people"])
def test_read_endpoints_require_session_even_with_device_key(env, name):
    c = env.app().test_client()
    for headers in ({}, {"Authorization": "Bearer " + KEY}):
        v1 = c.get(f"{API_PREFIX}/{name}", headers=headers)
        legacy = c.get(f"/api/{name}", headers=headers)
        assert assert_contract(v1, "/" + name, status=401) == legacy.get_json()
        assert legacy.status_code == 401


@pytest.mark.parametrize("role", ["viewer", "admin"])
def test_status_before_and_after_cycle_contract_and_legacy(env, role):
    c = signed_in(env.app(), role)
    before = assert_contract(c.get(API_PREFIX + "/status"), "/status")
    assert before["reading"] is None and before["level"] is None
    env.live.update(*env.system.step())
    # Freeze the same clock for both URLs; this checks every field exactly.
    from unittest.mock import patch
    with patch("src.dashboard.api.time.time", return_value=env.live.started + 2):
        legacy = c.get("/api/status").get_json()
        v1 = assert_contract(c.get(API_PREFIX + "/status"), "/status")
    assert v1 == legacy and v1["steps"] == 1 and v1["reading"]["source"] == "simulation"


def test_history_empty_and_bounds_order_contract(env):
    c = signed_in(env.app())
    assert assert_contract(c.get(API_PREFIX + "/history"), "/history") == []
    reading, decision, _ = env.system.step()
    for idx in range(1004):
        reading.timestamp = float(idx)
        env.storage.log_cycle(reading, decision)
    for query, n in (("", 120), ("?n=no", 120), ("?n=0", 1), ("?n=-5", 1),
                     ("?n=4", 4), ("?n=5000", 1000)):
        v1 = assert_contract(c.get(API_PREFIX + "/history" + query), "/history")
        assert v1 == c.get("/api/history" + query).get_json()
        assert len(v1) == n and [r["id"] for r in v1] == sorted(r["id"] for r in v1)
    assert isinstance(v1[-1]["faults"], str)


def test_alert_filter_order_and_schema(env):
    a = env.storage.add_alert(1.0, "WARNING", "Synthetic test warning")
    env.storage.add_alert(2.0, "EARLY_WARNING", "Synthetic test prediction")
    env.storage.add_alert(3.0, "CRITICAL", "Synthetic test critical")
    env.storage.acknowledge_alert(a)
    c = signed_in(env.app())
    for query, n in (("", 3), ("?active=1", 2), ("?active=0", 3)):
        v1 = assert_contract(c.get(API_PREFIX + "/alerts" + query), "/alerts")
        assert v1 == c.get("/api/alerts" + query).get_json()
        assert len(v1) == n and v1[0]["level"] == "CRITICAL"
        assert v1[1]["level"] == "EARLY_WARNING"


def test_people_optional_subsystems_and_populated_contract(env):
    c = signed_in(env.app())
    assert assert_contract(c.get(API_PREFIX + "/people"), "/people") == {
        "people": [], "monitor": None, "camera": None
    }
    # Actual status methods without camera startup or face inference.
    hub = CameraHub(source=None)
    monitor = PersonnelMonitor(hub, engine=None, store=None, zones_provider=lambda: [],
                               level_getter=lambda: env.system.engine.level)
    monitor._snapshot = [dict(track_id=1, name="Example person", designation="Operator",
                              status="identified", zones=["Test zone"], seen_s=1.0,
                              box=[0.2, 0.3, 0.1, 0.1])]
    c = signed_in(env.app(hub=hub, monitor=monitor))
    v1 = assert_contract(c.get(API_PREFIX + "/people"), "/people")
    assert v1 == c.get("/api/people").get_json()
    assert v1["people"][0]["track_id"] == 1
    assert v1["camera"]["frame_age_s"] is None and v1["monitor"]["camera_state"] == "LIVE"


@pytest.mark.parametrize("crashed,alive,status", [(False, True, 200), (True, True, 503), (False, False, 503)])
def test_health_is_public_and_keeps_legacy_semantics(env, crashed, alive, status):
    env.live.crashed = crashed
    env.runner.is_alive = lambda: alive
    c = env.app().test_client()
    v1 = assert_contract(c.get(API_PREFIX + "/health"), "/health", status=status)
    legacy = c.get("/healthz")
    assert legacy.status_code == status and legacy.get_json() == v1
    assert v1["status"] == ("ok" if status == 200 else "degraded")


def test_health_without_runner(env):
    c = env.app(runner=None).test_client()
    assert assert_contract(c.get(API_PREFIX + "/health"), "/health") == {"status": "ok"}


@pytest.mark.parametrize("path", ["/api/ingest", "/api/v1/ingest"])
def test_ingest_device_key_not_browser_role_and_rejects_non_ascii(env, path):
    c = signed_in(env.app(), "admin")
    for key in (None, "wrong", "é"):
        result = post(c, path, key=key)
        assert result.status_code == 401 and result.get_json() == {"error": "unauthorized"}
        assert result.headers["WWW-Authenticate"] == "Bearer"
        if path.startswith(API_PREFIX):
            assert_contract(result, "/ingest", "post", 401)
    assert env.ingest.q.empty()
    assert len([x for x in env.storage.recent_system(50) if x["kind"] == "ingest_denied"]) == 1


@pytest.mark.parametrize("legacy_first", [True, False])
def test_ingest_shared_queue_and_command_drain(env, legacy_first):
    c = env.app().test_client()
    for path in (["/api/ingest", API_PREFIX + "/ingest"] if legacy_first else [API_PREFIX + "/ingest", "/api/ingest"]):
        env.ingest.send("TEST-COMMAND")
        r = post(c, path)
        assert r.status_code == 200 and r.get_json() == {"ok": True, "commands": ["TEST-COMMAND"]}
        if path.startswith(API_PREFIX):
            assert_contract(r, "/ingest", "post")
        row = env.ingest.read()
        assert row.valid and row.source == "http" and row.gas_raw == SAMPLE["gas"]
    assert env.ingest.take_commands() == []


@pytest.mark.parametrize("bad", [{"gas": True}, {"gas": None}, {"gas": "180"}, {"gas": []},
                                {"x": 1}, [1,2], 123, "gas"])
def test_ingest_rejects_invalid_transport_types_and_keeps_pending_command(env, bad):
    c = env.app().test_client()
    env.ingest.send("TEST-COMMAND")
    assert_contract(post(c, body=bad), "/ingest", "post", 400)
    assert env.ingest.q.empty()
    assert assert_contract(post(c), "/ingest", "post")["commands"] == ["TEST-COMMAND"]


@pytest.mark.parametrize("raw,content_type", [(b'{broken', "application/json"),
                                             (b'{"gas": 180}', "text/plain"), (b'', "application/json")])
def test_ingest_malformed_body(env, raw, content_type):
    c = env.app().test_client()
    r = c.post(API_PREFIX + "/ingest", data=raw, content_type=content_type,
               headers={"Authorization": "Bearer " + KEY})
    assert_contract(r, "/ingest", "post", 400)
    assert env.ingest.q.empty()


def test_ingest_missing_and_out_of_range_become_sensor_faults(env):
    c = env.app().test_client()
    for body in ({}, {"gas": 2000, "temp": 27, "hum": 50, "flame": 0}, {"gas": 12.5}):
        schema_check(SPEC["components"]["schemas"]["IngestRequest"], body)
        assert_contract(post(c, body=body), "/ingest", "post")
        row = env.ingest.read()
        assert not row.valid and row.faults


@pytest.mark.parametrize("known_length", [True, False])
def test_ingest_bounded_body_and_exact_limit(env, known_length):
    c = env.app().test_client()
    for size, status in ((1024, 200), (1025, 413)):
        data = b"{}" + b" " * (size - 2)
        overrides = {} if known_length else {"CONTENT_LENGTH": "", "wsgi.input_terminated": True}
        r = c.post(API_PREFIX + "/ingest", input_stream=io.BytesIO(data), content_type="application/json",
                   headers={"Authorization": "Bearer " + KEY}, environ_overrides=overrides)
        assert_contract(r, "/ingest", "post", status)
    assert env.ingest.q.qsize() == 1


def test_enormous_integer_fault_survives_pipeline_and_storage(env):
    # The HTTP parser formerly accepted enormous finite integer values that
    # SQLite could not store. Keep the faulty reading observable, not a crash.
    c = signed_in(env.app())
    body = {"gas": 1e100, "temp": 27, "hum": 50, "flame": -1e100}
    assert_contract(post(c, body=body), "/ingest", "post")
    http_system = HazardSystem(env.ingest, storage=env.storage)
    http_system.start()
    reading, decision, executed = http_system.step()
    env.live.update(reading, decision, executed)
    assert reading.gas_raw is None and reading.flame is None
    assert {"gas_raw:out_of_range", "flame:out_of_range"} <= set(reading.faults)
    row = assert_contract(c.get(API_PREFIX + "/history"), "/history")[-1]
    assert row["gas_raw"] is None and row["flame"] is None
    assert "gas_raw:out_of_range" in row["faults"]


def test_disabled_ingestion_returns_json_error_in_v1(env):
    c = env.app(device_key=None).test_client()
    assert_contract(post(c), "/ingest", "post", 404)
    assert post(c, path="/api/ingest").status_code == 404


def test_versioned_routing_errors_and_other_posts_still_require_csrf(env):
    c = signed_in(env.app())
    for method, path, status in (("get", "/api/v1/unknown", 404), ("post", "/api/v1/unknown", 404),
                                 ("post", "/api/v1/status", 405), ("get", "/api/v1/ingest", 405)):
        response = c.open(path, method=method.upper())
        assert response.status_code == status
        assert response.is_json and response.get_json()["error"]
        assert response.headers["X-API-Version"] == "1"
        if status == 405:
            assert "Allow" in response.headers
    assert c.post("/control/reset").status_code == 400
    assert c.post("/control/reset", data={"csrf_token": "valid-test-csrf"}).status_code == 403
    assert c.get("/api/v2/status").status_code == 404
    assert c.get("/healthz").headers.get("X-API-Version") is None
