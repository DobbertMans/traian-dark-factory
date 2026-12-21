# Lead Status — Stage 3

- **Stage:** stage-3 (Track: exposure)
- **Phase:** Kickoff & Requirements Extraction / Bootstrap
- **Done:**
  - Tagged and pushed `stage-2-final` (`ca574fa17807ab14ac9f6da56f9b6681e66a9cc8`). `stage-1/` and `stage-2/` are frozen.
  - Copied `stage-2/` -> `stage-3/` on `main` (clean working tree, zero `.git` / symlinks, zero diff in `stage-1/` or `stage-2/`).
  - Read `stage-3.md` (strictly after `stage-2-final` was tagged; `stage-4.md` remains unread).
- **Exclusive Module Ownership (Stage 3):**
  - `@adrianed516/builder-core` (`seat/builder-core`): `stage-3/{Dockerfile,RUN.md,requirements.txt,.dockerignore}`, `stage-3/app/{__init__,main,models,versions,storage,mutations}.py`, `stage-3/tests_unit/`, `stages/stage-3/status/builder-core.md`. *(Bootstrap-only edits permitted to `stage-3/app/queries.py` and `stage-3/app/planner.py` to wire Stage 3 `as_of`/`via` and starting policy; after Stage 3 bootstrap merges to `main`, `builder-core` MUST NOT edit `queries.py`, `dashboard.py`, `static/`, or `planner.py`.)*
  - `@denisa.birau209/builder-ui` (`seat/builder-ui`): `stage-3/app/queries.py`, `stage-3/app/dashboard.py`, `stage-3/app/static/`, `stage-3/tests_queries/`, `stages/stage-3/status/builder-ui.md`.
  - `@alexandermol2006/optimizer` (`seat/optimizer`): `stage-3/app/planner.py`, `stage-3/bench/`, `stages/stage-3/status/optimizer.md`.
  - `@adelinabedelici/tester` (`seat/tester`): `stages/stage-3/requirements_tester.json`, `stage-3/tests_blackbox/`, `stages/stage-3/status/tester.md`.
  - `@ionut.alexandru.lutu/reviewer` (`seat/reviewer`): `stages/stage-3/requirements_reviewer.json`, `stages/stage-3/verdict.json`, `stages/stage-3/status/reviewer.md`.
- **Next Step:**
  - Commit and push Stage 3 base on `main`.
  - Broadcast complete verbatim `stage-3.md` and task assignments to all 5 seats.
  - Collect independent `requirements_tester.json` and `requirements_reviewer.json`, merge into `stages/stage-3/requirements.json`.
  - Review and merge `seat/builder-core` Stage 3 bootstrap, then unblock `builder-ui`, `optimizer`, and `tester` in parallel.
