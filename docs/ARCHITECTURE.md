# Architecture and source-file reference

[Back to README](../README.md) · [API and database](API_AND_DATABASE.md) · [Release readiness](RELEASE_READINESS.md)

This guide describes the checked-in Python and firmware source, not a physical deployment. The simulator is the verified input for the software baseline. Model/driver absence and limitations must be visible in status and logs.

## Component architecture

```mermaid
flowchart LR
    subgraph IO["Acquisition"]
      SIM["SimulatedSensorReader"]
      SER["SerialSensorReader"]
      HTTP["QueueSensorReader"]
      FRAME["FrameSource / CameraHub"]
    end
    subgraph Core["HazardSystem"]
      READ["Validated Reading"]
      FEATURE["FeatureBuffer / MLSignals"]
      LSTM["TempAnomaly (optional device model)"]
      CNN["FireCNN / FireSignals"]
      PEOPLE["PersonnelMonitor"]
      MERGE["CombinedSignals"]
      DEC["DecisionEngine / RiskForecaster"]
      RESP["ResponseManager"]
    end
    SIM --> READ
    SER --> READ
    HTTP --> READ
    READ --> DEC
    READ --> FEATURE
    READ --> LSTM
    FRAME --> CNN
    FRAME --> PEOPLE
    FEATURE --> MERGE
    LSTM --> MERGE
    CNN --> MERGE
    PEOPLE --> MERGE
    MERGE --> DEC
    DEC --> RESP
    DEC --> DB["Storage: SQLite"]
    PEOPLE --> DB
    RESP --> CMD["Reader.send: software command"]
    RESP --> Q["AsyncNotifier / router"]
    Q --> DB
    DEC --> LIVE["Runner / LiveState"]
    LIVE --> FLASK["Flask / Waitress"]
    DB --> FLASK
    FRAME --> FLASK
```

The dashboard revalidates account permissions and session revision on each protected request. Admin actions can update tunable configuration, acknowledge an alert or request a re-arm; they do not bypass the fresh completed SAFE cycle, latch, fault and transport guards. The camera hub shares a single frame source rather than opening one per viewer. Database access is through `Storage`, including from users/personnel stores. The console path does not create a Flask server.

## Versioned API architecture

```mermaid
flowchart LR
  B["Browser / external reader"] --> V["/api/v1/..."]
  B --> L["Legacy /api/..."]
  D["Device client"] --> I["/api/v1/ingest or /api/ingest"]
  V --> A["Shared views in dashboard/api.py"]
  L --> A
  I --> A
  A --> S["Session auth for readers"]
  A --> K["Bearer key and bounded JSON for devices"]
  S --> STATE["LiveState / Storage / camera and personnel status"]
  K --> Q["QueueSensorReader and canonical validation"]
  A --> SPEC["Static OpenAPI JSON / public runner health"]
```

Legacy and versioned paths are registered to the same handlers, rather than duplicating decision/data access or security logic. Version 1 does not create a new remote reset or configuration API. See [Phase 2 API learning](PHASE2_API_LEARNING.md) for contract testing and compatibility boundaries.

## Bootstrap and per-cycle sequence

```mermaid
sequenceDiagram
    participant M as main / Runner
    participant R as Reader
    participant A as Optional Signals
    participant D as DecisionEngine
    participant X as ResponseManager
    participant S as Storage
    M->>X: arm at startup (software command)
    M->>S: log start
    loop Monitoring cycle
      M->>R: read()
      R-->>M: Reading and faults
      M->>A: obtain signals if enabled
      A-->>M: Signals (optional values)
      M->>D: decide(reading, signals)
      D-->>M: Decision, reasons and actions
      M->>X: execute(decision)
      X->>R: command if required
      X-->>M: actions issued
      M->>S: log_cycle()
      opt Level transition or early-warning rise
        M->>S: log_event()
      end
      opt Escalation or early-warning rise
        M->>S: add_alert()
      end
      M->>M: append CSV; update LiveState in dashboard mode
    end
    M->>M: stop camera/personnel; try to drain notification queue
    M->>R: close()
```

The ordering is based on `HazardSystem.step()` in [pipeline.py](../src/pipeline.py) and [main.py](../src/main.py). Dashboard LiveState is updated before the runner's CSV callback; actual commands may be simulated, queued for HTTP polling or serial writes. Start-up arm is part of the prototype's response design, so do not attach a real load to an unsupervised run.

## Acquisition and data contracts

| Source | Input | Behavior |
|---|---|---|
| Simulator | `--sim --scenario normal` (also gas_leak, overheat, fire) | Seeded virtual profiles with noise; recorded commands, no physical control |
| Serial | `--port COM3` (or auto-select first port when no simulator/HTTP mode) | 9600 baud; parses newline-delimited `GAS:180,TEMP:27.0,HUM:55,FLAME:0`; blank read becomes link fault; no silent simulation fallback |
| HTTP | `--http-ingest --dashboard` + `HAZARD_DEVICE_KEY` | Bearer-protected JSON device route, bounded queue, timeout fault; software commands returned on device polls |
| Camera | `--camera 0`, video path or image directory | OpenCV capture, optional CNN/face providers; video/image demos loop; unavailable frames don't mean "no fire" |

Canonical `Reading` fields: timestamp (Unix seconds), `gas_raw` (integer 0–1023 ADC), `temperature` (°C, -10–80), `humidity` (% RH, 0–100), `flame` (0/1), `source` and `faults`. Non-finite/missing fields become faults; fractional integer fields are rejected. Values outside these software ranges are faults, not a calibration standard. Humidity is an ML feature, not a standalone hazard rule.

`Signals` carries `gas_risk`, `temp_anomaly`, `fire_prob`, `ml_hazard`, `ml_early_prob`, `ml_early_alarm` and `people_in_hazard`; model fields may be `None`. Combined providers select maximum available numeric values, OR the early-alarm flag and merge person labels. The decision engine returns `Decision`: timestamp, level, fused/sub-scores, predicted score/level, early warning, degraded flag, reasons, actions, ML score. `LiveState` adds uptime, step/error count, runner status and executed commands.

## Offline telemetry and replay

```mermaid
flowchart LR
  A["Seeded scenario or raw CSV"] --> T["Versioned telemetry + frozen policy"]
  T --> V["Schema / semantic validation"]
  V --> RR["ReplayReader + virtual clock"]
  RR --> H["Actual HazardSystem"]
  H --> CM["In-memory commands and notification intents"]
  H --> DB2["In-memory SQLite"]
  CM --> REPORT["Canonical replay report"]
  DB2 --> REPORT
```

The offline tool captures exact ordered frame values and signals, not merely a scenario label. It injects the recorded DecisionSettings and response cooldowns, uses the same decision/response/persistence code as monitoring, and isolates all outputs from live hardware and external services. Read [the Phase 3 learning guide](PHASE3_REPLAY_LEARNING.md) for schema, file bounds and comparison commands.

## Decision logic

[config.py](../src/config.py) supplies defaults, some of which are editable through [runtime_config.py](../src/runtime_config.py). These are prototype numerical settings, not validated exposure/safety limits. `DecisionSettings.capture()` copies all decision-policy values and named model weights into one immutable, validated snapshot under the runtime configuration lock. A default engine gets a fresh snapshot per decision; an explicitly injected policy stays fixed. The dashboard uses a validated, locked update and atomic file replacement before applying edits. See [Phase 1 architecture and learning](PHASE1_ARCHITECTURE_LEARNING.md) for implementation details and regression evidence.

1. **Gas rule:** clip `(gas_raw - 300) / (600 - 300)` to [0,1]. A gas score at or above the CRITICAL threshold must persist for three cycles to independently trigger shutdown; pending candidates are capped in fusion and excluded as high gas CNN corroboration.
2. **Temperature rule:** maximum of the clipped absolute ramp `(temperature - 40) / (70 - 40)` and clipped positive rate divided by 2 °C/s. The slope fit uses recent temperatures within a 10-second window, with minimum points/time before estimating rise.
3. **Optional AI:** fire probability, RF expected severity and device LSTM anomaly score are inputs to a weighted average. For available model values `x_i`, `M = sum(w_i*x_i)/sum(w_i)`; weights CNN 0.50, RF 0.25, LSTM 0.25. RF state severity uses class scores 0, 0.55 and 0.85. The standalone `gas_risk` slot is a fallback when `ml_hazard` is absent. Missing outputs are omitted, not zero-filled. The ensemble is capped below CRITICAL unless a physical rule independently reaches CRITICAL.
4. **Guarded fusion:** take the maximum usable gas, temperature, corroborated fire and capped ML score; add the corroboration bonus (0.15 per additional active eligible signal) using the 0.30 threshold, then clip to [0,1]. Uncorroborated camera evidence is excluded from the bonus calculation and separately contributes no more than min(0.69, CRITICAL threshold minus 0.01). The ML score does not count as a separate corroborating signal because it reuses sensor inputs.
5. **Overrides:** a usable flame signal of 1 sets fused score to 1. A CNN fire probability ≥ 0.80 can set score to 1 only if usable independent gas/temperature/flame evidence corroborates it; the corroboration floor is max(fixed CNN floor, ordinary floor).
6. **Levels:** SAFE below 0.40, WARNING at least 0.40 and below 0.70, CRITICAL at least 0.70. Escalation follows the raw level immediately after guards; lowering requires six calm cycles. Six consecutive faulty readings raise at least a WARNING while usable fields still contribute.
7. **Prediction:** `RiskForecaster` fits recent fused scores over 10 seconds and projects 10 seconds ahead. Trend requires two consecutive candidates with slope ≥ 0.01 and predicted CRITICAL; the separate ML early alarm is also debounced. Early warning is suppressed once already CRITICAL.
8. **Occupancy:** persons in a hazard zone add an emergency notification action while the current level is WARNING or CRITICAL; they do not determine the risk level.

```mermaid
flowchart TD
    A["Validated fields and optional model outputs"] --> B["Physical gas / temperature rule scores"]
    A --> C["Weighted AI score"]
    B --> D["Persistence, corroboration and AI caps"]
    C --> D
    D --> E["Fusion + overrides"]
    E --> F{"Risk level"}
    F -->|SAFE| S["Monitor / retain prior relay latch"]
    F -->|WARNING| W["Alert / notify subject to cooldown"]
    F -->|CRITICAL| X["Alert / buzzer / notify / shutdown command"]
    E --> P["Trend / ML early warning"]
    P -->|early-warning action| W
    W --> O["Persist and update dashboard"]
    S --> O
    X --> O
```

For exact edge behavior and test assertions, read [decision_engine.py](../src/decision_engine.py) and [test_decision_engine.py](../tests/test_decision_engine.py). A model output is not an independent physical safety channel.

## Model integration and artifact boundaries

| Component | Runtime assembly | Artifact / behavior |
|---|---|---|
| `MLSignals` | Created by main unless `--no-ml` | Loads `hazard_state.joblib` + `early_warning.joblib`; feature names must match. 60 valid samples warm-up, invalid reading clears buffer. Missing/incompatible artifacts result in explicit rule-only status. |
| `FireCNN/FireSignals` | Created when `--camera` is selected | Uses metadata with local Keras or bundled NPZ weights; BGR → RGB, resize, 224×224, model scaling internally; fire probability averaged over up to 3 frames. |
| `TempAnomaly` | Created unless `--no-ml` | Root-level device-trained `temp_lstm.keras` and metadata required; checks metadata source/device interval. Those files are absent from current main. |
| `ResearchTemperatureLSTM` | Independent research module, not wired into main | Nested released Keras + compatibility copy + MinMaxScaler + metadata at 5-minute intervals. See [model release](../models/temperature_lstm/README.txt). |
| `PersonnelMonitor` | Only when camera and `--people` are enabled and face models are present | YuNet/SFace; multi-frame identity tracking, normalized embeddings and configurable zones. No liveness or verified occupancy safety claim. |

The UCI 128-feature gas-array experiments are research and are not the live RF state classifier. The separate synthetic early model is a histogram gradient-boosting classifier. `--no-ml` disables MLSignals and TempAnomaly, not the separately selected camera branch. To compare a strictly rule-only console/demo omit camera and people.

## Source-file reference

### Runtime

| File | Responsibility |
|---|---|
| [main.py](../src/main.py) | CLI, select reader, assemble providers, responders/storage, dashboard or console loop, CSV and cleanup |
| [config.py](../src/config.py) | Typed defaults and compatibility settings: interval, thresholds, paths, weights, cooldowns, vision options |
| [settings.py](../src/settings.py) | Validated immutable decision policy and model weights; shared snapshot/update lock |
| [contracts.py](../src/contracts.py) | Structural SensorReader, SignalProvider, CommandSink and Notifier protocols |
| [runtime_config.py](../src/runtime_config.py) | Strict field parsing, cross-field validation, atomic persistence and locked live update |
| [sensor_reader.py](../src/sensor_reader.py) | Canonical Reading, finite/integer/range validation, serial parsing/I/O and heartbeats |
| [simulator.py](../src/simulator.py) | Four seeded demo profiles, optional fixed virtual epoch and simulated command history |
| [telemetry.py](../src/telemetry.py) | Offline v1 recording, validation, CSV import and canonical hashing |
| [telemetry_schema.json](../src/telemetry_schema.json) | Machine-readable recording schema |
| [replay.py](../src/replay.py) | Offline reader/clock, isolated software command and notification intents, actual pipeline and in-memory SQLite report |
| [ingest.py](../src/ingest.py) | HTTP reading queue, timeout faults, outbound command buffer |
| [features.py](../src/features.py) | Shared rolling buffer and 17 training/runtime features |
| [ai_runtime.py](../src/ai_runtime.py) | Load trained RF state and early model, verify feature schema, debounce predictions |
| [fire_cnn.py](../src/fire_cnn.py) | Frame source, inference architecture, Keras/NPZ load and fire signal smoothing |
| [temp_anomaly.py](../src/temp_anomaly.py) | Optional validated-source/device interval LSTM runtime adapter |
| [research_temperature_lstm.py](../src/research_temperature_lstm.py) | Separate NAB research inference with scaler and fixed threshold |
| [signals.py](../src/signals.py) | Merge outputs of enabled AI/personnel providers |
| [predictive.py](../src/predictive.py) | Linear trend risk forecast |
| [decision_engine.py](../src/decision_engine.py) | Sensor rules, fusion, guards, states, hysteresis, prediction, action plan |
| [response.py](../src/response.py) | Shutdown-first command prioritization, pending/accepted latch, optional channel isolation and cooldowns |
| [notifiers.py](../src/notifiers.py) | SMTP/Telegram/Twilio/webhook construction, router and asynchronous queue |
| [migrations.py](../src/migrations.py) | Versioned transactional SQLite schemas |
| [db_admin.py](../src/db_admin.py) | Verified online snapshot and no-overwrite restore |
| [deployment.py](../src/deployment.py) | Validated packaged simulation entry point |
| [storage.py](../src/storage.py) | SQLite persistence, thread-safe SQL helpers, readings, alerts and logs |
| [pipeline.py](../src/pipeline.py) | End-to-end per-cycle orchestration |
| [runner.py](../src/runner.py) | Background loop, LiveState, retention, exception limit and shutdown attempt |
| [camera_hub.py](../src/camera_hub.py) | Shared capture and JPEG/stream management |
| [users.py](../src/users.py) | Password hashing, role/disable checks, user CLI |

### Dashboard and personnel

| File/directory | Responsibility |
|---|---|
| [dashboard/__init__.py](../src/dashboard/__init__.py) | Flask app factory, auth, CSRF and core browser pages |
| [dashboard/extra.py](../src/dashboard/extra.py) | Camera, personnel, zones, users and notification test UI routes |
| [dashboard/api.py](../src/dashboard/api.py) | Shared v1 and legacy JSON API views; device key, bounded body, health and response conventions |
| [dashboard/openapi.json](../src/dashboard/openapi.json) | Machine-readable OpenAPI 3.1 request/response and authentication contract |
| [dashboard/templates/](../src/dashboard/templates/) | Jinja UI templates: base/login/dashboard/alerts/logs/config/camera/personnel/users/errors |
| [dashboard/static/app.css](../src/dashboard/static/app.css) | Dashboard styling |
| [dashboard/static/app.js](../src/dashboard/static/app.js) | Live status/history and chart update logic |
| [dashboard/static/camera.js](../src/dashboard/static/camera.js) | Camera/personnel page interaction |
| [personnel/face.py](../src/personnel/face.py) | OpenCV face detection and embedding extraction |
| [personnel/registry.py](../src/personnel/registry.py) | Consented enrollment, numeric embeddings, matching, deletion and event logging |
| [personnel/tracker.py](../src/personnel/tracker.py) | Frame-to-frame tracking and identity stabilization |
| [personnel/zones.py](../src/personnel/zones.py) | Zone validation, geometry and persisted zone config |
| [personnel/monitor.py](../src/personnel/monitor.py) | Background vision inference, identity/zone events, occupancy signal |

### Training, data, and evaluation

| File | Responsibility |
|---|---|
| [ml/synth.py](../ml/synth.py) | Seeded synthetic scenario generation for model training and evaluation |
| [ml/train_ml.py](../ml/train_ml.py) | State and early-warning ML training, separated run splits and event-level threshold evaluation |
| [ml/eval_uci_gas.py](../ml/eval_uci_gas.py) | UCI gas random/batch-separated baseline studies |
| [ml/train_gas_uci_pro.py](../ml/train_gas_uci_pro.py) | Time-aware UCI model selection/training, separate research artifact |
| [ml/train_temp_lstm.py](../ml/train_temp_lstm.py) | Original NAB/device LSTM training and baseline comparison |
| [ml/prepare_fire_dataset.py](../ml/prepare_fire_dataset.py) | D-Fire manifest preparation and split |
| [ml/train_cnn.py](../ml/train_cnn.py) | MobileNetV2 training and metrics |
| [ml/export_fire_weights.py](../ml/export_fire_weights.py) | Export Keras weights to portable NPZ |
| [ml/eval_cnn_operating_points.py](../ml/eval_cnn_operating_points.py) | Fire probability evaluation at candidate thresholds / camera data |
| [ml/eval_faces.py](../ml/eval_faces.py) | Face match false-accept evaluation on supplied enrolled photos |
| [evaluation/run_all.py](../evaluation/run_all.py) | CLI and report generation for C1–C5 |
| [evaluation/suite.py](../evaluation/suite.py) | State/detection, false-alarm, latency, command timing, soak, load and stress tests |
| [notebooks/Fire_CNN_Training_Colab.ipynb](../notebooks/Fire_CNN_Training_Colab.ipynb) | Colab training workflow |
| [models/](../models/) | Bundled inference artifacts, separate research release, recorded metrics |

### Firmware and operational utilities

| File | Responsibility |
|---|---|
| [arduino/hazard_sensors/hazard_sensors.ino](../arduino/hazard_sensors/hazard_sensors.ino) | Uno serial sensor output, relay/buzzer commands, 2.5-second heartbeat watchdog |
| [arduino/esp32_http/esp32_http.ino](../arduino/esp32_http/esp32_http.ino) | ESP32 sensor polling over HTTP with bearer key and returned commands; not board-tested |
| [scripts/setup_windows.ps1](../scripts/setup_windows.ps1) | Windows interactive dependency setup, optional extras, training and admin creation |
| [scripts/run_dashboard.bat](../scripts/run_dashboard.bat) | Activate existing venv and invoke main dashboard |
| [scripts/get_datasets.py](../scripts/get_datasets.py) | Download supported research datasets/face models |
| [scripts/download_face_models.py](../scripts/download_face_models.py) | Fetch face model files if needed |
| [scripts/check_face_setup.py](../scripts/check_face_setup.py) | Local camera/model diagnostic |
| [scripts/trace_decisions.py](../scripts/trace_decisions.py) | Deterministic synthetic decision trace for before/after software comparison |
| [scripts/verify_replay.py](../scripts/verify_replay.py) | Repeatability matrix over four scenarios and two signal modes |
| [scripts/benchmark_cnn.py](../scripts/benchmark_cnn.py) | CNN inference benchmark |
| [scripts/webcam_validate.py](../scripts/webcam_validate.py) | Webcam validation workflow |
| [scripts/verify_temperature_lstm.py](../scripts/verify_temperature_lstm.py) | Reproduce bundled NAB research metrics with source CSV/labels |
| [.github/workflows/ci.yml](../.github/workflows/ci.yml) | Python test, Uno firmware compile and evaluation artifact jobs |

### Tests

| File | Covered area |
|---|---|
| [test_architecture_phase1.py](../tests/test_architecture_phase1.py) | Typed contracts, isolated policy, coherent snapshots, malformed edits, persistence failure and regression equivalence |
| [test_api_v1.py](../tests/test_api_v1.py) | Versioned JSON API contract and compatibility |
| [test_replay.py](../tests/test_replay.py) | Versioned recording validation, deterministic complete-cycle replay, isolation, fault windows and CSV import |
| [test_m1.py](../tests/test_m1.py) | Reading parsing/validation and simulation |
| [test_decision_engine.py](../tests/test_decision_engine.py) | Risk decisions, fusion guards, hysteresis and prediction |
| [test_response.py](../tests/test_response.py) | Commands, latching and notification trigger behavior |
| [test_storage_and_pipeline.py](../tests/test_storage_and_pipeline.py) | Persistence and pipeline integration |
| [test_ml.py](../tests/test_ml.py) | Synthetic ML training/features/runtime |
| [test_dl.py](../tests/test_dl.py) | Deep-learning runtime interfaces |
| [test_eval_faces.py](../tests/test_eval_faces.py) | Face verification evaluation helpers |
| [test_personnel.py](../tests/test_personnel.py) | Registry, tracking, zones and person events |
| [test_notifiers.py](../tests/test_notifiers.py) | Channel/router/async behavior with controlled dependencies |
| [test_runner.py](../tests/test_runner.py) | Background monitoring and failure handling |
| [test_dashboard.py](../tests/test_dashboard.py) | Core Flask UI/API/auth/config routes |
| [test_dashboard_extra.py](../tests/test_dashboard_extra.py) | Extended dashboard routes |
| [test_evaluation.py](../tests/test_evaluation.py) | Evaluation pipeline and reporting |

Package `__init__.py` files and test helpers support module organization; they are not independent feature modules. The source and tests are authoritative if a future change makes this guide stale.

### Software fault recovery (Phase 4)

Real sensor adapters start disarmed. The pipeline latches shutdown on an invalid/expired sample or processing exception independently of hazard-level hysteresis. A fresh SAFE completed cycle is required for explicit admin re-arm; the cycle lock serializes the reset with monitoring. The HTTP adapter coalesces relay commands and retains shutdown requests, while serial heartbeat is issued only after completed valid cycles while enabled. The health observer reports stalls but is not an independent actuator. See [Phase 4 learning and limitations](PHASE4_SAFETY_LEARNING.md).

### Packaged prototype deployment (Phase 6)

The installable Python distribution is wrapped in a non-root simulation-only container. Compose confines the published port to host loopback and persists mutable state on a named volume. Fresh completed valid monitoring and current-schema DB readiness are required for the operational readiness probe; a ready instance can still display CRITICAL. The migration runs transactionally at startup and the backup/restore CLI never replaces existing files. See the [deployment topology and release lifecycle](PHASE6_DEPLOYMENT_LEARNING.md).

### Assurance and deployment boundaries (Phase 7)

See the [deployment topology](PHASE7_ASSURANCE_LEARNING.md#deployment-topology), [software command-state diagram and failure modes](assurance/SAFETY_CASE.md), and [generated requirements traceability](assurance/TRACEABILITY.md). The command state describes software acceptance, not physical feedback.
