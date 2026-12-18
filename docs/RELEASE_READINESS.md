# Software release readiness

Last documentation review: 2026-12-18 · Evidence dates are identified below.

## Scope and release status

This checklist covers repository software only. It does not certify a physical installation, sensor calibration, relay behavior, or industrial safety performance.

The reliability changes have been merged into `main`. The current source/CI baseline before the documentation refresh is `1a2968b` (13 December 2026). The software includes a conservative guard against ML-state-only CRITICAL shutdowns, event-level validation for early-warning threshold selection, and an Arduino Uno firmware compile check in CI.

**Status: not yet release-ready.** The committed November result still identifies acceptance gaps. Historically, on 2026-11-13, the local Python regression suite passed (170/170), and the full local C1-C5 evaluation completed on `main`. The evaluation artifacts are committed as `evaluation/ci-results/REPORT.md` and `evaluation/ci-results/results.json` (evaluation generated 2026-11-12 23:44:54, seed 2026). GitHub Actions run `43183400240` on commit `c2bb0f9` passed Python tests, Arduino Uno firmware source compilation, deterministic ML baseline training, PR smoke evaluation, and artifact upload. Full C1-C5 evaluation was intentionally skipped for that pull-request event; it runs on pushes to `main` or manual `workflow_dispatch` with a 90-minute timeout. In that committed November evaluation, the rule-plus-ML C2 false-alarm rate is 0.1612, above the <= 0.10 target, so release acceptance remains blocked.

## Phase 1 architecture verification (18 December 2026)

The typed configuration and structural interfaces change set was tested locally in a Python 3.12 source-only environment: 129 selected regressions passed with zero skips, ten source files passed mypy, Python compilation succeeded, and 1,440 deterministic pre/post decision records were byte-identical. See [Phase 1 learning guide](PHASE1_ARCHITECTURE_LEARNING.md) for the precise environment, commands and exclusions. This is not a full C1–C5 rerun, trained-model validation, hardware test or a new release-readiness rating. Hosted [PR CI run 50249903154](https://github.com/cloudforge-creator/hazerd_system/actions/runs/50249903154) subsequently passed Python tests, Uno source compilation, deterministic synthetic training and the PR smoke evaluation (not full C1–C5). Phase 1 was merged in commit `6264417`. This does not establish new real-world hazard metrics.

## Phase 2 API contract verification (18 December 2026)

The versioned JSON routes and legacy aliases share common handlers and security checks. OpenAPI 3.1 and 36 contract tests cover route inventory, response schemas, authorization, invalid input, body limits, software command queue handling, and database-safe integer bounds. Local Python 3.12.16 verification passed 231 selected regressions (0 failures, 0 skips; 7 slower ML/evaluation cases deselected), and a real localhost Waitress simulation/login/API smoke test passed. See [Phase 2 learning guide](PHASE2_API_LEARNING.md) for reproduction, environment and exclusions. TensorFlow/deep-learning tests, full C1–C5 and real hardware were not run locally in this phase; this result is not a field-readiness assessment.

## Phase 3 deterministic telemetry/replay verification (18 December 2026)

The offline replay path captures exact readings/signals, frozen policy and virtual time, exercises the actual software cycle, and records software command/notification intents and logical in-memory SQLite rows. [Reference matrix](../evaluation/replay-reference.json): all 8 scenario/mode cases matched on two runs, 1,440 frames per pass (2,880 total), with no physical I/O. Local Python 3.12.16 tests: 292 selected passed, 0 failed, 0 skipped, including 61 replay cases; 7 longer ML/evaluation tests were deselected, and TensorFlow/deep-learning module excluded. See [Phase 3 learning guide](PHASE3_REPLAY_LEARNING.md) for exact commands and limits. Changes include the omitted EARLY_WARNING alert kind in the v1 contract, not changes to physical risk thresholds. This verifies repeatability, not model metrics or field reliability. Hosted CI evidence remains separate.

## Phase 4 software fault-recovery verification (18 December 2026)

316 selected Python 3.12.16 tests passed (0 failures, 0 skips; seven slower
training/evaluation cases deselected and the optional TensorFlow module excluded),
including 24 new fault-injection tests. Real adapters now start disarmed;
shutdown intent survives command errors, retries precede optional responses,
stale HTTP inputs and expired enables are inhibited, and operator re-arm is
gated on fresh completed SAFE monitoring. All eight replay cases remain
deterministic with the deliberate command-order change. See
[Phase 4 learning guide](PHASE4_SAFETY_LEARNING.md) for reproduction, selected
timing budgets, and open hardware/protocol limitations. This is not fault
tolerance certification or independent electrical validation. Hosted CI is
separate.

## Phase 5 testing and security verification (18 December 2026)

The core test tier passed **349 selected tests** (0 failed, 0 skipped), with
80.22% combined statement/branch coverage against a configured 75% floor.
A separately executed CPU TensorFlow tier passed **5/5** after correcting the
Keras/NumPy model-save compatibility issue; 354 unique local cases passed.
Seven slow synthetic training/evaluation cases and two Chromium tests were
not locally executed. Browser tests were collected but Chromium download
failed in the local environment. At local Phase 5 verification time the Python 3.10, Chromium and all-tier
hosted results were pending; the later hosted evidence is below. CI is configured for both Python 3.10/3.12, dedicated
browser/CPU TensorFlow jobs and a nonempty zero-skips JUnit gate.
Account permissions are checked on protected requests; auth_epoch migration
preserves existing users and invalidates superseded sessions. The eight replay
input/report digests remain unchanged. See [Phase 5 guide](PHASE5_TESTING_LEARNING.md)
and [machine-readable evidence](../evaluation/software-test-evidence.json).
No real-device accuracy, hardware, field trial or certification is established.

## Phase 6 deployment lifecycle verification (18 December 2026)

Prototype version 0.6.0: **375 selected core tests passed**, zero failures/skips,
81.22% combined statement/branch coverage against the 75% floor. The 79
focused deployment/API/security tests overlap the core count. The fresh
Linux Python 3.12 wheel environment installed all 24 hash-locked runtime
dependencies, passed pip check, served a real localhost session, verified
online backup and digest-checked restoration with preserved records, and
completed two graceful SIGTERM exits with an authenticated restart.
All eight replay inputs and output digests matched the prior reference.
Fourteen cases (slow training/evaluation, deep learning and browser) were
deselected from this local core run. Docker is unavailable locally; the new
hosted container job and full hosted matrix were pending at local verification time; later PR CI passed (below). Release-image publication is not yet demonstrated. No release tag was issued. See
[deployment learning](PHASE6_DEPLOYMENT_LEARNING.md) and
[machine-readable phase evidence](../evaluation/deployment-evidence.json).
The packaged container is a local simulation-only, rules-only profile,
not a hardware/safety installation. Software release artifacts do not close
the model, certified calibration, hardware or field acceptance gaps.

## Phase 7 traceability and bounded assurance (18 December 2026)

[Requirements catalog](assurance/requirements.json) and [traceability matrix](assurance/TRACEABILITY.md):
41 entries (30 software test-linked, two target failures, nine open).
[Bounded checker](../scripts/verify_safety_bounds.py) enumerated 8,192 length-four
command traces (32,768 transitions) and 128 fixed-benign AI-only combinations,
with no counterexamples in those domains. 386 selected core tests passed on
Python 3.12.16 with zero failures/skips and 81.20% statement/branch coverage;
14 slower/deep-learning/browser cases deselected. The new machine-readable
catalog and generated matrix are checked in CI. See [Phase 7 learning](PHASE7_ASSURANCE_LEARNING.md),
[local evidence](../evaluation/assurance-evidence.json), [failure-mode register](assurance/SAFETY_CASE.md),
[model/dataset cards](assurance/DATASET_MODEL_CARDS.md) and [maintenance/incident response](assurance/OPERATIONS.md).
No physical certification, exhaustive proof for arbitrary traces, new model
metrics or release publication is established.

## Hosted Phase 5 and 6 verification (18 December 2026)

The previously pending hosted gates have passed. [Phase 5 run 50272878327](https://github.com/cloudforge-creator/hazerd_system/actions/runs/50272878327)
passed 356 core cases on each of Python 3.10/3.12 (80.77% combined coverage),
two Chromium and five CPU TensorFlow cases. [Phase 6 run 50278057035](https://github.com/cloudforge-creator/hazerd_system/actions/runs/50278057035)
passed 382 core cases on each Python version (81.69% coverage), two Chromium
and five CPU TensorFlow cases. All these test reports passed the no-failures,
no-errors, no-skips gate. Uno source compile and PR smoke evaluation
completed in both; Phase 6 included successful Docker deployment and
recovery. Both PRs were merged in order; see [machine-readable hosted evidence](../evaluation/hosted-phase5-6-evidence.json).
These are prior-phase PR runs, not exact release-commit full evaluation
metrics, real device tests or Phase 7 hosted verification.

## Newer hosted verification (13 December 2026)

[Software CI run 49145145422](https://github.com/cloudforge-creator/hazerd_system/actions/runs/49145145422) for commit `1a2968b` completed successfully. Job logs report **118 passed, 3 skipped** for Python tests in the core hosted environment. Arduino Uno firmware compilation, deterministic synthetic training, **full C1–C5 execution** and report upload also succeeded; the PR smoke step was skipped on this push as designed. This is a different environment from the November local 170-test record. The uploaded report is separate from the committed November artifact; its numeric results are not reproduced here, and successful CI execution does not establish that each acceptance target is satisfied. Live hardware, optional camera accuracy and real notification delivery remain outside this evidence.

## Reliability changes merged into main

- Runtime model ensemble weights are explicitly set to CNN 0.50, Random Forest 0.25, and temperature LSTM 0.25. Available model outputs are renormalized when a model is disabled or unavailable. The state classifier used for the RF slot is trained as a Random Forest.
- The weighted AI ensemble remains advisory: it can raise WARNING, but cannot cause CRITICAL shutdown without independent physical sensor evidence.

- The state classifier uses the same sensor-derived features as the physical rules. It is therefore not independent evidence. Its score is capped below CRITICAL unless a physical gas, temperature, or flame rule independently reaches CRITICAL.
- The early-warning model threshold is selected using run/event-level validation metrics (detection rate and false-alarm run rate), rather than window-level F1 alone.
- The validation report records whether both C2 acceptance targets were achieved. If no candidate threshold satisfies both, the unmet target remains visible.
- CI compiles the Arduino Uno firmware source using the AVR core and DHT dependencies. A successful compile proves source/toolchain compatibility only; it does not prove electrical behavior or physical relay actuation.

## Existing evidence and outstanding gaps

The following are the committed local results generated 2026-11-12, not the December CI artifact. C1/C2/C4 are synthetic scenario results, not field validation. The evaluation is software-only and is not evidence of real-world hazard accuracy.

| Area | Latest verified result (evaluation generated 2026-11-12) | Remaining acceptance work |
|---|---:|---|
| C1 macro-F1, rule + ML | 0.9161 | Passes >= 0.90; WARNING-class F1 remains 0.7759 |
| C1 CRITICAL recall, rule + ML | 0.9861 | Passes >= 0.95 on synthetic held-out runs |
| C2 early detection, rule + ML | 0.9764 | Passes >= 0.90 on synthetic held-out runs |
| C2 false-alarm runs, rule + ML | 0.1612 (44/273) | FAILS <= 0.10; acceptance remains blocked |
| C2 rule-only comparison | Detection 0.811; false alarms 0.0916 | Detection target fails; false-alarm target passes |
| C4 gas-leak clean false shutdowns | 4/11 | Review false-shutdown behavior; physical relay actuation remains unvalidated |
| CNN fire precision / recall / F1 | 0.8704 / 0.8919 / 0.8810 | Below recall >= 0.92 and F1 >= 0.90 targets |
| Gas UCI cross-batch macro-F1 | 0.4711 (batches 6-10) | Improve drift robustness; UCI 128-feature array is not the runtime single-channel MQ-2 |
| Earlier temperature LSTM point F1 / recall | 0.0219 / 0.0115 | Earlier NAB baseline study; not comparable to the later research-release test; no demonstrated baseline advantage |
| NAB LSTM research release v1.0.1-event-based | Accuracy 0.9564, anomaly F1 0.8711, recall 0.8995, ROC-AUC 0.9551 | One complete held-out anomaly event, threshold calibration overlaps training history; 5-minute sampling, not live inference |
| C3 p99 full-cycle latency, rule + ML | 53.433 ms | Passes 500 ms synthetic budget; machine-specific |
| C5 projected Python heap growth | 1.02 MB/day | Passes 10 MB/day synthetic budget; tracemalloc excludes SQLite C allocations |

## Model-specific release gates

### Weighted CNN / RF / LSTM ensemble
- CNN weight: 0.50; Random Forest weight: 0.25; temperature LSTM weight: 0.25.
- Weights apply to available model outputs and are renormalized if a model is disabled or unavailable.
- These outputs are not independent physical safety channels; the ensemble cannot independently trigger CRITICAL shutdown.
- The device-runtime LSTM requires root-level device model and metadata at the configured sampling interval; neither is tracked in the clean checkout. The separate NAB research release is not wired into the live pipeline.

### Early-warning model
- Train/validation/test runs remain separated by scenario run.
- Select threshold only on validation runs.
- Report event-level detection, lead time, and false alarms on held-out test runs.
- Do not claim target compliance unless both C2 metrics pass on the test split.

### Gas model
- Preserve batch-wise evaluation; random-split accuracy is not the deployment estimate.
- The UCI dataset's 16-sensor array has 128 features. It does not directly validate the project's MQ-2 ADC runtime path.
- Deployment use requires a model trained and validated on the actual runtime sensor inputs and representative device batches.

### Fire CNN
- Keep the CNN-only CRITICAL guard until independent in-domain camera validation supports a reviewed change.
- Evaluate on an untouched image test split and representative camera negatives/positives.
- Do not claim the D-Fire score is camera-specific field performance.

### Temperature LSTM
- Keep it out of the active runtime path unless it beats simple baselines on device data at the intended sampling interval.
- The original NAB experiment and released v1.0.1-event-based model use different test definitions. The latter has 3,463 held-out readings (567 anomaly readings within one complete event) and matches its committed [reproduction report](../models/temperature_lstm/reproduction_report.json). Threshold calibration overlaps training history. Neither establishes a deployment advantage or validates a 0.5-second sensor stream.

## Software verification checklist

- [x] PR #1 reviewed and merged; reliability changes are now on `main`.
- [x] Historical local 170-test pass recorded (13 Nov); newer hosted core run `49145145422` recorded 118 passed and 3 skipped (13 Dec).
- [x] Arduino Uno firmware source compilation passes in GitHub Actions run `43183400240` (compile-only; no board upload or electrical validation).
- [x] GitHub Actions pull-request smoke evaluation and artifact upload pass (run `43183400240`).
- [x] Full C1–C5 evaluator executed successfully in hosted run `49145145422` and uploaded a report; review the actual artifact before asserting numeric target compliance.
- [x] Full C1-C5 evaluation rerun after the decision-engine change; current verified result is complete and software-only.
- [ ] C2 detection >= 0.90 AND false-alarm run rate <= 0.10 on held-out runs (rule + ML detection passes at 0.9764; false-alarm rate is 0.1612, or 44/273 clean runs, so C2 acceptance is not achieved).
- [ ] C4 gas-leak false shutdown behavior reviewed and accepted on a sufficiently representative clean set. Current software evaluation records false-shutdown commands in 4 of 11 clean runs in the gas-leak scenario; physical relay actuation remains unvalidated.
- [ ] CNN candidate meets its test targets, or remains explicitly below target and guarded.
- [ ] Gas model drift limitation remains explicit; runtime MQ-2 model validated separately.
- [ ] C3/C5 measured again on the documented release machine.
- [x] API, architecture, database, deployment, model and known-limitations documentation refreshed against current source; further runtime/field validation remains required.
- [ ] Real external notification delivery, provider-specific observability and partial failure behavior validated; independent Gmail/WhatsApp configurations have been added, not verified for a real account.
- [ ] Release notes and version tag prepared.

## Hardware-dependent work intentionally excluded

- Board upload and serial protocol loopback.
- Sensor calibration against known gas/temperature references.
- Physical relay, buzzer, and power-loss tests.
- Camera validation using the final deployment camera and environment.
- Field trials and safety certification.

These require the actual hardware and supervised test conditions. Software CI cannot substitute for those tests.
