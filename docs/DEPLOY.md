# Running and deploying

[Back to README](../README.md) · [API and database](API_AND_DATABASE.md) · [Notification setup](NOTIFICATIONS.md)

The supported and verified scope is the software/simulator, with optional vision and provider adapters. This is not a production safety installation. Run only in a controlled environment; do not connect real machinery or rely on this prototype for safety. Physical validation requires an appropriate independently supervised test setting.

## Packaged simulation / container deployment

Follow the [Phase 6 deployment guide](PHASE6_DEPLOYMENT_LEARNING.md) for Docker Compose, validated environment variables, private secret files, persistent volumes, readiness, online backup and rollback. The packaged profile is simulation-only and rules-only; native development modes below remain separate.

## Demo modes (PowerShell)

From the repository root in an activated Python 3.10 venv:

| Goal | Command |
|---|---|
| Console simulation | `python -m src.main --sim --scenario gas_leak --duration 40 --no-notify` |
| Dashboard | `python -m src.main --sim --scenario gas_leak --dashboard --no-notify` |
| Windows launcher | `.\scripts\run_dashboard.bat --sim --scenario gas_leak --no-notify` |
| Camera and people | `python -m src.main --sim --scenario normal --dashboard --camera 0 --people --no-notify` |
| Recorded camera input | `python -m src.main --sim --scenario normal --dashboard --camera demo_video.mp4 --no-notify` (provide video locally) |
| Alternate local database | `python -m src.main --sim --dashboard --db data/demo.db --no-notify`; create users in the same file first |

Create a dashboard user first: `python -m src.users add admin --role admin`. For an alternate database: `python -m src.users --db data/demo.db add admin --role admin`. Do not repeatedly create the same username. The default address is http://127.0.0.1:5000 . Stop one run before starting another with the same port.

Optional camera/face features: `python -m pip install -r requirements-ml.txt` and see [personnel setup](PERSONNEL.md). The repository includes portable fire CNN weights and metadata; training is not required just to reconstruct that model. Check startup model status instead of assuming any model is active. Real camera and personnel accuracy are unverified.

## Offline deterministic replay

Use `python -m src.replay record --scenario gas_leak --seed 2026 --out data/replay/input.json`, then `python -m src.replay run --input data/replay/input.json --out data/replay/report.json`. With a repeat run, pass `--expect data/replay/report.json` and a new output filename. This is separate from the live CLI and has no device, network notification, camera, or production database access. See [Phase 3 replay learning](PHASE3_REPLAY_LEARNING.md) for CSV import, validation and limitations. Keep real recordings private.

## Device modes (planned/supervised hardware validation only)

- The Uno interface uses `--port COM3` (replace with the existing port); serial reader sends HEARTBEAT on valid readings and the firmware source checks a 2.5-second timeout. The firmware is compiled in CI, not uploaded or electrically tested.
- The ESP32 interface uses `--http-ingest --dashboard` and a separately generated random `HAZARD_DEVICE_KEY` of at least 16 characters. The existing firmware uses the same key to POST to `/api/ingest`; the shared versioned endpoint `/api/v1/ingest` is available for new clients; commands arrive with replies and are not confirmed actuator state. The ESP32 sketch is not validated on a board.
- Device input must not share a production machine or actuate real loads until supervised validation and separate safety controls are established. Hardware mode does not fall back to the simulator. See [hardware planning](HARDWARE.md) for scope and [device API](API_AND_DATABASE.md#device-ingestion) for protocol.

## Notifications

See [independent Gmail, WhatsApp, both and other channels](NOTIFICATIONS.md). For the default common config, copy `data/notifications.example.json` to `data/notifications.json` and provide provider credentials in the environment. For individual modes use an explicit `--notify-config` path. By default provider credentials/config might be absent; the local log notifier still records requests. Keep provider flags off with `--no-notify` during routine simulations. The dashboard test button queues a real provider request if configured; only use consenting recipients.

## Operational behavior and access

- Startup or the first monitoring exception triggers a shutdown command attempt; 20 consecutive errors stop the runner. Health detects a stalled runner (5 seconds or four configured cycles, whichever is longer), not field safety. No physical relay acknowledgement is implemented.
- Serial and HTTP modes start disarmed. Admin re-arm requires a fresh completed SAFE cycle, no early warning or sensor fault, accepted shutdown command, and no pending HTTP readings or transport inhibit. The host freshness budget is 2 seconds, selected for prototype experiments, not validated safety timing. Console hardware mode remains disarmed. A displayed relay command is not physical feedback.
- Default bind is `127.0.0.1:5000` (plain HTTP). Do not expose directly to the Internet. If remote development access is essential, use a correctly configured TLS reverse proxy or VPN and restricted network permissions, with session/security review.
- Use configured admin and viewer accounts rather than sharing credentials. Never include the session key or notification credentials in screenshots.
- The SQLite database contains user password hashes, events and potentially biometric templates; protect it and backups. Use the verified SQLite online backup CLI in the Phase 6 guide; stop the dashboard before any offline file promotion. Also protect `data/runtime_config.json`, `data/zones.json`, the local notification JSONs and `data/secret_key` or externally provided `HAZARD_SECRET`. These settings are not all in SQLite.
- The dashboard runner prunes old sensor readings; CSV, alerts/other log retention are separate. Monitor disk use.

## FYP software demonstration checklist

- [ ] Prepare a fresh/isolated demo database and administrator; no real recipient config required.
- [ ] Run normal simulation, verify readings/SAFE, confirm `/healthz` and current model status.
- [ ] Start gas-leak, overheat or fire simulation separately; observe warning/critical transitions, software shutdown latch and events. Do not trigger real messages or physical loads.
- [ ] Show alert acknowledgment, viewer/admin permissions, logs and config validation using the UI. Request re-arm only after a fresh completed SAFE cycle; verify refusal with stale or invalid input.
- [ ] Optionally show live camera or consented recorded footage and explain CNN corroboration and research LSTM boundary; face recognition requires consent.
- [ ] Open `/api/v1/status` and `/api/v1/history?n=10` while signed in; inspect the demo SQLite file read-only.
- [ ] Present the dated evaluation results, failed C2 target, model limitations and software-only scope. Do not describe CI compile as physical testing.
- [ ] Capture genuine screenshots of this demonstration if needed for a report; avoid exposing faces, names, credentials or private alerts. No fabricated screenshots are supplied.

## Updating a local Git checkout

Stop the dashboard, preserve/backup local data and review local changes first.

```powershell
git status
git pull --ff-only origin main
python -m pip install -r requirements-test.txt
python -m pytest -q
```

Use a clean test virtual environment (headless OpenCV in the test profile, not both OpenCV wheel variants). For all CI tiers see [Phase 5 guide](PHASE5_TESTING_LEARNING.md). Transactional versioned migrations run at database open and preserve existing accounts; stop the service and back up the SQLite database before updating. Existing cookies without the new revision will require sign-in again. Optional extras may need reinstalling when dependencies change. Do not overwrite local settings or retrain models unless intended. The ZIP download is a snapshot without Git history; cloning is preferable if future updates are expected.
