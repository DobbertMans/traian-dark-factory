# Reviewer Status — Stage 2

- **Stage:** stage-2 (Track: exposure)
- **Branch:** `seat/reviewer`
- **Synced `origin/main`:** `2ea2b76531f8151aec334ec039eba377bec4e64c`
- **Done:**
  - Independently extracted 21 Stage 2 requirements (`R2-001`–`R2-021`) into `stages/stage-2/requirements_reviewer.json` (`5f0cc5c6be5e2db14b6b141b51c4122749f5aacf`).
  - Phase 1 review of `seat/builder-core` Stage 2 bootstrap @ `e730ec408a7b033767fd2ba47d2406381e9c563a`: **BRANCH_ACCEPT** (`dbdda02b6c7167237594de92783a085f5e8ffed5`).
  - Phase 1 review of `seat/tester` Stage 2 black-box suite @ `1d3ea54f1758759eefed6a896c7fbe3f3d6fc29a`: **REJECT** (`stages/stage-2/verdict.json`) — 3 blocking spec-mismatch assertions found:
    1. `test_ecosystems_and_versions.py:195-200`: wrong `crane` order (`"1.0~rc1"` placed before `"1.0~~"` and `"1.0~"`).
    2. `test_stage1_upgrade_and_dashboard.py:378-381`: non-spec pre-login visibility assertions on `dashboard-refresh`/`exposures-ecosystem` and hardcoded option list order.
    3. `test_stage1_upgrade_and_dashboard.py:473-481`: contradictory `dashboard-refresh` test expecting unsaved input in `dashboard-token` to override the kept ops token.
- **In Progress:** None.
- **Next Step:**
  - Re-review `seat/tester` once the 3 assertions are fixed, and review `seat/builder-ui` (including Playwright UI screenshots) and `seat/optimizer` when ready.
