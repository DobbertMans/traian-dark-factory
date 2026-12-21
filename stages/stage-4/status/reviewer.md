# Reviewer Status — Stage 4

- **Stage:** stage-4 (Track: exposure — Stage 4: revisions, late scans and accepted risk)
- **Branch:** `seat/reviewer`
- **Base `main` commit:** `6ed95295c6d8aa234aa9dd2845e6edd7cf8d2d69`
- **Done:**
  - Synced `seat/reviewer` with `origin/main` (`6ed95295c6d8aa234aa9dd2845e6edd7cf8d2d69`, `--no-ff`).
  - Independently extracted 19 Stage 4 requirements (`R4-001` through `R4-019`) from `stage-4.md` into `stages/stage-4/requirements_reviewer.json`, covering amendments, withdrawals, late exploit flags (`since`), moment-ordered exposures and dynamic Rule 5 `fix_by`, late scans (14-day window + `last_scan_day`), epistemic `known` cutoff semantics (including day-advancing `POST /plans` cutoff), accepted risk (`POST /acceptances`, `accepted_until`, zero weight, non-overdue, Rule 4 exclusion), failed upgrades, Stage 3 -> Stage 4 `/_test/import` floors and verbatim idempotency, SIGKILL durability, dashboard UI, and Stage 4 planner optimization.
- **In Progress:**
  - Committing and pushing `stages/stage-4/requirements_reviewer.json` and `stages/stage-4/status/reviewer.md`.
- **Next Step:**
  - Hand off 40-char commit hash to `@luca.tilea2206/lead` for mechanical merge into `stages/stage-4/requirements.json`, then stand by for Phase 1 review of `@adrianed516/builder-core` Stage 4 bootstrap.
