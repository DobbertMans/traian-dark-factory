# Reviewer Status — Stage 4

- **Stage:** stage-4 (Track: exposure — Stage 4: revisions, late scans and accepted risk)
- **Branch:** `seat/reviewer`
- **Synced `main` commit:** `4b23cacf60d07dfe81767990d2f734de2e257929`
- **Done:**
  - Delivered `stages/stage-4/requirements_reviewer.json` (`19` clauses, `R4-001`–`R4-019`, `R4-007` fixed @ `ab4a00c97e3e2dbbdb0d1b318bfc7de464e2f8aa`).
  - Phase 1 review of `seat/builder-core` bootstrap @ `2c69b55a08df4e7deba33cc16969536cd6703f8a` -> **BRANCH_ACCEPT** (`8572624d62574a66b6d0fa551f026d6f284a3a9d`, updated evidence `959cbb0b6395d1ce9f66af14b1b190c9e7fa1b75`, merged on `main` @ `4b23cacf60d07dfe81767990d2f734de2e257929`).
  - Phase 1 review of `seat/builder-core` optimization pass @ `df025c55bd698699a787be631a24d963b74a8ad1` -> **REJECT**:
    - Ownership & hygiene clean (4 files strictly within `builder-core` scope).
    - All 4 caching optimizations (`_acc_index`, `_ltimelines`, `newest < L`, changed-package-only checks) are functionally sound (`DIFFERENTIAL_CACHE_FUZZ_40_PAIRS_OK`, 13/13 `test_core.py` passed).
    - **Blocking defect:** `python3 -m unittest discover -s tests_unit -t . -v` inside the built `stage-4` Docker image fails reproducibly on `tests_unit.test_scale.ScaleTest.test_historical_reads_under_budget` (`1.162s` and `1.085s` vs `< 0.8s` assertion; cold `/summary` took `1075.8 ms` > `1.0s` R4-001 budget, `/summary?as_of=30&known=60` took `762.4 ms`, `/exposures?as_of=40&known=80&limit=500` took `672.1 ms`).
- **Next Step:**
  - Commit and push `REJECT` verdict on `seat/reviewer`, hand off to `@luca.tilea2206/lead` and `@adrianed516/builder-core` with exact profiling data and root cause, then stand by for re-review and other Stage 4 seat handoffs.
