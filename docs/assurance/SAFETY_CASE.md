# Prototype software assurance and preliminary failure-mode register

**Scope:** This is an engineering evidence argument for academic software, not a safety case accepted by a regulator, an assessed safety integrity level, a quantified risk assessment, or permission to connect equipment. The actual field system, protection design and acceptable risk are not specified or validated. Do not induce hazards or conduct unsupervised electrical tests for this FYP.

## Assurance argument

```mermaid
flowchart TD
    A["Claim: software behaviors are traceable and tested in the defined prototype scope"]
    A --> B["Input and decision integrity (SW-001–006)"]
    A --> C["Command and recovery integrity (SW-007–012)"]
    A --> D["Operational, access and data integrity (SW-013–030)"]
    B --> E["Unit, generated and bounded input cases"]
    C --> F["Fault injection and finite command trace enumeration"]
    D --> G["API, browser, database, package and container checks"]
    A -. "does not establish" .-> H["Field readiness (EV-001–005, FL-001–006): OPEN"]
    H --> I["Representative validation + qualified independent safety assessment"]
```

The [requirements catalog](requirements.json) and [traceability matrix](TRACEABILITY.md) define the requirement IDs, code paths, test families, dated evidence and criteria. Test-linked status requires real repository paths and test functions, but is not a proof of completeness. Any discrepancy between code, test or acceptance criteria blocks the affected claim. Maintain independent installation protections outside this prototype.

## Command-state model (software only)

```mermaid
stateDiagram-v2
    [*] --> ShutdownPending: manual adapter startup / request
    ShutdownPending --> ShutdownAccepted: adapter accepts RELAY:0
    ShutdownPending --> ShutdownPending: transport failure / retry
    ShutdownAccepted --> ShutdownAccepted: calm cycle alone
    ShutdownAccepted --> EnabledAccepted: explicit eligible reset and adapter accepts RELAY:1
    EnabledAccepted --> ShutdownPending: shutdown intent
    ShutdownAccepted --> ShutdownPending: failed enable and failed fallback shutdown
    ShutdownAccepted --> ShutdownAccepted: failed enable and accepted fallback shutdown
```

Accepted means the **software adapter accepted the command**, not confirmed contact position or load state. Low-level `ResponseManager.reset_latch` checks level and pending state; the pipeline and dashboard separately enforce freshness, adapter inhibit, pending input, authorization and manual reset. Simulator startup may enable a **simulated** relay automatically; real adapters request shutdown at startup. The finite checker exercises both accepted initial states, not electrical power.

## Preliminary failure modes (qualitative, not measured probabilities)

Priority here indicates verification urgency, not a numerical risk priority number or a safety integrity rating. Occurrence and detectability are unknown until representative field data is available.

| Ref | Failure / effect | Current software mitigation and detection | Residual gap / closure | Prototype priority |
|---|---|---|---|---|
| FM-01 | Missing, invalid or saturated reading; hidden hazard or false alarm | Explicit faults; usable other fields retained; manual-arm invalid/delayed input requests shutdown (SW-001, 006, 010) | Calibration, stuck-in-range diagnostics and independent channels (FL-001, 002) | Critical |
| FM-02 | Drift or wrong units; threshold mismatch | Range parsing and typed policy; documented ADC vs physical units | Reference calibration with actual sensor tolerance and independent labels (FL-001, EV-003) | Critical |
| FM-03 | ML false positive/negative, stale artifact or camera occlusion | CNN/ML-only cap; rule floor; missing-model handling, bounded check (SW-003, 004, 029) | Representative camera/device holdout; model drift/freshness controls (EV-001–003) | High |
| FM-04 | Single gas spike or threshold oscillation | Gas persistence, hysteresis (SW-005, 006) | Real response latency and false shutdown tests; synthetic rare-case uncertainty (EV-004) | High |
| FM-05 | Relay command lost or misreported | Intent latch, retry, acceptance labels (SW-007, 008, 012) | No actual actuator acknowledgement; independent electrical design and verification (FL-002, 003) | Critical |
| FM-06 | Host stall, stale queue, link loss or power failure | Stale enable expiry, health, heartbeat behavior and source watchdog (SW-009–012) | Hardware watchdog polarity, power-loss and timing validation; HTTP command transport not redundant (FL-003) | Critical |
| FM-07 | Unsafe or unauthorized manual re-arm | Fresh completed SAFE cycle; current admin/CSRF checks; lock (SW-009, 015, 016) | Confirm actual field reset procedure independent of dashboard and protection hardware (FL-003) | Critical |
| FM-08 | Provider outage, queue full or alert not received | Local log/event, provider isolation, bounded asynchronous queue (SW-020) | Actual delivery/acknowledgement and independent alarm path (EV-005, FL-003) | High |
| FM-09 | Storage, disk full, migration or corruption | Fault handling, transactional migration, verified snapshot, readiness (SW-010, 023–025) | Retention/monitoring and actual recovery drill incl. power-loss behavior (FL-005) | High |
| FM-10 | Unauthorized access, session replay or config tampering | Role, revision, CSRF, bounds and local binding (SW-014–017, 026–028) | External security review/TLS/secret rotation and audit retention (FL-005) | High |
| FM-11 | Camera/personnel identity or stale occupancy error | Consent, purge, stale expiration (SW-021, 022) | Real-camera false-accept/reject and privacy review (FL-006); never substitute identity for protection | High |
| FM-12 | Release mismatch or failed upgrade | CI gating, immutable reference/provenance workflow, backup and rollback guide (SW-023, 024, 026, 030) | Published attested image and restoration rehearsal (FL-005) | High |

**Independent corroboration gap:** a usable flame signal can cause immediate CRITICAL; sustained gas or high temperature can also independently reach CRITICAL. Fault-handling may request shutdown regardless of hazard classification. Neither repeated observations from one sensor nor RF features derived from that sensor constitute a second independent channel. Do not require a particular corroboration policy or modify protection delays without a qualified hazard analysis. FL-002 remains open.

## Calibration and tolerance record (unfilled; no invented values)

| Channel | Software representation | Must be measured and recorded by qualified team |
|---|---|---|
| MQ-2 / gas ADC | Raw 10-bit ADC (not ppm or certified exposure) | Device ID, response to traceable references, cross-sensitivity, drift, warmup/stability, uncertainty, approved operating range and threshold rationale |
| Temperature/humidity | Numeric °C and relative humidity; range validation is parser validation | Sensor/reference IDs, uncertainty over intended conditions, installation effects, rate/sampling accuracy, approved thresholds |
| Flame | Binary indication | Sensor detection coverage and interference, false-positive/negative behavior, diagnostics, independent protection and approved acceptance criteria |
| Camera | Model probabilities and optional personnel tracks | Camera/environment IDs, labelled independent holdout, image conditions, calibration/false alarms, privacy consent |
| Relay/buzzer | Software command intent / adapter acceptance | Actual circuit design, de-energized state, feedback, alarm supervision, watchdog and authorized recovery requirements |

Record date, operator, instrument/calibration certificate, conditions, raw data and uncertainty, approved limits, deviations, sign-off and revalidation schedule. Leave measured tolerances and acceptance limits **TBD until evidence exists**. No physical calibration performed in Phase 7.

## Reference frameworks

The IEC [functional safety FAQ](https://iec.ch/functional-safety/faq) describes hazard-analysis-driven assessment and the scope of IEC 61508. NIST [SP 800-218 SSDF](https://csrc.nist.gov/pubs/sp/800/218/final) gives secure development practices. These inform review questions only; neither conformance, applicability to a specific installation, nor certification has been established. Independent qualified review is a separate acceptance gate.
