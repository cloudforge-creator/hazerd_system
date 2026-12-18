# Phase 1 — Typed architecture and configuration

[README](../README.md) · [Architecture](ARCHITECTURE.md) · [API and database](API_AND_DATABASE.md)

**Goal:** make the software easier to maintain, safely configure and test, without intentionally retuning the existing risk formulas, weights, threshold defaults or response commands. This is a software/simulator refactor, not physical safety certification.

## 1. Before and after

| Before | After | Why it matters |
|---|---|---|
| The engine read mutable module-level settings repeatedly in the middle of a calculation. | It captures one frozen `DecisionSettings` per decision; an injected policy is fixed for that engine. | A live dashboard edit cannot be observed partly by a decision. Tests can use different policies without editing globals. |
| `MODEL_WEIGHTS` was a mutable dictionary used directly throughout fusion. | `ModelWeights` is a validated immutable named value object in the snapshot. | A missing model remains omitted and available weights are renormalized; no shared mutable weight dictionary is read mid-cycle. |
| Reader/provider parameters were implicit or generic callables. | `SensorReader`, `CommandSink`, `SignalProvider` and `Notifier` protocols type the real pipeline and response boundaries. | Simulator, serial, HTTP or test doubles can be substituted without rewriting the decision engine. |
| Some malformed JSON setting types could throw or be truncated. | Strict numeric parsing rejects non-objects, booleans, NaN, infinity and fractional integer fields. | Invalid settings are reported without a partial live update. |
| Dashboard settings were applied before directly rewriting JSON. | One serialized validate/persist/apply operation writes a temporary file then replaces the existing file; only publication holds the snapshot lock. | Failed validation or persistence retains the previous active settings and file. |

## 2. Follow the actual flow

```mermaid
flowchart TD
    CFG["config.py typed defaults and legacy compatibility values"] --> SNAP["settings.py: capture immutable DecisionSettings + ModelWeights"]
    ADMIN["Admin dashboard change"] --> VALID["runtime_config.update: parse and validate all fields"]
    VALID -->|invalid| ERROR["Report errors; no change"]
    VALID -->|valid| FILE["Atomic JSON replacement when persisting"]
    FILE -->|write fails| ERROR
    FILE -->|success| CFG
    SNAP --> ENGINE["DecisionEngine.decide: one snapshot for this cycle"]
    SIM["Simulator / serial / HTTP"] --> READER["SensorReader protocol → Reading"]
    READER --> PIPE["HazardSystem.step"]
    MODELS["RF / CNN / device LSTM / personnel"] --> SIGNAL["SignalProvider protocol → Signals"]
    SIGNAL --> PIPE
    PIPE --> ENGINE
    ENGINE --> RESULT["Decision"]
    RESULT --> RESP["ResponseManager → CommandSink / Notifier"]
    RESULT --> STORE["SQLite and dashboard"]
```

`CONFIG_LOCK` is shared by settings snapshots and publication of a validated edit. A decision already underway uses its captured policy; the next decision observes the approved edit. A separate update lock serializes competing dashboard edits, but disk I/O is outside the decision snapshot lock, so monitoring can continue with the old coherent policy during a slow write. The snapshot lock is not held during model inference or the monitoring cycle. The dashboard persists validated edits before changing the compatibility globals. This does not make all unrelated services or their state transactional.

## 3. Learn the four key concepts

### A. Typed, frozen configuration

`src/config.py` still contains the existing defaults (e.g. `WARNING_THRESHOLD = 0.40`, `CRITICAL_THRESHOLD = 0.70`, CNN/RF/LSTM weights 0.50/0.25/0.25). Their types are now declared. `src/settings.py` defines an immutable snapshot with numeric validation and immutable model weights. The dataclass gives named fields; `frozen=True` prevents accidental assignment after creation. Runtime validation also rejects inconsistent policy bounds, non-finite values and invalid counts/weights.

Inspect the real defaults in PowerShell from the project root (activated venv):

```powershell
python -c "from src.settings import DecisionSettings; p=DecisionSettings.capture(); print(p.warning_threshold, p.critical_threshold, p.model_weights)"
```

Expected default values are `0.4 0.7 ModelWeights(cnn=0.5, rf=0.25, lstm=0.25)` if no local settings have been applied.

### B. Dependency injection

A dependency is a component another component needs. Instead of the engine having to know every possible setting source, an experiment can supply a separate policy object. For software-only learning:

```python
from dataclasses import replace
from src.settings import DecisionSettings
from src.decision_engine import DecisionEngine
from src.sensor_reader import build_reading

base = DecisionSettings.capture()
engine = DecisionEngine(replace(base, warning_threshold=0.55))
reading = build_reading({"GAS": 450, "TEMP": 27, "HUM": 55, "FLAME": 0}, "simulation", 1.0)
result = engine.decide(reading)
print(result.level.value, result.score)
# SAFE 0.5 under this isolated example policy; no global/physical change.
```

The default engine without an injected policy captures current live settings every cycle. The example is an isolated test, **not** a recommended physical threshold adjustment.

### C. Structural interfaces (protocols)

`src/contracts.py` uses Python `Protocol`, which describes methods a component must offer without forcing classes to inherit from a common implementation.

| Protocol | Required method contract | Actual implementations |
|---|---|---|
| `CommandSink` | `send(command: str) -> None` | Simulator, serial, HTTP queue |
| `SensorReader` | `read() -> Reading`, `send(command)`, `close()` | `SimulatedSensorReader`, `SerialSensorReader`, `QueueSensorReader` |
| `SignalProvider` | `(reading: Reading) -> Signals` | `MLSignals`, `FireSignals`, `TempAnomaly`, `PersonnelMonitor`, `CombinedSignals` |
| `Notifier` | `send(subject, body)` | `LogNotifier`, `AsyncNotifier`, notification router |

`Reading`, `Signals`, and `Decision` retain their existing field names, behavior and persistence/API shapes. The protocols document and type component boundaries, not physical sensor accuracy or model output validity. A `SensorReader` protocol example can be checked without connecting hardware:

```powershell
python -c "from src.contracts import SensorReader; from src.simulator import SimulatedSensorReader; print(isinstance(SimulatedSensorReader(), SensorReader))"
```

### D. Verify behavior before claiming improvement

A regression test checks that existing behavior remains intact. New tests cover configuration validation, immutable policies, dependency injection, a mid-cycle live edit, concurrent edits/snapshots, atomic write failures, snapshot responsiveness during slow persistence and agreement between default live and fixed policy paths. Existing tests still exercise sensor validation, decision guards, relay command latching, persistence, notifications, runner error handling and dashboard configuration/authorization.

```powershell
python -m pytest -q tests/test_architecture_phase1.py
python -m pytest -q tests/test_architecture_phase1.py tests/test_m1.py tests/test_decision_engine.py tests/test_response.py tests/test_storage_and_pipeline.py tests/test_runner.py tests/test_notifiers.py tests/test_dashboard.py
python -m compileall -q src ml tests
```

Optional type checker (not a runtime dependency):

```powershell
python -m pip install mypy
python -m mypy --follow-imports=silent --ignore-missing-imports src/config.py src/settings.py src/contracts.py src/runtime_config.py src/decision_engine.py src/pipeline.py src/signals.py src/response.py src/sensor_reader.py scripts/trace_decisions.py
```

## 4. Verification evidence (18 December 2026)

The implementation was checked from a text-source snapshot of main at commit `a1b4e148fdaba38900c0d0ffb43cc904f8a76c96` using Python 3.12.16, NumPy 1.26.4, pandas 2.2.3, scikit-learn 1.8.0 and pytest 9.2.0. The local dependency environment was sufficient for the selected tests; GitHub model binaries and real devices were not fetched into this source-only workspace.

| Check | Actual local result |
|---|---|
| Selected regression suite listed above | 129 passed, 0 failed, 0 skipped; one third-party pytest plug-in deprecation warning |
| Static type check of ten listed source files (mypy 2.5.0) | No issues |
| Python compilation and whitespace check | Passed |
| Console smoke test (normal, rule-only, no external notifications) | Three SAFE readings stored in temporary SQLite database |
| Pre-change vs post-change deterministic decision trace | 1,440 / 1,440 identical complete decision records (byte-for-byte JSON equality) |

The trace has four simulator scenarios × two inputs (rules only / synthetic AI signal inputs) × 180 cycles; each includes six injected missing-temperature readings, using a fixed simulated epoch and seed. It compares state, scores, predictions, reasons, degradation flags and actions in the same local environment. Run the reproducible trace utility:

```powershell
python -m scripts.trace_decisions --out "$env:TEMP\phase1-trace.json"
Get-FileHash "$env:TEMP\phase1-trace.json" -Algorithm SHA256
```

For this exact verification environment, the pre/post SHA-256 was `df460ddad4e32b356bd347974ba93e676ef2892b85cbf0a390376ee8a6e67720`. Numeric byte-level matches across different NumPy versions/platforms are not guaranteed; compare decision values and use appropriate numeric tolerances if needed. The trace is not independent real-data evaluation and does not imply improved hazard-detection metrics.

## 5. What is not changed or proven

- No threshold defaults, model weights, trained model artifacts, DB schema, API route names or physical command behavior were intentionally retuned.
- Existing code outside the decision path (e.g. vision and response settings) still uses the typed compatibility globals. Complete per-instance configuration isolation, telemetry contracts and further fault handling remain later work.
- This is a deterministic software regression, not a real sensor replay feature (planned separately), model retraining/evaluation or full C1–C5 rerun. TensorFlow/vision and hardware-dependent tests were outside the selected local run; CI and the full suite remain separate evidence.
- Hardware actuation, calibration, relay acknowledgments, power-loss and field safety are unverified. Keep software simulations isolated and use `--no-notify` for routine tests.

Next: versioned API contracts and OpenAPI documentation, followed by deterministic telemetry replay in the planned roadmap.
