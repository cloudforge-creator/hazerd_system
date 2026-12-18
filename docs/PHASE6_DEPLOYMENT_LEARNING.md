# Phase 6 — Packaging, deployment, database recovery and release lifecycle

[Back to README](../README.md) · [Deployment reference](DEPLOY.md) · [API and database](API_AND_DATABASE.md)

**Scope:** version 0.6.0 is an academic **simulation-only, rule-only deployment profile**, not a production safety system. It intentionally excludes camera access, trained model artifacts, external message providers and real device control. The existing development CLI remains available for separate model experiments. This is not a change to the decision thresholds or a solution to the model acceptance gaps.

## 1. How a deployment fits together

```mermaid
flowchart TD
    G["Git commit / version"] --> C["CI: core, ML, browser, firmware, container"]
    C --> W["Package: Python wheel"]
    W --> I["Non-root Linux amd64 image"]
    I --> S["Compose: isolated simulator and Waitress"]
    O["Local operator browser"] -->|"127.0.0.1:5000"| S
    S --> M["Transactional schema migration"]
    M --> V[("Persistent SQLite and runtime settings volume")]
    S --> H["/readyz: fresh valid cycle + storage"]
    V --> B["Verified online backup + SHA-256"]
    B --> R["Restore to a new file; offline operator promotion"]
    C -->|"version tag + successful main CI"| P["GHCR image digest and build provenance"]
```

| File | Responsibility |
|---|---|
| [pyproject.toml](../pyproject.toml), [VERSION](../VERSION), [src/version.py](../src/version.py) | Installable distribution, two CLI entry points and application version |
| [requirements-deploy.txt](../requirements-deploy.txt), [requirements-deploy.lock](../requirements-deploy.lock) | Direct dependency inputs and 24 exact transitive wheel versions/hashes for Linux amd64 Python 3.12 |
| [Dockerfile](../Dockerfile), [.dockerignore](../.dockerignore) | Minimal build context; install hash-checked runtime; package code; non-root runtime |
| [compose.yml](../compose.yml), [compose.secrets.yml](../compose.secrets.yml) | Loopback port, persistent named volume, read-only root, dropped capabilities, optional file-based secret |
| [src/deployment.py](../src/deployment.py) | Typed environment validation and simulation-only launch; graceful SIGTERM |
| [src/migrations.py](../src/migrations.py), [src/storage.py](../src/storage.py) | Versioned SQLite changes and database readiness |
| [src/db_admin.py](../src/db_admin.py) | Online snapshot, verification and safe new-file restore |
| [src/dashboard/api.py](../src/dashboard/api.py) | Operational liveness/readiness routes, distinct from hazard state |
| [scripts/smoke_deploy.py](../scripts/smoke_deploy.py), [tests/test_deployment.py](../tests/test_deployment.py) | HTTP login/status, migration, backup, recovery, configuration and restart tests |
| [.github/workflows/ci.yml](../.github/workflows/ci.yml), [.github/workflows/release.yml](../.github/workflows/release.yml) | Container acceptance job and gated artifact build/publish/provenance |

**Why package?** A wheel bundles Python modules, dashboard HTML/CSS/JS and API/telemetry schemas. It can execute outside the source checkout. **Why containerize?** The image standardizes the runtime; the volume separates mutable data from the replaceable image. **Why lock dependencies?** Exact versions and hashes constrain the downloaded runtime wheels. The Docker base tag, builder tools and platform are not fully pinned: this is not a bit-for-bit reproducible build, nor a vulnerability-free guarantee.

## 2. Run locally (Windows Docker Desktop, Linux container mode)

From the repository root, after installing Docker with Compose v2:

```powershell
docker compose config --quiet
docker compose up --build -d --wait
docker compose exec hazard python -m src.users --db /app/data/hazard.db add admin --role admin
docker compose ps
curl.exe http://127.0.0.1:5000/readyz
```

Open http://127.0.0.1:5000 and sign in with your newly chosen password. Do not create another admin on every start. Inspect logs with `docker compose logs -f hazard` (Ctrl+C stops log viewing only). Stop the application with `docker compose stop`; use `docker compose up -d --wait` to restart. Do **not** use `docker compose down --volumes` on local data: that removes the named volume. CI uses this destructive option only against its isolated fixture.

| Setting | Default / meaning |
|---|---|
| HAZARD_MODE | simulation; any other deployment mode rejected |
| HAZARD_SCENARIO | normal; choose an existing simulator scenario |
| HAZARD_SEED | 42; deterministic simulator seed |
| HAZARD_HOST_PORT | 5000, loopback host port; change if another local service uses it |
| HAZARD_BIND_HOST / HAZARD_WEB_PORT | 0.0.0.0 / 5000 inside the container; native entry point defaults to loopback |
| HAZARD_DATA_DIR | /app/data inside image; stores DB, settings, CSV and default local session secret |
| HAZARD_SECURE_COOKIE | false for the loopback HTTP demo; true only behind an independently configured HTTPS endpoint |

Compose reads overrides from shell variables or an operator environment file (see [deploy.env.example](../deploy.env.example)). `hazard-prototype config` prints non-secret validated configuration. The default generated session secret is held in the persistent private data directory. Secrets must have 32–4096 characters; if using an existing short secret, rotate it deliberately and expect sessions to require sign-in again. Alternatively supply an operator-managed file, outside the repository, readable by UID 10001 (check Docker Desktop file permissions). Set HAZARD_SECRET_PATH to that file and use:

```powershell
docker compose -f compose.yml -f compose.secrets.yml up -d --wait
```

Do not commit the file or print the secret. Native development also supports HAZARD_SECRET or HAZARD_SECRET_FILE, but not both. The default container deliberately has no external notification or hardware credentials. Network access stays loopback; this repo does not provision a TLS reverse proxy, remote monitoring, or a managed secrets service.

## 3. Liveness vs readiness vs hazard state

- `GET /healthz` or `/api/v1/health` indicates whether the runner is running and not stalled.
- `GET /readyz` or `/api/v1/readiness` additionally requires a fresh, valid completed monitoring cycle and a usable current-version SQLite connection. Startup, invalid readings, stale cycles or database unavailable → HTTP 503. Ready → HTTP 200.
- A ready system may report CRITICAL hazard conditions. Readiness is **not** a safety indication or actuator acknowledgement. Compose uses readiness for its container health status; restart policy only restarts a process that exits, not every unhealthy container.

The public operational endpoints return minimal status. Authenticated alerts/status remain separate. The deployment profile does not provide an external availability SLA.

## 4. Database migrations and recovery

SQLite `PRAGMA user_version` controls migration:
- 0: old/unversioned project DB or new empty file.
- 1: initial application tables.
- 2: session revision (`users.auth_epoch`), the current schema. A legacy database already having the column is adopted without recreating rows.

The migration opens an immediate transaction, modifies and validates the schema, commits version and schema together, and rolls back on error. Newer/unsupported versions are rejected rather than overwritten. There is no automatic downgrade. Back up before upgrading.

**Backup:** unlike copying a running WAL-mode DB file, the SQLite online backup API makes a consistent snapshot. The CLI checks integrity, schema/version, computes SHA-256 and publishes a new standalone file without overwriting an existing destination. Backup does not cover CSV, runtime policy, zones, external secret files or model artifacts; preserve those separately as needed and protect them as private data.

```powershell
docker compose exec hazard hazard-db backup --source /app/data/hazard.db --out /app/data/backups/demo-20261218.db
docker compose exec hazard hazard-db verify --source /app/data/backups/demo-20261218.db
docker compose cp hazard:/app/data/backups/demo-20261218.db ./demo-20261218.db
```

Use a fresh unique filename every backup. Retain the JSON-reported SHA-256 in a protected record separate from the file, and secure the copied database (password hashes and possibly personnel information). The checksum detects mismatches against a trusted digest, not tampering if both file and digest are replaced. Keep an independent backup outside the volume and establish a retention schedule.

**Test restore:** replace the placeholder with the previously recorded digest. Restoring to a new name does not replace the live DB.

```powershell
docker compose exec hazard hazard-db restore --source /app/data/backups/demo-20261218.db --out /app/data/hazard-restored.db --sha256 <recorded-digest>
```

For actual rollback, stop the entire service, keep the original volume and original DB/settings, verify no writer/SQLite sidecars remain, and validate the restored DB on a separate copy/isolated environment with the intended application version. Only then have the operator promote that verified file to the configured database path, preserving the original with a unique name. If WAL/SHM/journal files remain, investigate with SQLite; never delete active journals. A failed promotion must leave the original recoverable. No destructive automatic promotion is provided. The snapshot publication requires hard-link support and operator-controlled destination directories; network filesystems may be unsuitable. Process-level atomic no-overwrite does not guarantee storage durability across power loss.

## 5. Release and rollback procedure

1. Review and merge a PR only after hosted CI succeeds. Verify the exact main-commit **push** workflow (which runs full C1–C5, unlike PR smoke).
2. Update version coherently and review the evidence/known blockers. For a prototype artifact, a maintainer may create `v<VERSION>` on that tested main commit. No release tag is created by Phase 6 development.
3. The release workflow checks tag/version match, main ancestry and successful push CI. It builds/publishes a Linux amd64 GHCR image with source/version/revision labels and GitHub build provenance; saves its immutable digest.
4. Verify the provenance using GitHub CLI, e.g. `gh attestation verify oci://ghcr.io/cloudforge-creator/hazerd_system@sha256:<digest> --repo cloudforge-creator/hazerd_system`. A tag alone is not an integrity guarantee. If registry access or attestation is unsupported/fails, do not promote the build. This is build provenance, not functional-safety certification.
5. Before upgrade, record previous image digest, take a verified off-volume backup, and preserve settings. Stop the service. Set HAZARD_IMAGE to the approved immutable image reference, then `docker compose pull hazard` and `docker compose up --no-build -d --wait`. Check login, readiness, recent readings and logs. Do not assume a local source build equals the remote release.
6. If checks fail, stop the new image, preserve logs and the new database, investigate. Restore the **pre-upgrade** snapshot using the isolated procedure above (data since backup may be lost), use the previous verified compatible image digest, and verify health/login again. Do not run older application code against a newer database blindly. Document the incident, timings, change/rollback decision and any data loss.

Release-image publishing and verification require appropriate GitHub/registry permissions. A successful CI run is not a claim that old C1–C5 thresholds have all been met. Outstanding ML/hardware gates remain in [release readiness](RELEASE_READINESS.md).

## 6. Verification and learning exercise

```powershell
python -m pip install -r requirements-test.txt
python -m pytest -q tests/test_deployment.py tests/test_api_v1.py tests/test_security_regressions.py
python -m scripts.verify_replay
```

Test an old database copy, a digest mismatch and a refused existing destination before relying on backups. Observe that a restart keeps the same user but resets the simulator's cycle counter. Compare readiness with CRITICAL status during a simulated hazard, and explain why an operational health check cannot prove physical safety.

The POSIX SIGTERM integration test applies on Linux (including container CI); native Windows can run the other tests, but that test is specifically skipped there. The new CI container job exercises real Docker startup, readiness, HTTP authentication, non-root UID, online backup, restore and restart on a fresh fixture. See [phase evidence](../evaluation/deployment-evidence.json) for the actual evidence and limitations. Container and release workflows need successful hosted execution before reporting them as verified.

## References

- [SQLite online backup API (Python)](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup)
- [Docker Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets/)
- [GitHub Actions artifact attestations](https://docs.github.com/en/actions/security-for-github-actions/using-artifact-attestations/using-artifact-attestations-to-establish-provenance-for-builds)
