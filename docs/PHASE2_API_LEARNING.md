# Phase 2 — Versioned API architecture and OpenAPI

[README](../README.md) · [Architecture](ARCHITECTURE.md) · [API and database](API_AND_DATABASE.md) · [OpenAPI JSON](../src/dashboard/openapi.json)

## 1. What problem are we solving?

The dashboard, monitoring clients and ESP32 device interact through Flask routes. Previously the JSON API was unversioned and its handlers were split across the browser page modules. A future payload or authentication change could break an existing integration. We now give new clients a stable major-version URL and a machine-readable contract, without deleting the old routes.

**API** means application programming interface. A client sends an HTTP request, the server checks authorization, executes the relevant logic, and returns an HTTP status and structured JSON. **Versioning** lets us introduce breaking changes in a future major version without silently changing existing clients. **OpenAPI** describes these operations, authentication schemes, parameters, response codes and JSON Schema types in a standard format.

## 2. Files and responsibilities

| File | What we did and why |
|---|---|
| [src/dashboard/api.py](../src/dashboard/api.py) | Moved status, history, alerts, people, health and device ingestion into a dedicated module; registered legacy and versioned paths on the same handlers. |
| [src/dashboard/__init__.py](../src/dashboard/__init__.py) | Kept authentication, authorization, CSRF, security headers and browser pages in the app factory; the actual ingestion view alone bypasses CSRF because it has separate bearer authentication. |
| [src/dashboard/extra.py](../src/dashboard/extra.py) | Retained the camera, personnel, zone, user and notification browser pages; removed duplicated JSON API responsibilities. |
| [src/dashboard/openapi.json](../src/dashboard/openapi.json) | OpenAPI 3.1.0 specification with API contract version 1.0.0, seven operations and typed request/response schemas; served as static metadata. |
| [src/sensor_reader.py](../src/sensor_reader.py) | During API boundary review, prevented integer values unrepresentable in SQLite from crashing cycle persistence: they become missing fields with an out-of-range fault. Normal readings and decision formulas are unchanged. |
| [tests/test_api_v1.py](../tests/test_api_v1.py) | 36 contract and compatibility cases: schema validity, live Flask response shapes, routing, access control, health, queue behavior and malformed inputs. |
| [requirements.txt](../requirements.txt) | Added OpenAPI and JSON Schema validators for automated verification. No validation library is imported by the production API. |

## 3. What happens when a request arrives?

```mermaid
sequenceDiagram
  participant Client as Signed-in client
  participant Flask as Flask routing and authentication
  participant API as Shared JSON handler
  participant Live as LiveState / Storage
  Client->>Flask: GET /api/v1/status
  Flask->>Flask: Validate session
  alt Session missing
    Flask-->>Client: 401 JSON error
  else Session valid
    Flask->>API: api_status()
    API->>Live: Read latest software status
    Live-->>API: Snapshot
    API-->>Client: 200 JSON + X-API-Version: 1
  end
```

The essential routing technique is stacking route decorators above a single function:

```python
@app.get("/api/status")
@app.get(API_PREFIX + "/status")
@login_required
def api_status():
    return jsonify(snapshot())
```

Both paths trigger the same function, so authorization and data access cannot drift between two duplicate implementations. Browser scripts and firmware keep the original URLs; clients implementing a new integration can use the v1 contract.

## 4. Learn the new API

| Method and new path | Purpose | Access |
|---|---|---|
| GET /api/v1/status | Latest software status, decisions, readings | Session |
| GET /api/v1/history?n=10 | Recent database rows | Session |
| GET /api/v1/alerts?active=1 | Recent active alerts | Session |
| GET /api/v1/people | Optional personnel and camera status | Session |
| GET /api/v1/health | Runner health (200/503) | Public |
| GET /api/v1/openapi.json | Static specification, no operational data | Public |
| POST /api/v1/ingest | Accept a device sample; return queued software commands | Device bearer key |

The legacy JSON URLs and /healthz remain supported; camera streams and browser mutations stay at their existing routes. There is deliberately no new JSON remote configuration, relay-reset or account-management endpoint.

Status codes: 200 success; 400 invalid input; 401 missing/invalid authentication; 403 forbidden browser role; 404 unavailable/unknown route; 405 wrong method; 413 oversized device request; 503 runner not healthy. Version 1 framework errors are returned as JSON and preserve HTTP status/method headers. Error text is for humans, not a stable machine-readable error code. Public health is intentionally small; 200 only indicates the runner is not known to have crashed and, if present, is alive. It is not a readiness, heartbeat, calibration, camera, model, relay or physical-safety certification.

Missing sensor fields and representable out-of-range numeric values are queued as faults, rather than silently changing them to a normal reading. The transport rejects malformed bodies, unknown fields and nonnumeric values. The request body is bounded to 1,024 bytes even for terminated WSGI streams with no supplied length. Sending the device key does not grant browser-session access, and signing in as an admin does not grant device access. Failed authentication/validation never drains the queued commands.

## 5. Run it yourself in VS Code

Use an isolated **simulation-only** database and notification-free demo, not actual machinery or real personnel data. On Windows, activate the existing virtual environment and install the updated dependencies:

```powershell
python -m pip install -r requirements.txt
python -m openapi_spec_validator src/dashboard/openapi.json
python -m pytest -q tests/test_api_v1.py
python -m src.users --db data/phase2_demo.db add phase2-viewer --role viewer
```

The user CLI prompts for the password twice. Use a new local demonstration password. Start the dashboard in another terminal:

```powershell
python -m src.main --sim --scenario normal --dashboard --no-ml --no-notify --db data/phase2_demo.db --log data/logs/phase2_demo.csv
```

Open http://127.0.0.1:5000 and sign in. Then open these addresses in the same browser:

- http://127.0.0.1:5000/api/v1/status
- http://127.0.0.1:5000/api/v1/history?n=10
- http://127.0.0.1:5000/api/v1/alerts?active=1
- http://127.0.0.1:5000/api/v1/people
- http://127.0.0.1:5000/api/v1/openapi.json

Health and static contract are accessible even without logging in:

```powershell
curl.exe -i http://127.0.0.1:5000/api/v1/health
curl.exe http://127.0.0.1:5000/api/v1/openapi.json
```

Import the checked-in JSON into a local OpenAPI client/editor to explore the schema; do not upload secrets, live status or real personnel data to public services. The relative server URL assumes the same dashboard origin. No interactive Swagger UI or CDN dependency is added. To stop the local simulation, press Ctrl+C. Do not add the demo database or credentials to Git.

## 6. How the contract is verified

The [official OpenAPI 3.1.0 specification](https://spec.openapis.org/oas/v3.1.0) defines the contract format. Our tests use its validator to validate the document, then JSON Schema to validate actual application responses. They compare the actual registered Flask routes with declared OpenAPI operations; ensure both legacy and v1 URLs resolve to the same views; compare representative responses, run authentication and CSRF tests; and test body size bounds, missing data, queue preservation and database-safe parsing.

### Observed local verification (18 December 2026)

- Python 3.12.16; NumPy 1.26.4; Flask 3.1.3; pytest 9.2.0; OpenAPI spec validator 0.7.2; JSON Schema 4.26.0; OpenCV headless 4.11.0.86 (local test dependency).
- OpenAPI CLI validation passed; compilation passed.
- Started the actual CLI dashboard via Waitress on localhost with an isolated temporary database, random local credentials, simulation, no ML and no notifications. The public spec returned 200, unauthenticated status returned 401, form login succeeded, and all four versioned read endpoints plus legacy status returned 200. The temporary database and server were removed after testing.
- **231 selected regression tests passed, 0 failures, 0 skips; 7 longer ML/evaluation tests deselected.** Includes all 36 new v1 cases and existing dashboard/extra, architecture, M1/sensors, decision engine, response, runner, storage, personnel, notification, face evaluation and fast ML/evaluation tests. One third-party AnyIO pytest deprecation warning.
- The workspace contains the verified application source rather than the complete binary model assets. The TensorFlow/deep-learning test module and longer synthetic training/evaluator tests were not included; GitHub Actions checks are separate evidence.

Reproduce the selected local regression run:

```powershell
python -m pytest -q tests/test_api_v1.py tests/test_architecture_phase1.py tests/test_dashboard.py tests/test_dashboard_extra.py tests/test_decision_engine.py tests/test_m1.py tests/test_notifiers.py tests/test_personnel.py tests/test_response.py tests/test_runner.py tests/test_storage_and_pipeline.py tests/test_eval_faces.py tests/test_evaluation.py tests/test_ml.py -k "not quick_suite_end_to_end and not training_writes_artifacts_and_reasonable_metrics and not ml_signals_reject_invalid_readings and not end_to_end_normal_with_ml_has_no_false_alarm and not end_to_end_hazards_still_shut_down_with_ml"
```

The full normal CI job executes `python -m pytest -q`; optional features may still skip until their dependencies are configured. The 231-test result is not a full-suite claim or new model score. Real-device calibration, health heartbeat/freshness checks, independent safety channels, command acknowledgements, real notification delivery, production TLS and supervised field tests are outside this phase. Large-scale concurrent ingestion and fault/recovery behavior require further testing.

## 7. Defend this phase in your FYP

**Why version the API?** To provide an explicit stable interface for new integrations and avoid breaking existing clients as the software evolves.

**Why OpenAPI instead of just README examples?** A machine-readable contract can be validated, compared against registered routes and used by client tooling. Documentation examples alone cannot check response shape automatically.

**Did the hazard algorithm change?** No; normal readings, model weights, thresholds and control rules are unchanged. A boundary fix marks SQLite-unrepresentable integer values as explicit faults; no new physical safety guarantee follows.

**What is next?** Phase 3: deterministic simulation and telemetry replay. Keep scenario inputs, randomness, timing and outputs reproducible before advanced fault/recovery tests.
