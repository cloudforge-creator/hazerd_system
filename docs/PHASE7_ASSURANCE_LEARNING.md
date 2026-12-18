# Phase 7 — Professional documentation, traceability and bounded assurance

[Back to README](../README.md) · [Architecture](ARCHITECTURE.md) · [Release readiness](RELEASE_READINESS.md)

**Goal:** make the FYP auditable: every recorded software requirement links to actual code and executable test families; unmet evaluation or field requirements stay visible. Documentation and tests cannot certify a safety installation. No thresholds, actuator policy or trained artifacts are changed by this phase.

## Deliverables and learning

| Deliverable | What it teaches |
|---|---|
| [Machine-readable requirements](assurance/requirements.json) and [schema](assurance/requirements.schema.json) | Stable requirement IDs, explicit scope/state, implementation and acceptance criteria |
| [Generated RTM](assurance/TRACEABILITY.md) | Requirement → code → test family → dated evidence → residual closure |
| [Safety argument and preliminary failure modes](assurance/SAFETY_CASE.md) | Separate software command state from actual physical state; identify uncontrolled risks and unknown tolerances |
| [Dataset and model cards](assurance/DATASET_MODEL_CARDS.md) | Keep experiments/splits separate; identify model versions/artifacts, limitations and acceptance targets |
| [Operations and incident response](assurance/OPERATIONS.md) | Preserve evidence, contain defects, perform verified recovery, assign reviewers |
| [Bounded software checker](../scripts/verify_safety_bounds.py) and [evidence](../evaluation/safety-bounds-evidence.json) | Enumerate a finite domain exhaustively; check actual Python implementation against explicit invariants |
| [Traceability gate](../scripts/check_assurance.py), [tests](../tests/test_assurance.py), [bounded tests](../tests/test_safety_bounds.py) | Fail CI if required references disappear, a prohibited claim is entered or evidence changes without review |
| [Local Phase 7 evidence](../evaluation/assurance-evidence.json) and [hosted Phase 5–6 evidence](../evaluation/hosted-phase5-6-evidence.json) | Distinguish executed tests, selected tiers, dated baselines and acceptance decisions |

Catalog totals: 41 requirements, 30 software test-linked, 2 recorded evaluation target failures, 9 open. The forward traceability check confirms the declared paths and top-level test functions exist; it does not automatically infer test completeness, verify every branch of every requirement or certify physical behavior. Test references name test families (including parameterized cases). Browser and deep-learning tests are run by their separate CI tiers.

## Deployment topology

```mermaid
flowchart LR
    subgraph GH["GitHub (development / CI boundary)"]
        G["Source, version, requirements"] --> Q["Traceability + bounded checks + tests"]
        Q --> A["Reviewed CI artifacts"]
        Q -. "tagged tested main only" .-> R["GHCR + provenance workflow"]
    end
    subgraph Host["Local development host"]
        B["Browser / authenticated operator"] -->|"loopback only"| W
        subgraph C["Non-root, read-only root filesystem container"]
            W["Waitress + Flask"]
            S["Simulator → guarded decision → software response"]
            S --> W
            S --> V[("Named volume: SQLite + runtime data")]
            W --> V
            W --> H["Readiness (not hazard safety)"]
        end
        V --> K["Verified snapshot → protected off-volume copy"]
        K --> T["New-file restore / offline operator review"]
        R -. "after verified artifact publication" .-> C
    end
    X["Real device / external provider / camera"] -. "excluded from this profile" .-> C
```

The native development pipeline and module relationships are documented in [architecture](ARCHITECTURE.md); this diagram describes the packaged deployment boundary only. No external reverse proxy, TLS termination, production infrastructure or actual published image is assumed.

## Bounded verification method (and why it is not full formal certification)

The checker exercises the real `ResponseManager` with an independent three-state specification: enabled-accepted, shutdown-pending, shutdown-accepted. For each of two initial accepted states, it enumerates every length-four sequence over eight operations (critical/safe cycles with success/failure, explicit safe and warning reset, rejected enable or both commands). It checks attempted commands, adapter acceptance, latch state and reset results after each transition. This covers 8,192 full traces / 32,768 transitions, with repeated prefixes intentionally included; all shorter prefixes of those traces are covered. The fake adapter omits heartbeat and optional outputs. Pipeline-level freshness, concurrency, heartbeat and role tests are separate. It does not cover arbitrary sequences, all possible inputs, real timing, power loss, electrical feedback or adversarial hardware.

A second enumerator covers 128 combinations of the three model slots (missing, 0, 0.5, 1) and early-alarm flag, with a fixed benign valid reading under the default policy and a fresh engine. The property is no CRITICAL decision or RELAY_SHUTDOWN in that domain. This does not prove all AI/sensor combinations or transitions, nor safe handling of every model output or guard configuration.

The report stores operation alphabet, finite domain counts, zero discovered counterexamples, exact policy snapshot, and SHA-256 of LF-normalized UTF-8 source text for the bounded-check dependencies. On any mismatch the checker exits nonzero; review a deliberate change before regenerating. A discovered counterexample requires investigation, not evidence deletion or code changes that simply relax the checker.

## Reproduce and maintain (PowerShell)

```powershell
python -m pip install -r requirements-test.txt
python -m scripts.check_assurance
python -m scripts.verify_safety_bounds
python -m pytest -q tests/test_assurance.py tests/test_safety_bounds.py
python -m pytest -q -m "not slow and not deep_learning and not browser" --junitxml=test-results/phase7-core.xml --cov=src --cov-branch --cov-fail-under=75
python -m scripts.check_test_report test-results/phase7-core.xml
```

To add a requirement: choose stable SW/EV/FL ID; write measurable acceptance and implementation/test references in the catalog. For field or evaluation requirements use open/target_failed until independent evidence is reviewed; the schema deliberately forbids labeling such entries as test-linked. Inspect generated matrix diff after `python -m scripts.check_assurance --write`. For bounded source/spec changes, inspect counterexamples and source diffs before `python -m scripts.verify_safety_bounds --write`. Both commands are check-only in CI and cannot silently rewrite evidence.

## Verification and remaining gates

Local Python 3.12 selected core passed 386 cases with zero failures/skips (14 slow/deep-learning/browser cases deselected), 81.20% combined coverage; 11 added focused assurance tests pass. Hosted Phase 5 and 6 PR jobs were reviewed and merged in order. Phase 6 hosted evidence includes both Python versions, real Chromium fixtures, CPU TensorFlow, Uno source compile, Compose deployment and recovery, and PR smoke evaluation. PR smoke success is not full evaluation acceptance. Phase 7 hosted checks are separate. No hardware, real-data model training, full release evaluation or external deployment was performed during Phase 7. See [evidence](../evaluation/assurance-evidence.json).

Next: final software quality audit of exact merged source plus fresh CI artifacts; review open EV/FL acceptance items and evidence, assess the software prototype without inflating field readiness. No release tag, industrial certification or safety approval is implied.
