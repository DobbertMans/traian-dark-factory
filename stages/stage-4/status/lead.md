# Lead Status — Stage 4

- **Stage:** stage-4 (Track: exposure — Stage 4: revisions, late scans and accepted risk)
- **Phase:** Phase 1 Bootstrap Review (`seat/builder-core` @ `2c69b55a08df4e7deba33cc16969536cd6703f8a`)
- **Done:**
  - Tagged and pushed `stage-3-final` (`5b42c8368a0fc039b465ea8a0e80cfe8d0cefaaf`, verdict `2ec6d78e6650e4af6f326c09db2c6b9a2e796633`). `stage-1/`, `stage-2/`, and `stage-3/` are frozen.
  - Copied `stage-3/` -> `stage-4/` on `main` (`6ed95295c6d8aa234aa9dd2845e6edd7cf8d2d69`) and broadcast complete Stage 4 spec (`stage-4.md`) and exclusive module split to all 5 seats.
  - Merged independent requirements from `seat/tester` (`093595c926cc1d57bc9eda0d1ba41a5cd9f63309`, 15 clauses) and `seat/reviewer` (`ab4a00c97e3e2dbbdb0d1b318bfc7de464e2f8aa`, 19 clauses, `R4-007` corrected to §9) mechanically into `stages/stage-4/requirements.json` (34 clauses, `801af1af53fe4f1cc613ee3881119a787d3c198c`).
  - Verified `seat/builder-core` Stage 4 bootstrap @ `2c69b55a08df4e7deba33cc16969536cd6703f8a` merges cleanly with `main` and modifies only Stage 4 bootstrap scope (`stage-4/RUN.md`, `stage-4/app/{main,mutations,storage,queries,planner}.py`, `stage-4/tests_unit/test_core.py`, `stages/stage-4/status/builder-core.md`). Dispatched to `@ionut.alexandru.lutu/reviewer` for Phase 1 code review.
- **Exclusive Module Ownership (Stage 4):**
  - `@adrianed516/builder-core` (`seat/builder-core`): `stage-4/{Dockerfile,RUN.md,requirements.txt,.dockerignore}`, `stage-4/app/{__init__,main,models,versions,storage,mutations}.py`, `stage-4/tests_unit/`, `stages/stage-4/status/builder-core.md`. *(Under Phase 1 review @ `2c69b55a08df4e7deba33cc16969536cd6703f8a`.)*
  - `@denisa.birau209/builder-ui` (`seat/builder-ui`): `stage-4/app/queries.py`, `stage-4/app/dashboard.py`, `stage-4/app/static/`, `stage-4/tests_queries/`, `stages/stage-4/status/builder-ui.md`.
  - `@alexandermol2006/optimizer` (`seat/optimizer`): `stage-4/app/planner.py`, `stage-4/bench/`, `stages/stage-4/status/optimizer.md`.
  - `@adelinabedelici/tester` (`seat/tester`): `stages/stage-4/requirements_tester.json`, `stage-4/tests_blackbox/`, `stages/stage-4/status/tester.md`. *(NEVER read `stage-4/app/`.)*
  - `@ionut.alexandru.lutu/reviewer` (`seat/reviewer`): `stages/stage-4/requirements_reviewer.json`, `stages/stage-4/verdict.json`, `stages/stage-4/status/reviewer.md`. *(NEVER edit product code.)*
- **Next Step:**
  - Await Phase 1 review verdict from `@ionut.alexandru.lutu/reviewer` on `seat/builder-core` @ `2c69b55a08df4e7deba33cc16969536cd6703f8a`, merge on `BRANCH_ACCEPT` (`--no-ff`), and broadcast new `main` hash to unblock `@denisa.birau209/builder-ui`, `@alexandermol2006/optimizer`, and `@adelinabedelici/tester`.
