# Phase 5 — Testing, CI quality gates and security regression

## 1. What changed and why

Previously the CI job used Python 3.10 and optional dependencies could trigger
module-level skips. For example, a missing TensorFlow import skipped the
entire deep-learning test file, including its CPU-only stub/data tests.
The project now has explicit test tiers with required dependencies and
nonempty, zero-skip JUnit gates. The default core test selection deliberately
deselects browser and TensorFlow integration tests; **CI runs both separately**.
Do not count deselected cases as passed.

```mermaid
flowchart TD
    A["Pull request / main push"] --> B["Core Python 3.10"]
    A --> C["Core Python 3.12"]
    A --> D["CPU TensorFlow integration"]
    A --> E["Chromium dashboard workflows"]
    A --> F["Arduino Uno compilation"]
    B --> G["JUnit gate + coverage floor"]
    C --> G
    D --> H["JUnit zero-skip gate"]
    E --> H
    G --> I["Synthetic C1-C5 evaluation"]
    H --> I
    I --> J["Upload evidence"]
    F --> J
```

| File | Purpose |
|---|---|
| `.github/workflows/ci.yml` | Python matrix, browser and TensorFlow jobs, coverage and JUnit artifacts, evaluation dependency gates. |
| `requirements-test*.txt` | Explicit installation profiles; headless OpenCV for CPU image tests. |
| `pytest.ini` | Strict markers, strict unexpected-pass policy, default core tier. |
| `tests/conftest.py` | Restore live policy around every test; test fixtures release storage and camera resources. |
| `scripts/check_test_report.py` | Fail if JUnit evidence is missing, malformed, empty, skipped, failed or errored. |
| `tests/test_properties.py` | Hypothesis generated sensor/score invariants and latch behavior across command failures. |
| `tests/test_browser_workflows.py` | Real Chromium with loopback server, simulated readings and in-memory DB: login, live status, alert acknowledgement, critical reset refusal, eligible reset, permissions and account disable. |
| `tests/test_security_regressions.py` | Current-account authorization, cookie integrity, revocation, invalid CSRF and redirect input, additive database migration. |

The core jobs measure all application modules under `src` with branches
enabled. The initial quality gate is 75% combined coverage, not a declaration
that the remaining code is unsafe or that covered code is correct. Coverage,
fault injection and model metrics are different forms of evidence.

## 2. Run the tests

Use a clean test venv to avoid installing both OpenCV wheel variants at once.
Python 3.10 and 3.12 are the configured CI environments.

```powershell
python -m pip install -r requirements-test.txt
python -m pytest -q --junitxml=test-results/core.xml --cov=src --cov-branch --cov-report=term --cov-fail-under=75
python -m scripts.check_test_report test-results/core.xml
```

For faster local iteration (explicitly not the full core suite):

```powershell
python -m pytest -q -m "not slow and not deep_learning and not browser"
python -m pytest -q tests/test_security_regressions.py tests/test_properties.py tests/test_quality_gate.py
```

The complete CI core tier includes slow synthetic training and evaluation cases. TensorFlow 2.18 and Keras 3.12.0 are pinned together for the existing NumPy 1.26 environment. During Phase 5 the unbounded Keras resolver installed 3.16.0, which produced `ValueError: NoneType copy mode not allowed` during model saving in four integration tests. This is a dependency compatibility issue, not a new accuracy result; the test and runtime requirements now specify the compatible version. Load only trusted model artifacts.
The other two tiers use their own dependency profiles:

```powershell
python -m pip install -r requirements-test-dl.txt
python -m pytest -q -m deep_learning --junitxml=test-results/deep-learning.xml
python -m scripts.check_test_report test-results/deep-learning.xml

python -m pip install -r requirements-test-browser.txt
python -m playwright install chromium
python -m pytest -q -m browser --junitxml=test-results/browser.xml
python -m scripts.check_test_report test-results/browser.xml
```

Linux CI installs Chromium system dependencies using
`python -m playwright install --with-deps chromium`. See
[Playwright browser setup](https://playwright.dev/python/docs/browsers)
and [GitHub Actions job matrices](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/run-job-variations).

## 3. Security learning: authentication is not authorization

A correctly signed cookie only proves that the server previously issued it.
It cannot prove that the account remains enabled, that the password is still
current, or that the current role still permits an action.

- `src/users.py` computes a keyed opaque account-session tag including user
  ID, role, hashed credential and persisted revision (`auth_epoch`).
  No password hash is stored in the browser cookie.
- `src/dashboard/__init__.py` compares the tag to the current active account
  before protected views; invalid or superseded sessions are cleared.
  The current authenticated role governs admin actions.
- Role changes, password changes and account enable/disable all increment the
  revision in the same SQLite update. A disabled then re-enabled account does
  not revive old cookies.
- `src/storage.py` adds a missing column with an explicit transaction,
  preserving prior users. Existing cookies without the revision are refused.
  Stop the service and back up databases before applying updates.
- Invalid Unicode CSRF input now produces rejection rather than a digest
  comparison exception. Login redirects reject external/protocol-relative,
  backslash and control-character destinations.

This follows the principle of checking current authorization on protected
requests ([OWASP Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html)).
It does not provide a full penetration test, a distributed session store,
revocation of already executing requests, TLS deployment, secret rotation,
or a production-grade identity service.

## 4. Local core verification (18 December 2026)

Python 3.12.16: **349 selected core tests passed, 0 failed, 0 skipped**.
Fourteen tests were explicitly deselected (seven slow model/evaluation cases,
five CPU TensorFlow cases, two browser workflows); the other tiers are
reported separately. The JUnit report validator passed. With branch coverage
enabled, combined application coverage was **80.22%**, above the 75% floor
(2,680/3,262 source statements; 678/924 branches). The earlier selected run
also passed before the final account-revision migration and fixture cleanup.
All eight deterministic replay report/input digests remained the same.
The actual CPU TensorFlow suite passed **5/5** after pinning TensorFlow CPU 2.18.0 / Keras 3.12.0 / NumPy 1.26.4 (zero failures or skips in the final run). Combined unique local passes: 354, with seven slower training/evaluation cases and two browser cases not executed. These are tiny synthetic integration fixtures, not tests of the omitted repository model binaries. See [machine-readable evidence](../evaluation/software-test-evidence.json).

Browser cases were collected, but the local Chromium executable was absent
and its official download failed. They are configured in the hosted job,
not locally passed. Python 3.10 is also hosted verification, not a local result.

## 5. Limits

Property-based tests run deterministic generated examples against software,
not calibrated physical sensors. Browser tests exercise actual Chromium
against a localhost fixture, not live devices. TensorFlow tests train on
tiny synthetic fixtures for integration compatibility, not in-domain ML
accuracy. Firmware compilation is not hardware-in-the-loop validation.
Real device trials, independent shutdown feedback, certification, signed
releases and operational deployment are still separate work.

**Defense explanation:** "We replaced implicit dependency skips with explicit
test levels, configured core tests across two Python versions in CI, and report
coverage and JUnit outcomes. Generated inputs test invariant behavior instead
of only handpicked examples. We added browser workflows and now revalidate
account permissions per request so old sessions lose access after changes."
