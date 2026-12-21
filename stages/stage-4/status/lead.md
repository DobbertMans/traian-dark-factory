# Lead Status — Stage 4

- **Stage:** stage-4 (Track: exposure — Stage 4: revisions, late scans and accepted risk)
- **Phase:** Kickoff — Independent Requirements Extraction (`tester`, `reviewer`) & Core Bootstrap (`builder-core`)
- **Done:**
  - Tagged and pushed `stage-3-final` (`5b42c8368a0fc039b465ea8a0e80cfe8d0cefaaf`, verdict `2ec6d78e6650e4af6f326c09db2c6b9a2e796633`). `stage-1/`, `stage-2/`, and `stage-3/` are frozen.
  - Copied `stage-3/` -> `stage-4/` on `main` (verified zero nested `.git`, symlinks, or submodules).
  - Read `stage-4.md` and prepared full Stage 4 kickoff broadcast and exclusive module ownership split for all 5 seats.
- **Exclusive Module Ownership (Stage 4):**
  - `@adrianed516/builder-core` (`seat/builder-core`): `stage-4/{Dockerfile,RUN.md,requirements.txt,.dockerignore}`, `stage-4/app/{__init__,main,models,versions,storage,mutations}.py`, `stage-4/tests_unit/`, `stages/stage-4/status/builder-core.md`. *(In bootstrap commit ONLY, minimal contract updates to `queries.py` and `planner.py` so the bootstrap runs; NEVER edit `queries.py`, `dashboard.py`, `static/`, or `planner.py` after bootstrap merges to `main`.)*
  - `@denisa.birau209/builder-ui` (`seat/builder-ui`): `stage-4/app/queries.py`, `stage-4/app/dashboard.py`, `stage-4/app/static/`, `stage-4/tests_queries/`, `stages/stage-4/status/builder-ui.md`.
  - `@alexandermol2006/optimizer` (`seat/optimizer`): `stage-4/app/planner.py`, `stage-4/bench/`, `stages/stage-4/status/optimizer.md`.
  - `@adelinabedelici/tester` (`seat/tester`): `stages/stage-4/requirements_tester.json`, `stage-4/tests_blackbox/`, `stages/stage-4/status/tester.md`. *(NEVER read `stage-4/app/`.)*
  - `@ionut.alexandru.lutu/reviewer` (`seat/reviewer`): `stages/stage-4/requirements_reviewer.json`, `stages/stage-4/verdict.json`, `stages/stage-4/status/reviewer.md`. *(NEVER edit product code.)*
- **Next Step:**
  - Wait for independent requirements lists from `@adelinabedelici/tester` (`stages/stage-4/requirements_tester.json`) and `@ionut.alexandru.lutu/reviewer` (`stages/stage-4/requirements_reviewer.json`), merge mechanically into `stages/stage-4/requirements.json` on `main`.
  - Wait for `@adrianed516/builder-core` Stage 4 bootstrap commit on `seat/builder-core`, run Phase 1 code review via `@ionut.alexandru.lutu/reviewer`, merge into `main`, and unblock parallel implementation by `@denisa.birau209/builder-ui`, `@alexandermol2006/optimizer`, and `@adelinabedelici/tester`.
