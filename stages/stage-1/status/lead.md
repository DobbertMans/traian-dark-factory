# Lead Status — Stage 1

- **Stage:** stage-1 (Track: exposure)
- **Phase:** Requirements Merged; Bootstrap Under Review
- **Done:**
  - Broadcasted full Stage 1 specification (Parts 1/5–5/5) and exclusive module ownership from `fb24518a946663877948dbff6a569137bf102a8e`.
  - Merged `seat/tester` @ `2cc3d46b45ff9c0ae145a2b3de512d20a0bc9975` (`stages/stage-1/requirements_tester.json`, 25 clauses) into `main` (`--no-ff`).
  - Merged `seat/reviewer` @ `8c375da2db7f1ece076ba1f2299f86f679276249` (`stages/stage-1/requirements_reviewer.json`, 32 clauses) into `main` (`--no-ff`).
  - Mechanically merged both lists into `stages/stage-1/requirements.json` (57 clauses total).
  - Confirmed `POST /tokens` §5 rule (`role` in `{"feed","scanner"}` XOR `team_id`) for `@adrianed516/builder-core`.
- **In Progress:**
  - `@ionut.alexandru.lutu/reviewer` Phase 1 code & spec review of `seat/builder-core` bootstrap @ `b4fadfc34cfc23a61699ae80ef0cbe7b063bda39`.
  - `@adelinabedelici/tester` writing black-box test suite (`stage-1/tests_blackbox/`).
  - `@alexandermol2006/optimizer` preparing offline `world_1.py` benchmark & planner design.
- **Next Step:**
  - Upon `@ionut.alexandru.lutu/reviewer` `BRANCH_ACCEPT` for `seat/builder-core` bootstrap, merge `seat/builder-core` into `main` (`--no-ff`), push, and release `@denisa.birau209/builder-ui`, `@alexandermol2006/optimizer`, and `@adelinabedelici/tester` onto the runnable base.
- **Pending Branches:**
  - `seat/builder-core`: `b4fadfc34cfc23a61699ae80ef0cbe7b063bda39` (under Phase 1 review)
  - `seat/builder-ui`: `e4774726a15b362b224492b244cbb1238c8d360c` (waiting on bootstrap merge)
