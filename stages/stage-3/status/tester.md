# Tester Status — Stage 3

- **Stage:** stage-3 (Track: exposure)
- **Branch:** `seat/tester`
- **Base / Sync:** Merged `origin/main` @ `dc44aa61fcae1e7da09454718dac0e7ffaeaf4d0` (`stages/stage-3/requirements.json`, 33 merged requirements) via `git merge --no-ff`.
- **Phase:** Stage 3 Black-Box Test Suite Complete & Ready for Review
- **Done:**
  - Extracted 15 independent Stage 3 requirements (`REQ-S3-001`–`REQ-S3-015`) into `stages/stage-3/requirements_tester.json` (`93a89466c3e98a1b8fa1177a516619ba90b90273`).
  - Merged `origin/main` @ `dc44aa61fcae1e7da09454718dac0e7ffaeaf4d0` containing `stages/stage-3/requirements.json` (33 clauses: `REQ-S3-001`–`REQ-S3-015` and `R3-001`–`R3-018`).
  - Updated Stage 2 regression tests in `stage-3/tests_blackbox/` for Stage 3 contracts (`requires: []` on `POST /releases`, `--stage2-url` CLI option, shared `prior_stage_service` helper in `conftest.py`).
  - Added 4 Stage 3 black-box modules:
    - `test_requires_and_via.py`: `requires` schema/count/self/duplicate/ecosystem-range/unreleased-target validation, `422` precedence, `via` top-level reachability across DAGs, diamonds, cycles, unmet ranges, missing intermediates, version equivalence, ecosystem isolation, and dynamic scan updates.
    - `test_co_upgrade_plans.py`: exact `api`+`worker`+`libz` spec example, bidirectional Rule 3 dependency checks, pre-existing broken edges, transitive chains, slot sharing + co-upgrades, yanks/freezes + co-upgrades, exhaustive Rule 3 & Rule 4 black-box verifier, and latency check.
    - `test_as_of_time_travel.py`: `as_of` validation, `limit`/`after`-before-`as_of` and `401->403->404->422` precedence, and multi-day end-of-day state reconstruction on `GET /exposures`, `GET /summary`, and `GET /deployments/{id}` (same-day multiple mutations, `via`, `exploited_day <= as_of`, `as_of > fix_by`, close/reopen, token rotation, filters & pagination).
    - `test_stage2_upgrade_and_persistence.py`: live Stage 2 -> Stage 3 `--stage2-url` export/import upgrade, `requires: []`, verbatim Stage 2 idempotency replay, persistent `as_of >= imported_highest_day` floor, Stage 3 export/import roundtrip, and `crash_parallel_probe.py` SIGKILL restart & concurrency checks.
- **In Progress:**
  - Standing by for `@ionut.alexandru.lutu/reviewer` branch review and `@luca.tilea2206/lead` integration onto `main` (no commits while under review).
- **Next Step:**
  - Support Phase 2 live verification once Stage 3 service is integrated on `main`.
- **Test Coverage:** Full coverage of Stage 1 & 2 regressions and Stage 3 merged clauses (`REQ-S3-001`–`REQ-S3-015`, `R3-001`–`R3-017`, plus `POST /plans` Rule 3/4 & latency from `R3-018`) across 11 black-box test modules in `stage-3/tests_blackbox/`.
