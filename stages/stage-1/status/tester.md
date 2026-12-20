# Tester Status — Stage 1

- **Stage:** stage-1 (Track: exposure)
- **Branch:** `seat/tester`
- **Base Commit:** `fb24518a946663877948dbff6a569137bf102a8e`
- **Phase:** Black-Box Test Suite Authored; Ready for Branch Review & Merged-Requirements Cross-Check
- **Done:**
  - Extracted 25 independent requirements into `stages/stage-1/requirements_tester.json` (commit `2cc3d46b45ff9c0ae145a2b3de512d20a0bc9975`).
  - Authored comprehensive black-box test suite under `stage-1/tests_blackbox/` (zero service-code imports, stdlib HTTP client + `pytest`, `--base-url` and optional `--restart-cmd` CLI flags):
    - `stage-1/tests_blackbox/conftest.py`: HTTP client, strict error envelope assertion, topology reset fixture, `--base-url` / `--restart-cmd` options.
    - `stage-1/tests_blackbox/test_contract_auth_validation.py`: `/health`, 401/403 RBAC matrix, team `404` isolation, `/_test/reset` validation & non-mutation, version/range/name/id regexes, bool-as-int and extra-field rejection, exact §4 check precedence order.
    - `stage-1/tests_blackbox/test_lifecycle_exposures_risk.py`: monotonic `day` & `409 stale_time`, `POST /tokens` rotation & `token_taken` history, releases, advisories, exploited flags, scans & changes, exposure open/re-version/close/re-open lifecycle, `fix_by` SLA tiers, `overdue`, `GET /exposures` sorting/filtering/pagination, exact risk weight & `GET /summary`.
    - `stage-1/tests_blackbox/test_plans_and_properties.py`: `POST /plans` validation, `409 already_planned`, non-mutation invariant, window/released/newer/unique/completeness constraints, repeat-safe read consistency.
    - `stage-1/tests_blackbox/test_idempotency_transfer_concurrency.py`: `Idempotency-Key` validation/replay/reuse/refusal-replay/token-rotation scoping, `GET /_test/export` + `POST /_test/import` roundtrip & negative rejection, `mandates/tools/crash_parallel_probe.py` parallel & restart probes, concurrent plan/release races, and Stage 1 scale/latency budget test.
  - Verified syntax of all `stage-1/tests_blackbox/*.py` files via `python3 -m py_compile`.
- **In Progress:**
  - Waiting for `stages/stage-1/requirements.json` and bootstrap merge on `main` to cross-check every merged clause and run against a live service.
- **Next Step:**
  - Merge `origin/main` via `git merge --no-ff` once `stages/stage-1/requirements.json` lands, verify 100% clause coverage against `requirements.json`, and run the suite against the running Stage 1 service.
- **Test Coverage:** 4 black-box test modules (`stage-1/tests_blackbox/test_*.py`) covering `REQ-S1-001` through `REQ-S1-025`, property/metamorphic checks, scale/latency checks, and `crash_parallel_probe.py` concurrency & restart probes.
