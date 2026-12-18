# Phase 4 — Software fault recovery and observable control

**Scope:** software-only FYP prototype. No calibrated sensor, physical actuator,
safety controller, electrical test, hardware-in-the-loop trial or certification
is established by this phase. Do not use the application as a production
machine interlock, emergency stop, certified detector or life-safety system.

## What we learned

A hazard decision, a software command, successful transfer to the local
adapter, receipt by firmware, and measured relay/contact state are different
things. A software latch records intent, not mechanical state. An HTTP 200,
serial write, or log message is not physical feedback. Independent
energy-isolation and safety controls are outside this project; for context,
see [OSHA hazardous-energy control](https://www.osha.gov/control-hazardous-energy)
and [HSE machinery safeguarding guidance](https://www.hse.gov.uk/work-equipment-machinery/).
These are general engineering references, not a statement of Pakistan legal
requirements or a certification claim.

## 1. Flow and changed responsibilities

```mermaid
flowchart TD
    A["Start"] --> B{"Real adapter?"}
    B -->|Yes| C["Latch off, request RELAY:0"]
    B -->|Simulation/replay| D["Software demo enable"]
    C --> E["Read, check age and faults"]
    D --> E
    E --> F{"Real input invalid or expired?"}
    F -->|Yes| G["Latch shutdown before ML processing"]
    F -->|No| H["Signals and decision engine"]
    G --> H
    H --> I["Shutdown first; retry pending shutdown"]
    I --> J["Buzzer and notifier independently"]
    J --> K["Persist readings, events and alerts"]
    K --> L{"Timely valid completed cycle?"}
    L -->|Enabled serial only| M["Refresh host heartbeat"]
    L --> N["Publish readiness and response status"]
    M --> N
    N --> E
    E -. exception .-> O["Invalidate reset, request shutdown"]
    K -. exception .-> O
    O --> P["Retry monitoring; stop after 20 consecutive runner errors"]
```

| File | Responsibility |
|---|---|
| `src/config.py` | Explicit prototype 2-second freshness budget. |
| `src/response.py` | Latch intent before send, prioritize shutdown, retry even if hazard level has cleared, isolate optional response failures. |
| `src/pipeline.py` | Real-mode startup disarmed; freshness, decision validity, serialization of cycle/re-arm, heartbeat after persistence, request shutdown on exception and stop. |
| `src/sensor_reader.py` | Invalid/partial serial frames are not healthy; finite write timeout and short-write rejection. Reading alone no longer sends heartbeat. |
| `src/ingest.py` | Monotonic queue receipt time, explicit stale fault, safe relay command coalescing, repeated shutdown and pending-arm expiry. |
| `src/runner.py` | Startup and first-cycle exception shutdown attempts, bounded consecutive failures, truthful audit logging, stall observation. |
| `src/dashboard/` | Admin reset checks the pipeline rather than mutable engine state; safety state in v1/legacy status, OpenAPI and UI. |
| `src/telemetry.py` | Allow canonical full `link:stale` fault without accepting stale sensor values. |
| `tests/test_fault_recovery.py` | Isolated fake clock, fake command sink, real in-memory SQLite and HTTP test client, injected exceptions. |

## 2. Recovery state machine

| State | Meaning | Next step |
|---|---|---|
| unknown | No accepted command has been recorded. | Real-mode start requests shutdown. |
| shutdown_pending | Off intent is latched; transport did not accept the command. | Retry on subsequent cycles, never clear it automatically. |
| shutdown_accepted | Adapter accepted the off command; actual device/contact state remains unknown. | Stay latched until eligible explicit admin reset. |
| arm_accepted | Adapter accepted enable; actual device/contact state remains unknown. | Monitor and attempt shutdown on fault/critical/exception. |

For real serial and HTTP startup the previous automatic enable was deliberately
removed. Console hardware mode now stays disarmed, because it has no admin
reset workflow. Simulation and offline replay still auto-arm their **software**
demo adapter. Re-arm requires a completed valid SAFE decision, no early
warning, no pending shutdown, current monitoring, a recent sample (2 seconds),
and no HTTP inhibit/unprocessed queue backlog. It is serialized with cycle I/O;
a busy cycle may refuse reset. Admin authorization and CSRF remain required.
There is no automatic re-energization after a fault. The dashboard is an operator request interface, not an independent physical reset or safety interlock.

## 3. Fault testing rather than real-machine testing

The test doubles intentionally raise exceptions on relay, buzzer, heartbeat
and notification calls; tests assert order and software acceptance. An
independent fake clock advances to exercise expiry without relying on sleep.
SQLite is in-memory and the controlled thread test verifies reset refusal
while a monitoring cycle is blocked. Do not run these experiments on powered
machinery.

```powershell
python -m pytest -q tests/test_fault_recovery.py tests/test_response.py tests/test_runner.py
python -m scripts.verify_replay
```

See the [Phase 3 learning guide](PHASE3_REPLAY_LEARNING.md) for the broader
selected regression command; include `tests/test_fault_recovery.py` as a
new argument. The replay matrix is intentionally refreshed for shutdown-first
action ordering; the input hashes and case summaries are unchanged.

### Local verification (18 December 2026)

Python 3.12.16: **316 selected tests passed, 0 failed, 0 skipped** (including
24 new fault-injection cases). Seven expensive model-training/evaluation tests
were deselected and the optional TensorFlow/deep-learning tests were not
included. A third-party AnyIO pytest deprecation warning was observed.
All eight replay cases matched across two complete passes (1,440 frames each);
six report digests changed intentionally, while input hashes and case summaries
did not. This local source-only test run is separate from hosted CI; firmware,
physical sensor readings, actuation, certification, and full C1–C5 acceptance
were not independently validated in this phase.

## 4. Timing and remaining limitations

- The 2-second host budget and stall observer (max of 5 seconds or four
  configured cycle periods) are prototype choices, **not** calibrated or
  guaranteed worst-case shutdown deadlines. A Python worker can block; a
  health check observes stalls but does not independently actuate. Serial
  firmware's existing 2.5-second watchdog source and ESP32 code were not
  changed or physically exercised in Phase 4.
- A serial receipt timestamp is not a sensor acquisition timestamp. HTTP
  receipt time is not a device timestamp or proof of device freshness. HTTP
  shutdown is queued/repeated, not acknowledged, and a new sample can arrive
  after the most recently evaluated sample. Transport reordering, lost
  responses, device reboot, replay attacks and independent watchdog behavior
  require a versioned authenticated device protocol and board-level validation.
- Buzzer and notifier requests are isolated; provider acceptance, queue drops,
  delivery to people and physical annunciation are not verified.
- Independent sensor corroboration for all shutdown classes, certified
  calibration, redundant shutdown channels, manual physical reset, circuit
  supervision, power-loss, EMI/environmental tests, field trials and
  independent safety review remain open. This phase does not change hazard
  thresholds, improve ML metrics or establish safe physical actuation.
- The existing legacy relay text is retained for clients; the dashboard shows
  explicit **unverified** command acceptance, and API consumers should use
  the `safety` object. Older clients must not equate it with hardware state.

**Defense explanation:** "We separate the decision, request, command acceptance
and real hardware feedback. Shutdown has priority; if writing fails, the
software stays latched and retries. Re-arm needs a fresh completed SAFE cycle,
and real links start disarmed. We injected software faults and verified
behavior without claiming real relay or electrical safety."
