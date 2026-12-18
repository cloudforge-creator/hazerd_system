# Predictive AI Hazard Detection and Prevention System

**BS Software Engineering Final Year Project | NUML Faisalabad Campus**

[![Software CI](https://github.com/cloudforge-creator/hazerd_system/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/cloudforge-creator/hazerd_system/actions/workflows/ci.yml)
![Python 3.10 and 3.12](https://img.shields.io/badge/Python-3.10%20%7C%203.12-blue)
![Scope](https://img.shields.io/badge/Scope-Software%20prototype-orange)

A software-first industrial hazard-monitoring prototype that combines simulated or incoming sensor readings, machine-learning risk estimation, optional camera-based fire detection, early-warning forecasting, local response commands, persistent event records and an authenticated web dashboard.

> **Scope and safety:** The verified deliverable is an academic software prototype and simulator evaluation. Arduino/ESP32 firmware source is provided, but calibrated physical sensors, real relay actuation, in-domain camera/personnel accuracy, live notification delivery and field safety certification are not established. It is not a certified alarm, fire-detection or industrial control system. Do not connect it to production machinery or rely on it for life safety.

## Contents

- [Project overview](#project-overview)
- [Implementation status](#implementation-status)
- [Architecture and workflow](#architecture-and-workflow)
- [Technology stack](#technology-stack)
- [Quick start](#quick-start)
- [Running the system](#running-the-system)
- [Container deployment](#container-deployment)
- [Deterministic simulation and telemetry replay](#deterministic-simulation-and-telemetry-replay)
- [Models and evaluation](#models-and-evaluation)
- [Decision engine and response](#decision-engine-and-response)
- [Web dashboard and APIs](#web-dashboard-and-apis)
- [Database and persistence](#database-and-persistence)
- [Notifications](#notifications)
- [Repository structure](#repository-structure)
- [Testing and CI/CD](#testing-and-cicd)
- [Security and reliability](#security-and-reliability)
- [Known limitations and future work](#known-limitations-and-future-work)
- [Documentation and references](#documentation-and-references)
- [Project team](#project-team)

## Project overview

### Problem statement

Reactive monitoring may identify hazards only after a threshold is exceeded. This project explores how sensor rules, time-series features, machine learning and visual evidence can support earlier warnings and more traceable software decisions for gas leakage, rising temperature and fire.

### Objectives

- Collect, parse and validate gas ADC, temperature, humidity and flame readings through simulation, serial or HTTP ingestion.
- Detect and classify risk into SAFE, WARNING or CRITICAL, with explicit degraded operation when readings are invalid.
- Predict possible critical conditions and provide warning lead time where feasible.
- Fuse rule and available AI scores conservatively; AI does not suppress rule evidence.
- Produce software alarm, notification and latched relay commands, with authorized manual re-arming.
- Record readings, alerts, system events and personnel-zone events for monitoring and analysis.
- Support operator/admin access, camera viewing, optional consent-based face recognition and configurable zones.
- Evaluate the software with repeatable tests and disclose both met and unmet acceptance targets.

## Implementation status

| Module | WBS | Status and evidence |
|---|---|---|
| M1 — data acquisition | 4.0 | Simulator, serial parser, validation and HTTP ingestion implemented; physical calibration pending |
| M2 — algorithms and AI | 5.0 | Synthetic RF state / early-warning artifacts bundled; fire CNN portable weights bundled; NAB LSTM research release bundled; live-device LSTM not bundled |
| M3 — decision and prediction | 6.0 | Rule scoring, weighted available-model ensemble, corroboration guards, hysteresis and early warning implemented |
| M4 — response and alerts | 7.0 | Buzzer/relay commands, latch, local logging and optional asynchronous email, WhatsApp, Telegram and webhook implemented; real delivery/actuation unverified |
| M5 — dashboard and access | 8.0 | Flask dashboard, login/roles, charts, history, settings, alerts, camera, personnel and user administration implemented |
| Integration and storage | 3.4 / 9.x | End-to-end pipeline, SQLite persistence and CSV logging implemented |
| Testing and documentation | 10.0 / 12.0 | Python CI, Uno firmware compile and full simulated C1–C5 run completed; acceptance gaps remain |

**Readiness:** Not yet release-ready as a safety system. See [software release readiness](docs/RELEASE_READINESS.md) for evidence and open acceptance gates.

## Architecture and workflow

```mermaid
flowchart TD
    subgraph Inputs
      S["Simulator: normal / gas leak / overheat / fire"]
      U["Arduino Uno serial"]
      H["ESP32 / HTTP sensor input"]
      CAM["Optional camera / video / images"]
    end
    S --> R["Reading + validation"]
    U --> R
    H --> R
    CAM --> HUB["CameraHub"]
    HUB --> CNN["Fire CNN"]
    HUB --> P["Face detection / tracking / zones"]
    R --> RULE["Physical sensor rules"]
    R --> RF["RF state / early-warning features"]
    R --> TEMP["Device-trained LSTM (optional, not bundled)"]
    RF --> SIG["CombinedSignals"]
    TEMP --> SIG
    CNN --> SIG
    P --> SIG
    RULE --> DEC["DecisionEngine: guarded fusion + trend forecast"]
    SIG --> DEC
    DEC --> RESP["ResponseManager: commands + notification queue"]
    DEC --> DB["SQLite readings / events / alerts"]
    R --> CSV["CSV sensor log"]
    P --> DB
    RESP --> OUT["Simulator / serial / HTTP command transport"]
    RESP --> N["Log / configured notification providers"]
    N --> DB
    DB --> WEB["Flask dashboard and JSON API"]
    DEC --> LIVE["Runner / LiveState"]
    LIVE --> WEB
    HUB --> WEB
```

The actual per-cycle sequence in [src/pipeline.py](src/pipeline.py) is **read → collect optional AI signals → decide → execute response → persist the cycle → log event/alert transitions**. [src/main.py](src/main.py) assembles the components, and [src/runner.py](src/runner.py) runs the background loop in dashboard mode.

See [Architecture and complete source-file guide](docs/ARCHITECTURE.md) for component responsibilities, interactions, model integration and implementation paths.

**Phase 1:** The decision engine takes a validated, immutable policy snapshot per cycle. Typed sensor/model/notification protocols preserve interchangeable adapters, and dashboard settings are validated and atomically persisted before applying live changes. See the [Phase 1 learning and verification guide](docs/PHASE1_ARCHITECTURE_LEARNING.md).

## Technology stack

| Layer | Technology / implementation |
|---|---|
| Core | Python 3.10, NumPy, pandas, pyserial |
| ML | scikit-learn, joblib; Random Forest state classifier and histogram gradient-boosting early-warning classifier |
| Deep learning | TensorFlow/Keras, MobileNetV2 CNN, LSTM research/runtime variants |
| Vision | OpenCV; YuNet face detection, SFace embedding recognition |
| Web | Flask, Jinja templates, HTML/CSS/JavaScript, Waitress (Flask fallback) |
| Storage | SQLite through Python sqlite3; local CSV and JSON |
| Notifications | SMTP (Gmail), Twilio WhatsApp, Telegram Bot API, HTTP webhook |
| Device interfaces | Serial Arduino Uno and HTTP ESP32 firmware source |
| Verification | pytest, GitHub Actions, Arduino CLI, synthetic evaluation suite |

## Quick start

### 1. Clone and install (Windows PowerShell)

```powershell
git clone https://github.com/cloudforge-creator/hazerd_system.git
cd hazerd_system

py -3.10 -m venv venv
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

The core setup supports simulation, dashboard and scikit-learn inference without TensorFlow or a physical device. Use `python -m pip install -r requirements-ml.txt` only if you need deep learning and camera/face modules (larger installation). Use `python -m pip install -r requirements-notifications.txt` for Twilio WhatsApp.

The project includes a guided setup helper at [scripts/setup_windows.ps1](scripts/setup_windows.ps1); it also retrains the synthetic ML models and creates an administrator, so use it intentionally rather than automatically overwriting existing model artifacts.

### 2. First simulation (no real notifications)

```powershell
python -m src.main --sim --scenario normal --no-notify --duration 20
python -m src.main --sim --scenario gas_leak --no-notify --duration 40
python -m src.main --sim --scenario overheat --no-notify --duration 70
python -m src.main --sim --scenario fire --no-notify --duration 30
```

The simulator emits virtual readings at 0.5-second intervals (2 Hz). Commands are recorded in software, not sent to a physical relay. The usual outputs are `data/hazard.db` and `data/logs/sensor_log.csv`.

### 3. Start the dashboard

```powershell
python -m src.users add admin --role admin
python -m src.users add operator1 --role viewer
python -m src.main --sim --scenario gas_leak --dashboard --no-notify
```

Open **http://127.0.0.1:5000** and sign in using the credentials you just created. User creation is a one-time step per database; passwords are entered interactively (at least eight characters). Stop the dashboard with Ctrl+C.

## Running the system

| Use case | Command (from project root, venv active) |
|---|---|
| Rule-only console comparison | `python -m src.main --sim --scenario gas_leak --no-ml --no-notify --duration 70` |
| Dashboard (normal monitoring) | `python -m src.main --sim --scenario normal --dashboard --no-notify` |
| Dashboard with webcam and personnel | `python -m src.main --sim --scenario normal --camera 0 --people --dashboard --no-notify` |
| Dashboard with prerecorded video | `python -m src.main --sim --scenario normal --camera demo_video.mp4 --dashboard --no-notify` (provide your own file) |
| Help / arguments | `python -m src.main --help` |

Optional camera preparation (the included face models may already be present):

```powershell
python -m pip install -r requirements-ml.txt
python scripts/download_face_models.py
python scripts/check_face_setup.py
```

The camera may be specified as an index (e.g. `0`), video path or image directory. A camera must be available for camera/people operation; no sample video is bundled. Face enrollment and zones are explained in [docs/PERSONNEL.md](docs/PERSONNEL.md).

The serial mode (`--port COM3`) and HTTP mode (`--http-ingest --dashboard` with a separate device key) are **hardware-dependent interfaces**, not required for this demo. Follow [deployment notes](docs/DEPLOY.md); do not connect a production load. Console `--duration` controls runtime; the dashboard stays active until stopped. `--no-ml` disables the state/early-warning and live LSTM branch; do not include `--camera` in a strictly rule-only comparison because the camera branch is initialized separately.

## Container deployment

Phase 6 packages the software simulation (rule-only, no live devices/camera or external providers) as prototype version 0.6.0. With Docker Desktop/Compose v2 using Linux containers:

```powershell
docker compose up --build -d --wait
docker compose exec hazard python -m src.users --db /app/data/hazard.db add admin --role admin
```

Open http://127.0.0.1:5000. The service runs unprivileged, binds the host port to loopback, and keeps SQLite, logs and settings in a persistent named volume. Stop with `docker compose stop`; do not delete the volume to update. See the [Phase 6 deployment and learning guide](docs/PHASE6_DEPLOYMENT_LEARNING.md) for package installation, configurable scenarios, operational readiness, secrets, verified backup/restore, release and rollback. Docker execution and image publication have separate acceptance gates; this is not a production safety deployment.

## Deterministic simulation and telemetry replay

Use the dedicated offline replay module for reproducible testing, without connecting hardware, loading live models, sending real notifications, or opening the operator's database. The four scenarios support a fixed seed, virtual clock and optional injected missing sensor fields. A versioned recording captures exact inputs and frozen policy; replay processes them through the actual software pipeline with in-memory commands, notifications and SQLite.

```powershell
python -m src.replay record --scenario gas_leak --seed 2026 --steps 180 --out data/replay/gas_input.json
python -m src.replay run --input data/replay/gas_input.json --out data/replay/gas_run1.json
python -m src.replay run --input data/replay/gas_input.json --out data/replay/gas_run2.json --expect data/replay/gas_run1.json
python -m scripts.verify_replay
```

The tool refuses to overwrite recordings/reports and ignores local `data/replay/` content in Git. Existing chronological sensor CSV logs can be imported with `python -m src.replay from-csv --input data/logs/sensor_log.csv --out data/replay/imported.json`; this captures current policy and rule inputs only, not the historical live model/configuration. For ordinary live simulation, `src.main --sim --seed 2026` sets the noise seed but not the wall-clock epoch.

[Recording JSON Schema](src/telemetry_schema.json) · [Phase 3 learning and verification guide](docs/PHASE3_REPLAY_LEARNING.md) · [Reference matrix](evaluation/replay-reference.json). All eight scenario/mode cases (1,440 frames per pass) matched in the local Python 3.12.16 / NumPy 1.26.4 environment; Phase 4 refreshed report hashes for shutdown-first action ordering. This is software repeatability, not physical hazard validation or ML accuracy.

## Models and evaluation

The system deliberately separates **active runtime components**, **optional device models** and **research-only experiments**.

| Model / study | Artifact(s) and runtime role | Recorded result / limitation |
|---|---|---|
| RF hazard-state classifier + early-warning | [hazard_state.joblib](models/hazard_state.joblib), [early_warning.joblib](models/early_warning.joblib); loaded by [ai_runtime.py](src/ai_runtime.py) | Synthetic state test accuracy 98.49%, macro-F1 0.9173; early-window F1 0.7345; not field accuracy |
| Fire CNN (MobileNetV2) | [fire_cnn_weights.npz](models/fire_cnn_weights.npz) + [metadata](models/fire_cnn_meta.json); optional camera inference | D-Fire held-out 3-class accuracy 84.11%, macro-F1 0.8420; fire-vs-rest F1 0.8810, recall 0.8919 (both below targets) |
| UCI gas-array research | [gas evaluation](models/metrics/uci_gas_eval.json), [training study](models/metrics/gas_uci_training.json) | RF early-to-late batches macro-F1 0.4711; 128-feature gas array is not the single-channel MQ-2 runtime input |
| NAB LSTM research release (v1.0.1-event-based) | [models/temperature_lstm/](models/temperature_lstm/), separate [research inference](src/research_temperature_lstm.py) | Accuracy 95.64%, anomaly F1 0.8711; research-only 5-minute model, not live 0.5-second inference |
| Live temperature LSTM | [temp_anomaly.py](src/temp_anomaly.py) requires device-trained `models/temp_lstm.keras` and `models/temp_lstm_meta.json` | Not in clean checkout; live temperature rules remain active |

Both the RF and HistGradientBoostingClassifier early model use 17 engineered features derived from a rolling 60-reading window (30 seconds). The early model predicts CRITICAL within a 10-second horizon and is debounced. A missing/incompatible state model is reported and rule scoring remains available.

Fire CNN details: 224×224 inputs, none/smoke/fire classes; 14,939 train / 3,385 validation / 3,203 test images. Fire-versus-rest threshold 0.38; test precision 0.8704 and ROC-AUC 0.9737. The full `models/fire_cnn.keras` may exist locally but is **not tracked on main**. The checked-in NPZ + JSON can reconstruct the inference architecture independently; the loader also supports a compatible local Keras model. TensorFlow 2.18 runtime vs 2.21 training is recorded in the package.

The research temperature LSTM uses 50 historical readings and MinMax-scaled absolute next-value prediction error (threshold 0.0506867678, not °C). Its final test contains 3,463 readings, 567 inside one complete held-out anomaly window: precision 0.8444, recall 0.8995, F1 0.8711 and ROC-AUC 0.9551. Saved and reproduced metrics match in the committed [reproduction report](models/temperature_lstm/reproduction_report.json). Threshold calibration overlaps training history; do not confuse this release with the earlier NAB baseline experiment or with valid 0.5-second sensor inference.

### Reproduce / retrain intentionally

```powershell
python -m ml.train_ml --runs 700 --seed 42
python scripts/get_datasets.py --links
python -m src.research_temperature_lstm
```

The final command is a structural smoke test with synthetic example values and requires the optional ML dependencies. The saved research metrics can be reproduced using [scripts/verify_temperature_lstm.py](scripts/verify_temperature_lstm.py) after placing the NAB CSV at its documented path (currently a Downloads filename in the script). It is not a retraining command. Raw datasets are not bundled.

See [datasets, model training and artifacts](docs/DATASETS_AND_TRAINING.md), [CNN training notebook](notebooks/Fire_CNN_Training_Colab.ipynb), [CNN metrics](models/metrics/cnn_metrics.json), [synthetic ML metrics](models/metrics/ml_metrics.json) and [LSTM release notes](models/temperature_lstm/README.txt).

## Decision engine and response

All numbers below are **software defaults** in [src/config.py](src/config.py), not calibrated deployment limits. Valid dashboard overrides can change some values.

| Setting | Default |
|---|---|
| Sampling interval | 0.5 s |
| WARNING / CRITICAL score | 0.40 / 0.70 |
| Gas rule (raw ADC, not ppm) | 300–600 score ramp; 3 consecutive critical candidates before gas can independently trigger shutdown |
| Temperature rule | 40–70 °C score ramp; temperature-rate score reaches 1 at 2 °C/s |
| Flame | Valid signal 1 overrides to CRITICAL |
| CNN corroborated override | Fire probability ≥ 0.80 plus corroborating independent sensor evidence |
| Ensemble weights | CNN 0.50, RF 0.25, LSTM 0.25; renormalized across available outputs |
| Corroboration floor / bonus | 0.30 / 0.15 |
| Early-warning trend | 10 s history and 10 s forecast; two consecutive candidate cycles |
| De-escalation / fault warning | 6 calm cycles / 6 consecutive faulty cycles |
| Notification cooldown | 30 s normal, 15 s emergency |

The engine combines a physical rule floor, capped AI evidence and an agreement bonus. CNN-only and ML-state-only evidence cannot independently reach CRITICAL. The ensemble score is capped below CRITICAL unless a physical rule independently reaches CRITICAL; the overall fusion can still escalate on combined eligible sensor evidence. A corroborated CNN fire-probability override is separate. The [decision-engine explanation](docs/ARCHITECTURE.md#decision-logic) describes the actual calculation, including guards and exceptions.

| Condition | Software action |
|---|---|
| SAFE | Normal monitoring; clear buzzer when safe without early warning; do not automatically re-arm a latched relay |
| Early warning / WARNING / persistent sensor fault | Alert/event logging and notification request, subject to deduplication/cooldown |
| CRITICAL | Latch and attempt shutdown first, then buzzer and notification; retry pending shutdown even after risk clears |
| Person detected in flagged hazard zone while non-SAFE | Additional cooldown-limited emergency notification; occupancy itself does not change hazard level |
| Authorized re-arm | Manual admin action after a fresh completed SAFE cycle with no sensor fault/early warning and an accepted shutdown command |

Response labels and logs represent software state or commands; they are not a physical actuator acknowledgement.

## Web dashboard and APIs

The dashboard includes a live risk overview, sensor/history charts, alert acknowledgment, logs, validated settings, system health, camera stream, personnel enrollment/zone management and user administration.

| Role | Access |
|---|---|
| Viewer | Monitor status, alerts, logs, read settings, camera and personnel pages |
| Admin | Viewer operations plus alert acknowledgment, threshold edits, reset, user management, zone/personnel administration and notification tests |

| Version 1 endpoint (preferred for new clients) | Legacy route (still supported) | Purpose |
|---|---|---|
| `GET /api/v1/status` | `GET /api/status` | Live decision, reading, AI status, software relay/buzzer and runner health |
| `GET /api/v1/history?n=120` | `GET /api/history?n=120` | Recent sensor readings |
| `GET /api/v1/alerts?active=1` | `GET /api/alerts?active=1` | Active alerts; omit filter for recent alerts |
| `GET /api/v1/people` | `GET /api/people` | Personnel/camera status |
| `GET /api/v1/health` | `GET /healthz` | Runner health; HTTP 200 or 503 |
| `GET /api/v1/readiness` | `GET /readyz` | Fresh valid cycle and current usable DB; HTTP 200 or 503 |
| `POST /api/v1/ingest` | `POST /api/ingest` | Device readings authenticated with bearer key (enabled HTTP mode only) |
| `GET /api/v1/openapi.json` | — | Public static OpenAPI 3.1 contract, no runtime or secret data |
| — | `GET /camera/stream` | MJPEG video (when enabled); signed-in browser session |

Both versions share the same view functions in [dashboard/api.py](src/dashboard/api.py). Browser JSON endpoints use an authenticated session, health, readiness and the static specification are public locally, and ingestion requires its own device key. Existing dashboard and ESP32 clients retain their original URLs; administration and control remain CSRF-protected browser actions. Version 1 responses identify the major version with `X-API-Version: 1`.

Open the [OpenAPI contract](src/dashboard/openapi.json) or, with a local dashboard running, visit `http://127.0.0.1:5000/api/v1/openapi.json`; test using `python -m pytest -q tests/test_api_v1.py`. See the [Phase 2 learning guide](docs/PHASE2_API_LEARNING.md) and [API and database reference](docs/API_AND_DATABASE.md) for endpoint behavior, authentication, contract tests and SQLite schema. Dashboard screenshots are not included because no fresh browser/camera run has been captured; use an actual local demo rather than fabricated images.

## Database and persistence

Default database: `data/hazard.db` (automatically created); schema migrations are defined in [src/migrations.py](src/migrations.py) and invoked by [src/storage.py](src/storage.py). Current schema version: 2. Earlier unversioned databases are upgraded transactionally; unsupported newer versions are refused. Use the [online backup and restore procedure](docs/PHASE6_DEPLOYMENT_LEARNING.md#4-database-migrations-and-recovery) before updating.

| Table | Responsibility |
|---|---|
| `sensor_readings` | Each input cycle, validity faults, level and scores |
| `hazard_events` | Level/early-warning transitions, reasons, intended actions |
| `alerts` | Alert text, level and acknowledgment status |
| `system_events` | Startup, shutdown, configuration/authentication, delivery diagnostics and errors |
| `personnel` | Consenting person registration, designation, disable status |
| `face_embeddings` | Numeric face templates (BLOB), application-managed person reference |
| `personnel_events` | Tracking/identification and zone-related event log |
| `users` | Unique usernames, password hashes, roles and disable status |

```mermaid
erDiagram
    PERSONNEL ||--o{ FACE_EMBEDDINGS : "person_id (logical)"
    PERSONNEL o|--o{ PERSONNEL_EVENTS : "optional person_id (logical)"
```

These are application-managed references, not declared SQLite foreign-key constraints. Sensor readings, hazard events, alerts and system events are separate timestamped logs, not relational joins. The [full schema and storage guide](docs/API_AND_DATABASE.md#database-schema) contains all columns, relationships, safe local inspection and backup guidance.

## Notifications

Local logging always exists; configured providers are optional. The asynchronous notifier supports Gmail SMTP, WhatsApp through Twilio, Telegram and webhook. WARNING/test messages route to admin recipients; CRITICAL/emergency route to admin and user recipients. Simulation commands above disable provider sending with `--no-notify`.

| Mode | Example to copy | Local configuration |
|---|---|---|
| Gmail only | [notifications.gmail.example.json](data/notifications.gmail.example.json) | `data/notifications.gmail.json` |
| WhatsApp only | [notifications.whatsapp.example.json](data/notifications.whatsapp.example.json) | `data/notifications.whatsapp.json` |
| Both | [notifications.both.example.json](data/notifications.both.example.json) | `data/notifications.both.json` |
| General channels | [notifications.example.json](data/notifications.example.json) | `data/notifications.json` |

```powershell
Copy-Item data/notifications.gmail.example.json data/notifications.gmail.json
# Edit sender and consenting recipient addresses; set HAZARD_SMTP_USER and HAZARD_SMTP_PASS.
python -c "from src.notifiers import load_notifiers; n,s=load_notifiers('data/notifications.gmail.json'); print(s)"
```

Use explicit `--notify-config data/notifications.gmail.json` (or WhatsApp/both filename) when intentionally enabling a channel. Read [step-by-step notification setup and troubleshooting](docs/NOTIFICATIONS.md) before sending a clearly labeled test. Never commit credentials or real recipient files. Provider acceptance, queue success or a software test does not establish delivery to a recipient or physical safety response.

## Repository structure

```text
hazerd_system/
├── src/                     Runtime Python application
│   ├── dashboard/           Flask routes, templates, CSS and JavaScript
│   ├── personnel/           Face recognition, tracking, zones and registry
│   ├── main.py              CLI and component assembly
│   ├── pipeline.py          HazardSystem orchestration
│   ├── decision_engine.py   Scoring, fusion, prediction and action plan
│   ├── migrations.py        Transactional SQLite schema migrations
│   ├── db_admin.py           Verified backup and new-file restore
│   ├── deployment.py        Simulation-only package entry point
│   ├── storage.py           SQLite persistence
│   └── ...                  Sensor, AI, response and configuration modules
├── arduino/                 Uno serial and ESP32 HTTP sketches
├── data/                    Example configs, NAB labels; local logs/database
├── ml/                      Training, features and research evaluation scripts
├── models/                  Bundled RF, CNN NPZ, face and research LSTM artifacts
├── notebooks/               Colab CNN training
├── scripts/                 Setup, model downloads and verification utilities
├── evaluation/              C1–C5 runner and measured reports
├── tests/                   Unit/integration/regression tests
├── docs/                    Technical documentation and release gates
├── .github/workflows/ci.yml  Automated checks
└── requirements*.txt        Core and optional dependency groups
```

The [source-file reference](docs/ARCHITECTURE.md#source-file-reference) maps individual Python, firmware, ML, script and test files to their responsibilities.

## Testing and CI/CD

```powershell
python -m pip install -r requirements-test.txt
python -m compileall -q src ml tests scripts
python -m pytest -q --junitxml=test-results/core.xml --cov=src --cov-branch --cov-report=term --cov-fail-under=75
python -m scripts.check_test_report test-results/core.xml
python -m evaluation.run_all --quick
python -m evaluation.run_all --seed 2026
```

The default pytest selection runs all core tests (including slower synthetic training/evaluation) and explicitly deselects the separate TensorFlow and browser tiers. CI runs those tiers in dedicated mandatory jobs; it fails on missing/empty reports, failed cases, or skipped cases. The core jobs use Python 3.10 and 3.12 and a 75% initial statement/branch coverage floor. See [Phase 5 testing and security learning](docs/PHASE5_TESTING_LEARNING.md) for dependency profiles, browser setup, coverage scope and local verification limitations.

A full evaluation may take significant time. It writes `evaluation/results/REPORT.md` and `results.json` by default. Quick runs are smoke evidence, not full acceptance. The committed, dated [full report](evaluation/ci-results/REPORT.md) and [machine-readable results](evaluation/ci-results/results.json) are the **12 November 2026 local snapshot** (400 synthetic scenario runs per configuration, seed 2026). Results below are from that snapshot, not newly measured here.

| Criterion / target | Rule only | Rule + ML | Rule + ML verdict |
|---|---:|---:|---|
| C1 macro-F1 ≥ 0.90 | 0.9125 | 0.9161 | PASS |
| C1 CRITICAL recall ≥ 0.95 | 0.9861 | 0.9861 | PASS |
| C1 clean-run false CRITICAL ≤ 0.05 | 0.0147 | 0.0147 | PASS |
| C2 early detection ≥ 0.90 | 0.8110 | 0.9764 | PASS |
| C2 clean-run false alarms ≤ 0.10 | 0.0916 | 0.1612 | **FAIL** |
| C3 full-cycle p99 ≤ 500 ms | 18.605 ms | 53.433 ms | PASS |
| C4 command within 5 s ≥ 0.95 | 0.9921 | 0.9921 | PASS |
| C4 clean-run false shutdown ≤ 0.05 | 0.0147 | 0.0147 | PASS overall |

C5 rule-plus-ML evaluation: accelerated one-hour soak projected Python heap growth 1.02 MB/day (target ≤ 10), zero soak errors, dashboard p95 91.479 ms under 10 simulated concurrent clients (target ≤ 250), zero HTTP errors and zero stress exceptions. These machine-specific indicators are not physical capacity or long-term production guarantees. C4 includes 4 false shutdown commands among 11 clean gas-leak runs even though the overall clean-run rate passed. C1/C2/C4 labels are synthetic and threshold-dependent; C4 counts software commands.

### Phase 5 local verification

On Python 3.12.16, 349 selected core cases and five CPU TensorFlow integration
cases passed (354 unique tests, zero failures/skips in the final local runs).
Combined application coverage: 80.22%. Seven slower cases and two Chromium
browser cases were not locally executed; the browser download failed. Hosted
Python 3.10 and browser checks remain separate. See [test evidence](evaluation/software-test-evidence.json).

### Phase 6 local verification

Python 3.12.16: **375 selected core cases passed**, zero failures/skips,
81.22% combined statement/branch coverage (75% floor). In a fresh hash-locked
wheel installation outside the source checkout, localhost login/readiness,
online backup and checksum-verified restoration, and two graceful restarts
were verified. All eight deterministic replay cases matched the previous
reference. Docker was not available locally; hosted Phase 6 CI subsequently passed (see below), and no release tag was issued. Fourteen
slow, deep learning and browser tests were deselected in this local core run.
See [deployment evidence](evaluation/deployment-evidence.json).

### Phase 7 assurance and current hosted verification

The [generated requirements traceability matrix](docs/assurance/TRACEABILITY.md)
tracks 41 requirements (30 test-linked software, two evaluation target
failures, nine open). The [bounded software checker](scripts/verify_safety_bounds.py)
examines 8,192 length-four relay-command traces (32,768 transitions) and
128 fixed-benign AI-only cases, with no discovered counterexamples in those
domains. This is finite-domain evidence, not formal proof over all inputs
or physical state. Local Python 3.12: 386 selected core cases, zero
failures/skips, 81.20% combined coverage. Fourteen slow/deep-learning/browser
cases were deselected. See [Phase 7 evidence](evaluation/assurance-evidence.json).

[Phase 5 hosted CI](https://github.com/cloudforge-creator/hazerd_system/actions/runs/50272878327)
passed 356 core cases on each Python version, two browser and five
CPU TensorFlow cases, Uno source compilation and PR smoke evaluation.
[Phase 6 hosted CI](https://github.com/cloudforge-creator/hazerd_system/actions/runs/50278057035)
passed 382 core cases on each version (81.69% coverage), the same separate
browser/CPU TensorFlow tiers, Uno compile, container deployment/recovery
and PR smoke. Quality-gate logs report zero failures/errors/skips in each test
tier. Both phases were merged into main; these are previous-phase hosted
results, not Phase 7 hosted results or new C1–C5 acceptance metrics.
[Verified hosted evidence](evaluation/hosted-phase5-6-evidence.json).

### Verified CI history

- [13 Dec 2026, workflow run 49145145422](https://github.com/cloudforge-creator/hazerd_system/actions/runs/49145145422) on `1a2968b`: **118 passed, 3 skipped** (core CI Python log); Uno firmware compilation passed; deterministic ML training and **full** C1–C5 execution passed as CI jobs, and the report artifact was uploaded. A successful execution does not mean all threshold criteria passed. December numerical metrics are not asserted without examining the report artifact.
- Historical local run (13 Nov 2026): 170 tests reported passed in the project environment, not a new measurement or the hosted core-environment count. Earlier [PR CI run 43183400240](https://github.com/cloudforge-creator/hazerd_system/actions/runs/43183400240) ran quick evaluation only.
- [Software CI workflow](.github/workflows/ci.yml): on main pushes, pull requests and manual dispatch; core Python compile/test on 3.10 and 3.12, Chromium workflow testing, CPU TensorFlow integration, strict JUnit/coverage quality gates, Arduino Uno AVR compilation and deterministic ML training; PR quick evaluation, push/manual full evaluation; artifacts uploaded. ESP32 board behavior, real camera performance, provider delivery and physical relay behavior still require separate validation.

## Security and reliability

- Password hashing, no default account, viewer/admin role checks against current account state, opaque session revision invalidated on account changes, CSRF validation for browser POSTs, login lockout (5 failures / 60 s), HttpOnly/SameSite cookies and security headers.
- Default dashboard bind is localhost over plain HTTP. Nonlocal exposure requires appropriate authentication, TLS/reverse-proxy/VPN configuration and review. Do not expose a prototype directly to the Internet.
- Invalid, non-finite, missing and out-of-range sensor data becomes explicit faults; serial mode never silently switches to simulation. Valid remaining fields can still contribute evidence.
- Guarded model fusion, debounced gas threshold, hysteresis, latched shutdown and authorized re-arm are software behaviors, not proof of field safety.
- Serial/HTTP modes start disarmed. The serial host renews HEARTBEAT only after a timely valid decision/response/persistence cycle while enabled, or during explicit eligible re-arm. Uno source has a 2.5-second watchdog and off-at-boot logic; no physical operation is verified. HTTP rejects stale queued readings and expires pending enable commands; stale monitoring or faulty ingress inhibits enable.
- Dashboard runner attempts shutdown on the first monitoring exception or startup failure; after 20 consecutive exceptions it stops monitoring. It reports stalled cycles via `/healthz` (503). Shutdown intent and adapter acceptance are separate, and physical state is always unverified. See [Phase 4 software fault recovery](docs/PHASE4_SAFETY_LEARNING.md).
- SQLite operations are locked across threads; dashboard runner retains the newest 2,419,200-reading window (about 14 days at 2 Hz). Alerts and other logs remain; CSV retention is separate.
- Notifications are bounded, asynchronous, retried and drained on normal shutdown where possible. Drops, duplicates, partial provider failures and shutdown timeouts remain possible.
- Face templates are sensitive biometric data. Obtain consent; store only what is required and protect database, backups, footage and recipient data. No liveness or production occupancy guarantee.
- Secrets belong in environment variables or protected local files. Review [.gitignore](.gitignore) before committing, especially custom zones, face photos, backups and other local files not necessarily ignored.

## Known limitations and future work

- C2 acceptance is blocked: rule-only misses early-detection target; rule-plus-ML misses false-alarm target.
- CNN fire metrics are below project targets (F1 ≥ 0.90, recall ≥ 0.92); representative camera validation is pending.
- UCI drift results do not prove MQ-2 deployment accuracy; collect calibrated and representative data before training a deployable gas model.
- NAB LSTM uses five-minute telemetry, not 0.5-second sensor readings; a separate device-trained, baseline-validated model is needed for live enablement.
- Small synthetic clean gas-leak subset contains false shutdowns; investigate before declaring readiness.
- Physical sensor calibration, power-loss/relay behavior, ESP32, firmware acknowledgment, real notification delivery and personnel recognition accuracy remain unverified.
- Improve provider-specific delivery observability, runtime recovery, dependency reproducibility and privacy hardening; evaluate them with appropriate tests.
- Field qualification, validated safe operating procedures and a versioned release are future work, not part of the current software verification.

See the [release readiness checklist](docs/RELEASE_READINESS.md) for detail.

## Documentation and references

| Guide | Contents |
|---|---|
| [Architecture](docs/ARCHITECTURE.md) | Flow, component responsibilities, scoring and source-file map |
| [Phase 1 architecture learning guide](docs/PHASE1_ARCHITECTURE_LEARNING.md) | Typed policy snapshots, adapters, dependency injection and regression evidence |
| [Phase 2 API learning guide](docs/PHASE2_API_LEARNING.md) | Versioned routing, authentication, OpenAPI schemas and contract tests |
| [Phase 3 replay learning guide](docs/PHASE3_REPLAY_LEARNING.md) | Seeded telemetry, virtual clock, frozen policy, offline replay and verification |
| [Phase 4 fault recovery learning guide](docs/PHASE4_SAFETY_LEARNING.md) | Shutdown prioritization, stale-input guard, startup/manual reset, heartbeat and fault injection |
| [Phase 5 testing learning guide](docs/PHASE5_TESTING_LEARNING.md) | Multi-version CI, coverage, generated properties, browser automation, current-state authorization |
| [API and database](docs/API_AND_DATABASE.md) | All routes, request/response contract, SQLite schema and retention |
| [Deployment](docs/DEPLOY.md) | Modes, local setup, access and backups |
| [Notifications](docs/NOTIFICATIONS.md) | Gmail, WhatsApp, both channels and independent tests |
| [Datasets and training](docs/DATASETS_AND_TRAINING.md) | Sources, artifacts, metrics and reproduction commands |
| [Personnel](docs/PERSONNEL.md) | Camera, enrollment, privacy, zones and accuracy |
| [Webcam validation](docs/WEBCAM_VALIDATION.md) | Camera-specific evaluation plan |
| [Phase 6 deployment learning guide](docs/PHASE6_DEPLOYMENT_LEARNING.md) | Packaging, Docker, migration, readiness, backup/restore and release lifecycle |
| [Phase 7 assurance learning guide](docs/PHASE7_ASSURANCE_LEARNING.md) | Traceability, bounded checks, deployment topology and evidence qualification |
| [Requirements traceability](docs/assurance/TRACEABILITY.md) | Machine-readable requirement IDs, implementation, tests, evidence and open gates |
| [Safety argument / failure modes](docs/assurance/SAFETY_CASE.md) | Command-state boundaries, preliminary risks and calibration record |
| [Dataset and model cards](docs/assurance/DATASET_MODEL_CARDS.md) | Artifact identity, provenance limitations, experiment splits and acceptance |
| [Maintenance and incident response](docs/assurance/OPERATIONS.md) | Suggested roles, triage, evidence preservation, recovery and review |
| [Release readiness](docs/RELEASE_READINESS.md) | Evidence, acceptance gates and limitations |
| [Hardware planning](docs/HARDWARE.md) | Future low-voltage supervised prototype planning, not proof of implementation |

Dataset references: [UCI Gas Sensor Array Drift](https://archive.ics.uci.edu/dataset/224/gas+sensor+array+drift+dataset), [Numenta Anomaly Benchmark (NAB)](https://github.com/numenta/NAB), [D-Fire Dataset](https://github.com/gaiasd/DFireDataset), [OpenCV Zoo](https://github.com/opencv/opencv_zoo). Dataset and pretrained model licenses/terms apply independently. No reuse license is asserted for this repository without the maintainers' approval.

## Project team

**Predictive AI Hazard Detection and Prevention System**

- Muhammad Ahad
- Muhammad Wajdan
- Muqaddar Hayat

**Supervisor:** Hamid Nawaz Sial  
**Program:** BS Software Engineering, NUML Faisalabad Campus

This README documents the software-only project; it does not certify that outstanding acceptance or physical validation requirements have been met.
