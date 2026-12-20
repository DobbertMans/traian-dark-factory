# Tester Status — Stage 2

- **Stage:** stage-2 (Track: exposure)
- **Branch:** `seat/tester`
- **Base / Sync:** Merged `origin/main` @ `1251f64b358fcba4b1e233bc27189c474f14c1df` via `git merge --no-ff`.
- **Phase:** Stage 2 Black-Box Test Suite Written (Pending Merged `requirements.json` Cross-Check)
- **Done:**
  - Extracted 25 independent Stage 2 requirements (`REQ-S2-001`–`REQ-S2-025`) into `stages/stage-2/requirements_tester.json` (`4b7e3c864e14785a808cf2079f3195e32143f197`).
  - Updated Stage 1 regression modules in `stage-2/tests_blackbox/` (`conftest.py`, `test_contract_auth_validation.py`, `test_idempotency_transfer_concurrency.py`, `test_lifecycle_exposures_risk.py`, `test_plans_and_properties.py`) for Stage 2 `"ecosystem"` fields, `POST /yanks`, `POST /freezes`, `GET /dashboard`, and `--stage1-url`.
  - Added `stage-2/tests_blackbox/test_ecosystems_and_versions.py` covering ecosystem defaulting/isolation/sorting, `GET /exposures?ecosystem=...`, 64-char limit, exact grammars & ordering for `plain`, `wren`, `heron`, `crane`, version equivalence, and original version text preservation.
  - Added `stage-2/tests_blackbox/test_yanks_freezes_and_slot_sharing.py` covering `POST /yanks`, `POST /freezes`, inclusive freeze ranges, concurrent idempotency, and multi-ecosystem slot sharing + Rule 3/4 plan checks.
  - Added `stage-2/tests_blackbox/test_stage1_upgrade_and_dashboard.py` covering Stage 1 -> Stage 2 `POST /_test/import` (including verbatim Stage 1 idempotency replay), Stage 2 `crash_parallel_probe.py` restart persistence, HTTP self-contained `GET /dashboard` checks, and Playwright browser UI/viewport (`375x812`, `1440x900`) tests.
  - Syntax-checked all `stage-2/tests_blackbox/*.py` modules via `python3 -m py_compile` (`PY_COMPILE_OK`).
- **In Progress:**
  - Awaiting merged `stages/stage-2/requirements.json` and Stage 2 bootstrap/services on `main` to cross-check and execute live verification.
- **Next Step:**
  - Merge `origin/main` once `stages/stage-2/requirements.json` is merged, cross-check every merged clause against `stage-2/tests_blackbox/`, and hand off for branch review.
- **Test Coverage:** Full Stage 1 regression + Stage 2 coverage across 7 black-box test modules in `stage-2/tests_blackbox/` (run via `pytest stage-2/tests_blackbox --base-url <url> [--restart-cmd <cmd>] [--stage1-url <url>]`).
