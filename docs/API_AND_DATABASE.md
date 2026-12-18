# API and database reference

[Back to README](../README.md) · [Architecture](ARCHITECTURE.md) · [Deployment](DEPLOY.md)

Source of truth: [src/dashboard/__init__.py](../src/dashboard/__init__.py), [src/dashboard/extra.py](../src/dashboard/extra.py), [src/dashboard/api.py](../src/dashboard/api.py), [OpenAPI JSON](../src/dashboard/openapi.json), [src/storage.py](../src/storage.py), [src/users.py](../src/users.py) and [src/personnel/registry.py](../src/personnel/registry.py).

Examples below are illustrative payloads, not live measurements. The default local base URL is `http://127.0.0.1:5000`. Start with `python -m src.main --sim --scenario normal --dashboard --no-notify` after creating an administrator.

## Authentication and response conventions

- Browser pages and read-only JSON APIs require a valid Flask session, except login, health, readiness and the static specification. The session is established by submitting the login form; there is no public token-login API in this project.
- Protected API requests without a session return HTTP 401 JSON; protected HTML routes redirect to login.
- Admin-only routes enforce the role; unauthorized HTML actions return 403.
- All browser POSTs, including login/logout, require the CSRF token supplied by the application's rendered form. Missing/invalid tokens return 400. Perform writes through the UI instead of copying a session/token into a script.
- Both URLs for the device ingestion view are the only CSRF-exempt write route. The view checks a separate bearer key using constant-time comparison; user session roles do not authorize it. Versioned requests with no matched route keep their 404/405 response and cannot mutate anything.
- Flask form actions normally redirect and provide flash feedback, not a JSON success schema. Some routes are unavailable when optional modules are off.
- Version 1 replies carry `X-API-Version: 1`; framework-generated errors on the v1 path use JSON `{"error":"..."}`, with original HTTP status and Allow headers retained. The health endpoint reflects runner health, not a calibrated sensor/actuator test. A 200 response does not certify hazard safety or physical output state.
- Dashboard access is plain HTTP on localhost by default. Use appropriate TLS and network controls before any remote exposure; never treat a device key as a replacement for TLS.

## Read-only JSON and camera endpoints

The versioned interface is documented in [OpenAPI 3.1 JSON](../src/dashboard/openapi.json) and served from `/api/v1/openapi.json`. It has specification version 1.0.0 and URL major version 1. The legacy paths remain functional, with no scheduled removal; existing browser scripts and firmware still use them. Camera streaming and administrative form routes are not part of the v1 JSON contract.

| Version 1 method/path | Legacy route | Access | Parameters | Response |
|---|---|---|---|---|
| `GET /api/v1/status` | `GET /api/status` | Signed-in | None | Latest decision, reading, software actions/state, AI notes, runner health |
| `GET /api/v1/history` | `GET /api/history` | Signed-in | `n` defaults 120, clamped 1–1000 | Recent SQLite sensor rows, chronological order within returned set |
| `GET /api/v1/alerts` | `GET /api/alerts` | Signed-in | `active=1` filters to ACTIVE | Up to 100 recent alerts, newest first |
| `GET /api/v1/people` | `GET /api/people` | Signed-in | None | `people` array, `monitor` status (or null), `camera` status (or null) |
| `GET /api/v1/health` | `GET /healthz` | Unauthenticated | None | `{"status":"ok"}` / 200, or `{"status":"degraded"}` / 503 |
| `GET /api/v1/readiness` | `GET /readyz` | Unauthenticated | None | `{"status":"ready"}` / 200, or `{"status":"not_ready"}` / 503; requires a fresh valid completed cycle and usable current DB |
| `GET /api/v1/openapi.json` | — | Unauthenticated | None | Static OpenAPI contract; no system/secret data |
| — | `GET /camera/stream` | Signed-in | None | MJPEG multipart stream; 404 if no hub, 503 if viewer limit reached |
| — | `GET /camera/snapshot.jpg` | Signed-in | None | Current JPEG; 503 if no frame |

### Status shape (representative, abridged)

```json
{
  "level": "SAFE",
  "score": 0.0,
  "predicted_score": 0.0,
  "early_warning": false,
  "degraded": false,
  "reasons": [],
  "actions": [],
  "executed": [],
  "mode": "SIMULATION (normal)",
  "ai": ["ML models loaded", "temperature LSTM off (no device-trained model)", "camera off"],
  "relay": "POWERED",
  "buzzer": "OFF",
  "safety": {
    "relay_command": "arm_accepted",
    "shutdown_latched": false,
    "physical_feedback": false,
    "transport_inhibited": false,
    "reset_eligible": false,
    "monitoring_fresh": true,
    "response_errors": 0,
    "last_response_error": null,
    "runner_stalled": false
  },
  "uptime_s": 8.0,
  "steps": 16,
  "errors": 0,
  "last_error": null,
  "crashed": false,
  "runner_alive": true,
  "reading": {
    "gas_raw": 180,
    "temperature": 27.0,
    "humidity": 55.0,
    "flame": 0,
    "faults": [],
    "source": "simulation"
  },
  "reading_age_s": 0.0
}
```

Before the first completed cycle some decision/reading fields are null. AI status is informational; it does not guarantee a model has completed warm-up or been validated. Relay/buzzer values represent responder state, not hardware feedback. The legacy relay strings POWERED and SHUT DOWN (latched) denote adapter acceptance only. UNKNOWN and SHUTDOWN PENDING (latched) distinguish no enable/shutdown result and an outstanding shutdown request. The safety object exposes software command state, transport inhibition, error count, freshness and reset eligibility (a hint, rechecked at reset time). Simulated reading age is reported as zero; real readings use elapsed time since timestamp.

History rows correspond to `sensor_readings` in the schema below and use Unix seconds for `ts`. Alert rows have `id`, `ts`, `level`, `message` and `status`; an early-warning alert may use `EARLY_WARNING` as its kind in addition to hazard levels. Status is ACTIVE or ACKNOWLEDGED in normal application behavior. Alert acknowledgment is an application action; it does not clear the physical hazard or reset the latch.

After signing in, the browser itself can open `/api/v1/status`, `/api/v1/history?n=10` and `/api/v1/alerts?active=1`; sensitive responses should remain local/private. Use `curl.exe http://127.0.0.1:5000/api/v1/health` for a session-free local health check.

## Device ingestion

**Hardware-dependent interface:** enabled only with `--http-ingest --dashboard` and a random secret of at least 16 characters in `HAZARD_DEVICE_KEY`. This is independent of user login; the ESP32 sketch is provided but is not board-validated. Do not mix device input with a physical load until a controlled hardware validation has been completed.

| Request property | Contract |
|---|---|
| Method / route | `POST /api/v1/ingest`; legacy `POST /api/ingest` |
| Header | `Authorization: Bearer <device-key>` |
| Content type | `application/json` |
| Body | Object containing only `gas`, `temp`, `hum`, `flame` keys (missing fields become faults) |
| Value type | Numeric (not bool); canonical parser checks finiteness, integer requirements and range; integers outside SQLite representation become null + fault |
| Payload size | Maximum 1024 bytes, checked on declared length and actual bounded WSGI stream read |
| Result | `{"ok":true,"commands":[...]}` |
| Error | 404 disabled; 401 wrong key; 413 oversized; 400 invalid object/unexpected keys/nonnumeric fields |

Example valid **synthetic** request:

```json
{"gas":180,"temp":27.0,"hum":55.0,"flame":0}
```

Example reply:

```json
{"ok":true,"commands":[]}
```

A transport-level HTTP 200 means the sample was queued, even if sensor values have faults. It does not confirm a completed decision, persistence or physical action. Invalid JSON, unknown keys and nonnumeric fields are rejected before enqueuing. A rejected request does not drain the software command buffer. Commands can include `RELAY:0`, `RELAY:1`, `BUZZER:0` or `BUZZER:1`. Optional commands are drained from the reader when a device posts. A pending relay command is stored separately (shutdown supersedes enable and is repeated until explicit re-arm; an enable request expires after 2 seconds). A real HTTP pipeline inhibits enable when its last completed valid cycle is stale or incoming data is faulty. No firmware acknowledgement is implemented. QueueSensorReader holds up to 50 readings, evicts old samples under load, and reports link:no_data after timeout or link:stale for queued samples older than the 2-second prototype freshness budget. The optional command deque holds at most 20 entries.

## Browser pages and mutation routes

All POST operations below are CSRF-protected browser form submissions. Angle-bracketed values are Flask path parameters.

| Method and path | Access | Form/query and behavior |
|---|---|---|
| `GET /login` | Public | Render login and CSRF form |
| `POST /login` | Public form + CSRF | `username`, `password`; sets session on verified credentials, failed login 401 or 429 while locked |
| `POST /logout` | Session form + CSRF | Clears session |
| `GET /` | Signed-in | Live dashboard |
| `GET /alerts` | Signed-in | Recent alert list and active count |
| `POST /alerts/<int:alert_id>/ack` | Admin | Acknowledge active alert, audit user |
| `GET /logs` | Signed-in | `kind=readings` (or events, system, people), `n` defaults 100, clamped 1–500 |
| `GET /config` | Signed-in | Show tunables and notification status |
| `POST /config` | Admin | Fields matching `runtime_config.TUNABLES`; strict numeric/range/cross-field validation, atomic local JSON replacement before locked live update, audit |
| `POST /control/reset` | Admin | Reset only after fresh completed SAFE cycle, no early warning/fault, shutdown accepted, monitoring active; software enable request |
| `GET /camera` | Signed-in | Camera view, monitor status and zone configuration |
| `POST /zones/save` | Admin | `zones_json`, validate normalized zone coordinates/designations, persist when enabled |
| `GET /personnel` | Signed-in | Registry and optional face model/camera status |
| `POST /personnel/add` | Admin | `name`, `designation`, optional `employee_id`, `consent=yes`; requires personnel module |
| `POST /personnel/<int:person_id>/enroll` | Admin | Multipart `photos`, up to 5 per request / 4 MiB each; each must contain a usable face |
| `POST /personnel/<int:person_id>/enroll-live` | Admin | Enroll from available camera frame |
| `POST /personnel/<int:person_id>/<action>` | Admin | `toggle` / `clear` / `delete`; delete removes linked embeddings and person events |
| `GET /users` | Admin | Account management |
| `POST /users/add` | Admin | `username`, `password`, `role` |
| `POST /users/<username>/<action>` | Admin | `disable` / `enable` / `role` / `password`; role/password field where relevant; last-admin protections |
| `POST /notifications/test` | Admin | Queue a test message only when provider configured; check logs and actual consenting recipient |

The `/static/...` file route serves framework static assets. It is not a sensor/control API. The routes above reflect the current source, not legacy endpoints such as `/data` or `/reset_relay`.

For the versioning design, client examples and contract-verification commands, see [Phase 2 learning guide](PHASE2_API_LEARNING.md).

## Database schema

**File:** `data/hazard.db` (set alternate location with `--db`; `src.users --db <path> ...` must target the same file).

**Definition:** [src/migrations.py](../src/migrations.py), called by [src/storage.py](../src/storage.py). Transactional migrations use SQLite user_version (current version 2); unversioned databases are adopted without deleting rows, and newer unsupported versions are refused. All eight have an auto-increment INTEGER primary key `id`. Types below match the SQLite declaration; optional nullable values are not invented as zero.

```mermaid
erDiagram
  PERSONNEL ||--o{ FACE_EMBEDDINGS : "application person_id"
  PERSONNEL o|--o{ PERSONNEL_EVENTS : "optional application person_id"
  PERSONNEL {
    INTEGER id PK
    TEXT name
    TEXT designation
    TEXT employee_id
    INTEGER disabled
    REAL consent_ts
    REAL created_ts
  }
  FACE_EMBEDDINGS {
    INTEGER id PK
    INTEGER person_id
    BLOB embedding
    REAL created_ts
  }
  PERSONNEL_EVENTS {
    INTEGER id PK
    REAL ts
    TEXT kind
    INTEGER track_id
    INTEGER person_id
    TEXT name
    TEXT designation
    TEXT zone
    TEXT detail
  }
```

The diagram describes relationships managed by application queries and deletion logic, **not SQL-enforced foreign keys**. A person can have many embeddings and events; a personnel event may represent an unknown person and have a null reference. `users` is the separate login-account table, not linked to `personnel` by a foreign key. Other event/readings tables do not reference each other by ID.

### Complete column inventory

| Table | Declared columns (in addition to `id INTEGER PRIMARY KEY AUTOINCREMENT`) | Writer |
|---|---|---|
| `sensor_readings` | `ts REAL`, `source TEXT`, `gas_raw INTEGER`, `temperature REAL`, `humidity REAL`, `flame INTEGER`, `faults TEXT`, `level TEXT`, `score REAL`, `predicted_score REAL` | pipeline `log_cycle` on each completed cycle |
| `hazard_events` | `ts REAL`, `level TEXT`, `score REAL`, `reasons TEXT`, `actions TEXT` | pipeline `log_event` on level transition or early-warning rise |
| `alerts` | `ts REAL`, `level TEXT`, `message TEXT`, `status TEXT DEFAULT 'ACTIVE'` | pipeline `add_alert` on escalation/early-warning rise; admin acknowledgment |
| `system_events` | `ts REAL`, `kind TEXT`, `detail TEXT` | startup/shutdown, runner, dashboard admin/auth, notifier results |
| `personnel` | `name TEXT NOT NULL`, `designation TEXT NOT NULL`, `employee_id TEXT`, `disabled INTEGER NOT NULL DEFAULT 0`, `consent_ts REAL`, `created_ts REAL` | personnel registry |
| `face_embeddings` | `person_id INTEGER NOT NULL`, `embedding BLOB NOT NULL`, `created_ts REAL` | personnel registry, 128-dimensional normalized float32 SFace vectors |
| `personnel_events` | `ts REAL`, `kind TEXT`, `track_id INTEGER`, `person_id INTEGER`, `name TEXT`, `designation TEXT`, `zone TEXT`, `detail TEXT` | personnel monitor / registry |
| `users` | `username TEXT UNIQUE COLLATE NOCASE NOT NULL`, `password_hash TEXT NOT NULL`, `role TEXT NOT NULL CHECK(role IN ('admin','viewer'))`, `disabled INTEGER NOT NULL DEFAULT 0`, `auth_epoch INTEGER NOT NULL DEFAULT 0`, `created_ts REAL` | users CLI and admin UI |

Reasons, actions and faults are semicolon-delimited text in these tables, not separate relational tables. `hazard_events.actions` represents the action plan; the API's `executed` list reflects commands issued in the latest cycle. Neither is physical actuator acknowledgment. Personnel deletion manually removes matching embeddings and personnel events; it does not guarantee removal of references in unrelated system logs or backups.

```mermaid
flowchart LR
  READER["Validated reading"] --> STEP["Completed HazardSystem cycle"]
  ENGINE["Decision and reasons"] --> STEP
  STEP --> SR["sensor_readings"]
  STEP --> HE["hazard_events (transition)"]
  STEP --> AL["alerts (escalation / early warning)"]
  ADMIN["Admin / CLI actions"] --> US["users"]
  ADMIN --> AL
  ADMIN --> PE["personnel"]
  PE --> EMB["face_embeddings"]
  VISION["Personnel monitor"] --> EV["personnel_events"]
  RUN["Runner / notification results / auth"] --> SYS["system_events"]
  SR --> UI["Signed-in dashboard / JSON APIs"]
  HE --> UI
  AL --> UI
  SYS --> UI
  EV --> UI
```

## Inspect locally (read-only)

First run a simulation or create a user to generate the database. On an activated Windows Python environment from the repository root:

```powershell
Get-ChildItem data -Filter *.db
python -c "import sqlite3; c=sqlite3.connect('file:data/hazard.db?mode=ro',uri=True); print([r[0] for r in c.execute('SELECT name FROM sqlite_master WHERE type=? ORDER BY name',('table',))])"
python -c "import sqlite3; c=sqlite3.connect('file:data/hazard.db?mode=ro',uri=True); print(c.execute('SELECT ts,source,level,score FROM sensor_readings ORDER BY id DESC LIMIT 5').fetchall())"
```

SQLite also creates internal bookkeeping such as `sqlite_sequence`; this is not a ninth application table. The read-only URI intentionally fails instead of creating a new database when the file is absent. Do not publish database contents, password hashes, face embeddings or real personnel/recipient identifiers.

## Retention, local files and backup

- `Storage` uses an RLock around a single SQLite connection with `check_same_thread=False`. Calls commit writes; the dashboard runner and other modules share it.
- Dashboard runner default reading retention is 2,419,200 most recent reading IDs (about 14 days at 2 Hz), checked hourly. Alerts, hazard events, system events and personnel events are not pruned by that rule. Pruning does not automatically compact the on-disk file.
- The CLI and dashboard also append raw sensor CSV to `data/logs/sensor_log.csv` (or `--log`). CSV history and database retention are separate; manage their storage.
- Dashboard config overrides use `data/runtime_config.json`; zone polygons use `data/zones.json` (or `--zones`); notification configuration uses `data/notifications*.json` local copies. Dashboard session key is `HAZARD_SECRET` or `data/secret_key`. These settings are not all stored in SQLite.
- Stop the application for a consistent simple file backup, then protect the database, runtime settings, zones, recipient config and secret key separately. Never include these in a public Git commit. Backups with biometrics need access controls and an appropriate deletion policy.
- Review schema and migration implications before changing column definitions. The current schema uses CREATE TABLE IF NOT EXISTS, not a versioned migration system.

See [deployment](DEPLOY.md) for operational details and [personnel privacy](PERSONNEL.md) for identity limitations.

### Account-session revision (Phase 5)

Protected views re-check account status and a keyed opaque revision on every request. Role, password, disable and enable operations increment the revision; old cookies require login again, including after a role or enabled status is restored. An existing SQLite users table gets an additive auth_epoch column through a serialized transaction at startup; previous cookies without a revision are rejected. This does not revoke an already in-flight request or provide a distributed session system. Use the database backup/update procedure in [DEPLOY.md](DEPLOY.md).

### Schema lifecycle and backup (Phase 6)

See [deployment and recovery learning](PHASE6_DEPLOYMENT_LEARNING.md#4-database-migrations-and-recovery) for migration versions, consistent online snapshots, checksum verification and new-file restoration. Readiness is separate from liveness and from hazard safety; it does not confirm physical actuator state.
