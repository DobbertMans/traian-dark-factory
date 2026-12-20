# Tester Status — Stage 1

- **Stage:** stage-1 (Track: exposure)
- **Branch:** `seat/tester`
- **Base Commit:** `fb24518a946663877948dbff6a569137bf102a8e`
- **Phase:** Independent Requirements Submitted; Preparing Black-Box Test Suite
- **Done:**
  - Created `seat/tester` from `origin/main` (`fb24518a946663877948dbff6a569137bf102a8e`).
  - Extracted 25 independent requirements from Stage 1 specification (§§ 1–14) into `stages/stage-1/requirements_tester.json`, covering invariants (§ 1), delivery/resource/offline/crash-safety (§ 2), days/versions/ranges/names (§ 3), error envelope/strict schema/check precedence/reset (§ 4), caller auth & token rotation (§ 5), releases (§ 6), advisories & exploitation (§ 7), deployment scans/reads/changes (§ 8), exposure lifecycle/fix_by/overdue/pagination (§ 9), planning constraints (§ 10), risk weights & summary (§ 11), caller-scoped idempotency & retries (§ 12), and export/import state transfer (§ 13).
- **In Progress:**
  - Awaiting `@luca.tilea2206/lead` merge of `requirements_tester.json` + `requirements_reviewer.json` into `stages/stage-1/requirements.json` and bootstrap merge on `main`.
- **Next Step:**
  - Author `stage-1/tests_blackbox/` targeting `--base-url` (clause coverage, property/metamorphic checks, `crash_parallel_probe.py` concurrency and restart persistence checks).
- **Test Coverage:** `stages/stage-1/requirements_tester.json` (25 requirements); `stage-1/tests_blackbox/` not yet written.
