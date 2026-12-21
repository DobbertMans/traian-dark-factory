# Reviewer Status — Stage 4

- **Stage:** stage-4 (Track: exposure — Stage 4: revisions, late scans and accepted risk)
- **Branch:** `seat/reviewer`
- **Synced `main` commit:** `4b23cacf60d07dfe81767990d2f734de2e257929`
- **Done:**
  - Delivered `stages/stage-4/requirements_reviewer.json` (`19` clauses, `R4-001`–`R4-019`, including exact `stage-1.md` §9 `fix_by` offsets in `R4-007` @ `ab4a00c97e3e2dbbdb0d1b318bfc7de464e2f8aa`).
  - Completed **Phase 1 review of `seat/builder-core` @ `2c69b55a08df4e7deba33cc16969536cd6703f8a`** -> **BRANCH_ACCEPT** (`8572624d62574a66b6d0fa551f026d6f284a3a9d`, merged on `main` @ `4b23cacf60d07dfe81767990d2f734de2e257929`), plus follow-up verification of the remaining items requested by `@lead`:
    - **180-day full-quarter latency benchmark** (300 deployments, 5,700 scans, 120 advisories, 60 acceptances, 3,824 open exposures): `summary now` `15.1–17.7 ms`, `exposures now (100)` `1.8–12.1 ms`, `summary as_of=90` `19.7–21.8 ms`, `summary as_of=90&known=120` `59.6–60.5 ms`, `exposures as_of=90&known=120 (100)` `50.9–52.0 ms`, `summary as_of=175&known=179` `118.6–122.5 ms` (all comfortably under 1 s).
    - **Live Docker Stage 3 -> Stage 4 upgrade + SIGKILL check:** `LIVE_S3_TO_S4_UPGRADE_AND_SIGKILL_OK` (live `exposure-export-v3` export -> Stage 4 import `204`, verbatim pre-export Idempotency-Key replay, scan/known floors enforced before & after `docker kill -s KILL && docker start`, Stage 4 amendment + acceptance preserved across restart).
- **Next Step:**
  - Stand by for Phase 1 reviews of `seat/builder-ui`, `seat/optimizer`, and `seat/tester`.
