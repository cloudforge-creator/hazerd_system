# Maintenance, incident response and release recovery (software demo only)

[Deployment and recovery instructions](../PHASE6_DEPLOYMENT_LEARNING.md) · [Release readiness](../RELEASE_READINESS.md) · [Requirements](TRACEABILITY.md)

**Applicability:** isolated rule-only container or controlled native software development. This runbook is not an emergency procedure, industrial safety operating instruction or physical reset authorization. In any actual hazard, follow the site's independent safety/emergency procedures and qualified personnel; do not rely on the prototype or its dashboard.

## Suggested roles and schedule (to be assigned; not completed approvals)

| Role | Responsibilities |
|---|---|
| Maintainer / on-call developer | CI, updates, version/digest inventory, defects and incident coordination |
| Demo operator | Observe local readiness, alerts and software logs; pause the demo when suspect |
| Data steward | Consent and privacy, backup retention, access and deletion policy |
| Independent reviewer / supervisor | Review traceability, limitations, unresolved critical findings and release decisions |
| Qualified site/electrical safety team (future) | Separate installation hazard analysis, physical safety design, calibration and approval |

At each demo start: confirm simulation mode, no real outputs/recipient configuration, local network binding, working sign-in, readiness and fresh simulated readings. Check recorded application and schema version. After each run: stop cleanly, preserve test logs, avoid committing private data. Before each update: review diffs and CI; use a unique verified backup off-volume; record previous image digest and config metadata, not secrets. Suggested weekly development review: investigate failed checks, disk usage and dependency advisories; test restore to a separate file. Retention intervals, incident response SLAs, actual alert recipients and responsibility assignments require owner approval. Deployment profile does not provision remote monitoring or automated backup retention.

## Triage and containment

| Trigger | Software demo action | Recovery evidence |
|---|---|---|
| Readiness 503, stalled monitoring, repeated exceptions | Stop demo and record timestamp, version, last completed cycle, error class and sanitized logs. Do not infer physical state. | Fresh valid cycle, current database, readiness, login and scenario smoke test |
| CRITICAL or shutdown pending | Show intended simulated hazard and command state; if unexpected, stop and reproduce offline. Never bypass a guard or claim physical feedback. | Reproduced exact inputs in deterministic replay, investigated root cause, regression test |
| DB failure, disk full, migration error | Stop writers; preserve failed DB and logs; never remove active WAL/journal or delete the volume. | Integrity/version verified new-file restore and isolated test; operator review before promotion |
| Credential exposure, unexpected user or configuration edit | Isolate the demo endpoint; revoke/rotate affected credentials outside Git; preserve audit records securely. Do not post secrets. | Approved identities/access, session invalidation, verified config and relevant security tests |
| Provider error | Keep demo providers disabled; inspect sanitized local request/error logs, do not repeatedly send real alerts. | Separate consented provider test and acknowledgement before real integration |
| Bad release or failed health after upgrade | Stop new instance; retain original data/volume and logs; revert only to previously verified compatible digest and pre-update copy. | Authenticated status, replay/restore validation, incident record and independent review |

## Incident record template

- Incident ID, start/detection/end time with zone; reporter and assigned owner.
- Scope (simulation/native/CI; never infer physical status), application commit/version and image digest; schema version and relevant settings digest.
- Observed behavior, expected requirement IDs, sanitized logs/replay ID, data affected, suspected exposure.
- Containment and evidence preservation; timeline; root cause and contributing factors.
- Corrective commit, regression test IDs, reviewed results, rollback or restoration decision, data loss if any.
- Reviewer decision and residual risks; closure criteria and follow-up owner/date.

Do not include passwords, provider tokens, biometric templates, private faces or recipient identifiers in a GitHub issue. If unauthorized disclosure is suspected, use the institution's appropriate reporting channel.

## Offline restoration and rollback

Use the [Phase 6 recovery workflow](../PHASE6_DEPLOYMENT_LEARNING.md#4-database-migrations-and-recovery), where the backup is consistent, digest verified and restored to a **new filename**. The operator must stop all writers and retain originals before any promotion; never overwrite the live database or use `docker compose down --volumes` to troubleshoot. Verify the intended application version against the isolated restored database and document possible data loss since the snapshot. For rollback, use a verified previously approved image digest, not a mutable tag. Avoid rollback until compatible schema and settings are confirmed. A restoration rehearsal has passed in isolated CI, not a physical or production recovery drill.

## Evidence-based approval

```mermaid
flowchart LR
    O["Observed fault"] --> I["Isolate demo / preserve evidence"]
    I --> R["Reproduce offline and classify"]
    R --> C["Fix or select compatible rollback"]
    C --> V["Verify relevant tests, readiness, data and settings"]
    V --> A{"Reviewer accepts residual risk?"}
    A -->|No| I
    A -->|Yes| D["Resume isolated demo; record follow-up"]
```

The [traceability matrix](TRACEABILITY.md) records open requirements. Do not close them with a successful build alone. Run `python -m scripts.check_assurance` and `python -m scripts.verify_safety_bounds` alongside the full CI matrix after relevant changes.
