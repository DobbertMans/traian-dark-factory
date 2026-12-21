# Tester Status — Stage 4

- **Stage:** stage-4 (Track: exposure — Stage 4: revisions, late scans and accepted risk)
- **Branch:** `seat/tester`
- **Base / Sync:** Merged `origin/main` @ `4b23cacf60d07dfe81767990d2f734de2e257929` (merged `stages/stage-4/requirements.json` with 34 clauses + Stage 4 bootstrap) via `git merge --no-ff`.
- **Phase:** Stage 4 Black-Box Test Suite Complete & Verified; Ready for Phase 1 Review
- **Done:**
  - Extracted 15 independent Stage 4 requirements (`REQ-S4-001`–`REQ-S4-015`) into `stages/stage-4/requirements_tester.json` (`093595c926cc1d57bc9eda0d1ba41a5cd9f63309`), merged into `stages/stage-4/requirements.json` (34 clauses).
  - Updated `stage-4/tests_blackbox/conftest.py` (`--stage3-url` CLI option & fixture), `test_contract_auth_validation.py`, and `test_idempotency_transfer_concurrency.py` for the 3 new Stage 4 authenticated POST endpoints (`/advisories/{id}/amendments`, `/advisories/{id}/withdrawal`, `/acceptances`).
  - Added 4 Stage 4 black-box test modules (`60` tests total across `15` test files):
    - `test_amendments_withdrawals_exploits.py`: advisory `amended_day`/`withdrawn_day` fields, partial/repeated amendments, SLA boundary dynamic `fix_by` & `overdue` flips, widening/narrowing range lifecycle, withdrawal same-day ordering & `409 withdrawn` on amend/withdraw/flag, and `POST /advisories/{id}/exploited` optional `since` + `409 before_publication` + `as_of` visibility.
    - `test_late_scans_and_known.py`: 14-day late scan window vs §3 monotonicity on all other endpoints, bounded scan interval scoping, `last_scan_day`, exposure splitting & `opened_day` shifting, `known` validation/precedence, and exact epistemic cutoff bitemporal reads on `GET /exposures` and `GET /summary`.
    - `test_acceptances_and_stage4_plans.py`: `POST /acceptances` RBAC/validation/precedence/team-404 isolation/`409 not_exposed`/idempotency, `accepted_until` (`max(until)` over overlapping acceptances), `overdue=false` & zero risk weight on accepted days, expiry restoration, Stage 4 Rule 4 black-box verifier (excluding accepted exposures), and failed team upgrades.
    - `test_stage3_upgrade_persistence_and_dashboard.py`: live Stage 3 -> Stage 4 `--stage3-url` upgrade (verbatim idempotency, `amended_day=null`/`withdrawn_day=null`/`accepted_until=null`, `as_of < H_imp` valid while `known < H_imp` -> `422` and late scan `< H_imp` -> `409 stale_time`, reset clears floors), Stage 4 export/import roundtrip, 50-way concurrency, SIGKILL `crash_parallel_probe.py` restart persistence, and Stage 4 Playwright dashboard verification.
  - Verified live against WSL `uvicorn` Stage 4 (`4b23cacf`) + local `stage-1`/`stage-2`/`stage-3` services + SIGKILL `--restart-cmd`: `58 passed, 2 skipped in 23.24s` (2 Playwright tests skipped because `playwright.sync_api` is not installed in the WSL venv; `PY_COMPILE_OK`).
- **In Progress:**
  - Standing by for `@ionut.alexandru.lutu/reviewer` Phase 1 branch review and `@luca.tilea2206/lead` integration onto `main` (no commits while under review).
- **Next Step:**
  - Support Phase 2 integrated verification once all Stage 4 modules are merged on `main`.
- **Test Coverage:** Full black-box coverage of Stage 1–3 regressions and all 34 clauses in `stages/stage-4/requirements.json` (`REQ-S4-001`–`REQ-S4-015` and `R4-001`–`R4-019`) across 15 test modules (`60` collected tests) in `stage-4/tests_blackbox/`.
