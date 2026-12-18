# Phase 3 — Deterministic simulation and telemetry replay

[README](../README.md) · [Architecture](ARCHITECTURE.md) · [Phase 2 APIs](PHASE2_API_LEARNING.md) · [Recording schema](../src/telemetry_schema.json) · [Reference matrix](../evaluation/replay-reference.json)

## 1. What we are building and why

A live application receives changing sensor readings, optional model signals and wall-clock time. Reproducing an earlier decision is difficult if any of those inputs change. A **deterministic run** uses the same ordered samples, model signals, virtual time, initial state and software policy, so the same code/environment produces the same result.

The old simulator already used a seed for its noise, but its starting timestamp and notification cooldowns depended on real time. The older decision trace checked the decision engine alone. Phase 3 records the actual canonical inputs and runs the **complete HazardSystem software cycle**: decision, response, simulated commands, notification intents, and SQLite persistence. It then compares full reports across runs.

This is repeatability verification, not evaluation of AI accuracy, field performance, or physical safety.

## 2. File-by-file changes

| File | Responsibility |
|---|---|
| [src/simulator.py](../src/simulator.py) | Accepts an optional fixed virtual epoch; live simulation still defaults to the wall clock, retaining the existing scenario profiles. |
| [src/telemetry.py](../src/telemetry.py) | Seeded recording, import of existing raw sensor CSV, canonical JSON hashing, bounded input and semantic validation; freezes decision and response settings. |
| [src/telemetry_schema.json](../src/telemetry_schema.json) | Machine-readable v1 JSON Schema: origin, policy, readings, explicit faults and optional AI/occupancy signals. |
| [src/replay.py](../src/replay.py) | Separate offline CLI. ReplayReader provides sensor samples, virtual clock and in-memory software command records; ReplayNotifier records only notification intent. The actual HazardSystem uses in-memory SQLite. |
| [src/response.py](../src/response.py) | Accepts an explicit emergency cooldown for offline policy isolation; live mode keeps the existing configurable behavior. |
| [src/storage.py](../src/storage.py) | Optional clock for system event timestamps, defaults to the normal wall clock. |
| [src/main.py](../src/main.py) | Adds `--seed` to ordinary simulation. Seed alone does not make a full live dashboard run deterministic. |
| [scripts/verify_replay.py](../scripts/verify_replay.py) | Runs the four scenarios with rule-only and synthetic signal inputs twice, compares canonical JSON, emits compact evidence. |
| [tests/test_replay.py](../tests/test_replay.py) | Repeatability, direct-engine parity, frozen settings, fault windows, schema validation, invalid logs, command safety boundaries and CLI regression tests. |
| [src/dashboard/openapi.json](../src/dashboard/openapi.json) | Corrects an existing API documentation omission discovered from replay database rows: alerts may use the `EARLY_WARNING` kind as well as hazard levels. |

## 3. Understand the flow

```mermaid
flowchart TD
  A["Scenario + seed + fixed epoch"] --> B["Canonical Reading per step"]
  C["Existing sensor CSV"] --> B
  P["Frozen decision settings and cooldowns"] --> R["Versioned telemetry file"]
  B --> R
  S["Exact optional Signals / synthetic fixture"] --> R
  R --> V["Validate schema, order and fault semantics"]
  V --> X["ReplayReader + virtual clock"]
  X --> H["Actual HazardSystem.step()"]
  H --> D["DecisionEngine"]
  D --> RM["ResponseManager"]
  RM --> CMD["In-memory commands and notification intents"]
  H --> DB["In-memory SQLite readings, alerts and events"]
  CMD --> O["Deterministic replay report"]
  DB --> O
  D --> O
  O --> CMP["Compare canonical JSON and SHA-256"]
```

The crucial implementation is dependency injection. The same HazardSystem and DecisionEngine receive a different SensorReader implementation; the responder receives a virtual clock and an isolated notifier. SQLite receives the same virtual clock. No physical driver, camera, real model provider, network notification or live dashboard database is initialized by the offline tool.

## 4. Recording format and validation

The telemetry document contains:

- `schema_version: 1` — rejects unknown versions.
- `origin` — simulation scenario, seed, virtual step, epoch, fixture-signal mode and missing-field windows; or a CSV/recorded origin.
- `policy.decision` — typed DecisionSettings, including the exact model weights.
- `policy.response` — notification and emergency cooldowns.
- `frames` — timestamped readings and all optional signal fields in order.

The input stores the numeric values **after sensor parsing**. A null or out-of-range field must carry its required fault diagnostic. A full link dropout can use `link:no_data` with all fields null; a link dropout carrying stale non-null data is rejected. Timestamps must strictly increase; the loader never sorts or silently repairs them. Non-finite numbers, unknown fields/versions, invalid policy, malformed CSV, duplicate JSON keys and oversized files are rejected before replay. The v1 tool supports up to 10,000 frames and 32 MiB per input/output document; simulation step duration is 0.001–60 seconds. Explicit missing sensor windows use zero-based, half-open indices.

The report contains input digest, origin, Python/NumPy versions, frame counts, each reading and decision, executed actions, software latch/buzzer state, timestamped command and notification intents, and logical rows of four SQLite tables. SHA-256 is calculated over canonical JSON (sorted keys, compact separators, UTF-8). The report file is pretty-printed JSON; its ordinary file hash will be different from the canonical digest, but two identical reports also have identical bytes. A hash detects differences; it is not a cryptographic signature or proof of provenance.

## 5. Learn by running Phase 3 in VS Code

Activate the project's Python virtual environment and install the core requirements. The commands below work in PowerShell from the repository root; recordings go into the ignored `data/replay/` directory, not your live database. Choose unused output filenames; the tool refuses overwrites.

### A. Record a gas-leak scenario

```powershell
python -m pip install -r requirements.txt
python -m src.replay record --scenario gas_leak --seed 2026 --steps 180 --dt 0.5 --out data/replay/gas_input.json
```

180 frames at 0.5-second intervals represent 90 seconds of sampled virtual time (first to last timestamp difference 89.5 seconds). No sleeping is needed to reproduce the virtual timeline.

### B. Run twice and verify equality

```powershell
python -m src.replay run --input data/replay/gas_input.json --out data/replay/gas_run1.json
python -m src.replay run --input data/replay/gas_input.json --out data/replay/gas_run2.json --expect data/replay/gas_run1.json
```

The second command reports MATCH or MISMATCH; mismatch returns exit code 1 and retains the new comparison report. A malformed input or existing output file returns exit code 2. Both commands use virtual time and an in-memory database. Inspect the JSON in VS Code; observe how the risk level evolves and when command intents first appear. The command intents are not physical actuation.

### C. Run all four scenarios and add a controlled fixture fault

```powershell
python -m src.replay record --scenario fire --seed 21 --steps 180 --signal-mode synthetic --drop temperature:40:46 --out data/replay/fire_fault.json
python -m src.replay run --input data/replay/fire_fault.json --out data/replay/fire_fault_report.json
python -m scripts.verify_replay
```

Allowed scenarios: `normal`, `gas_leak`, `overheat`, `fire`. The synthetic-signal mode uses repeatable placeholder signal values, not trained AI model inference. Six temperature readings at step indices 40–45 become missing with explicit faults. Other fields can be dropped using their canonical names (`gas_raw`, `humidity`, `flame`).

### D. Import an existing sensor CSV

```powershell
python -m src.replay from-csv --input data/logs/sensor_log.csv --out data/replay/imported.json
python -m src.replay run --input data/replay/imported.json --out data/replay/imported_report.json
```

Use a single chronological session with the standard header (`timestamp,source,gas_raw,temperature,humidity,flame,faults`) and no repeated header, malformed values or duplicate timestamps. The original CSV stores rounded timestamps and no historical AI signals or settings, so the import freezes **current** policy and uses rules only. It cannot reproduce the original live model or historical configuration. The schema supports explicit recorded signals, but no new live-model capture path is implemented in this phase. Do not commit actual sensor, personnel or operational logs.

## 6. Verification evidence

Run the dedicated tests:

```powershell
python -m pytest -q tests/test_replay.py
python -m scripts.verify_replay
```

The checked-in [reference matrix](../evaluation/replay-reference.json) contains eight cases: four scenarios × rules/synthetic signals × 180 frames, seed 2026. Each case was generated and replayed twice (1,440 frames per pass, 2,880 across both passes). All eight complete reports and input recordings were byte-equivalent under canonical JSON. In the rule-only fixture, normal remained SAFE at every frame; gas leak, overheat and fire reached CRITICAL and emitted one simulated shutdown command each. These are selected demonstration scenario outputs, **not** accuracy/recall/false-alarm acceptance statistics. Artificial synthetic signals intentionally cause warnings even in normal runs.

Phase 4 refreshed the report digests for the intentional change to shutdown-first command ordering; the recorded input hashes and outcome summaries remained unchanged. The committed hashes identify the observed Python 3.12.16 / NumPy 1.26.4 environment with the default captured policy. Identical reports are expected with identical recorded input, code and compatible numerical environment; NumPy, Python, algorithm changes or different platforms can alter numerical precision, and the runtime-version fields intentionally reflect that. Do not promise cross-version byte identity.

### Local verification environment (18 December 2026)

Python 3.12.16, NumPy 1.26.4, Flask 3.1.3, pytest 9.2.0, JSON Schema 4.26.0, OpenCV headless 4.11.0.86. The 61 replay-specific cases passed. **292 selected regression tests passed, 0 failures, 0 skips**, including those 61 cases. The broader selected suite covers Phase 1, Phase 2, dashboard, sensors, rules, personnel, response, storage, notifications, runner, and lightweight ML/evaluator cases. Seven expensive synthetic training/evaluation cases were explicitly deselected; the TensorFlow/deep-learning module was not included. One third-party AnyIO pytest deprecation warning was observed. Python compilation, OpenAPI validation, and verification that the final reference matrix matches all checked-in report hashes passed. Source-only local verification is distinct from hosted CI and binary-model verification.

Reproduce the broad selected suite from the repository root with the same optional OpenCV test dependency:

```powershell
python -m pytest -q tests/test_replay.py tests/test_api_v1.py tests/test_architecture_phase1.py tests/test_dashboard.py tests/test_dashboard_extra.py tests/test_decision_engine.py tests/test_m1.py tests/test_notifiers.py tests/test_personnel.py tests/test_response.py tests/test_runner.py tests/test_storage_and_pipeline.py tests/test_eval_faces.py tests/test_evaluation.py tests/test_ml.py -k "not quick_suite_end_to_end and not training_writes_artifacts_and_reasonable_metrics and not ml_signals_reject_invalid_readings and not end_to_end_normal_with_ml_has_no_false_alarm and not end_to_end_hazards_still_shut_down_with_ml"
```

## 7. Important limitations and next phase

- Replay is deliberately an offline software-only mode. It does not open serial ports, HTTP devices, live cameras, real notifier providers or the operator's database.
- Replays start fresh with the recorded policy. Mid-run policy edits, operator reset actions, real camera streams, true hardware feedback and wall-clock delays are not captured.
- CSV import reconstructs canonical sensor samples only; trained-model inference is not rerun. The reports establish repeatability, not real-world detection performance, safe relay polarity or functional-safety certification.
- The deterministic evidence uses a small finite scenario set, not a complete reliability trial. Phase 4 will focus on software fault and recovery behavior; physical tests and independent safety review remain separate.

**Defense explanation:** "We introduced a versioned telemetry format, virtual time and reproducible input fixtures. The recorded inputs and frozen settings are injected into the actual monitoring pipeline. We compare entire software-cycle reports, including commands and database rows, to catch nondeterministic regressions."
