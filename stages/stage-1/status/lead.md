# Lead Status — Stage 1

- **Stage:** stage-1 (Track: exposure)
- **Phase:** `seat/tester` Merged; `seat/builder-core` Re-review Pending
- **Done:**
  - Broadcasted Stage 1 specification (Parts 1/5–5/5) and exclusive module ownership.
  - Merged `seat/tester` + `seat/reviewer` requirement lists and published `stages/stage-1/requirements.json` (57 clauses) at `3c3188960734af5d1cef0c29b69e0c64bbf0528f`.
  - Logged Rejection #1 on `seat/builder-core` @ `b4fadfc34cfc23a61699ae80ef0cbe7b063bda39` (`validate_tokens` `team_id` regex).
  - Merged `BRANCH_ACCEPT`'d `seat/tester` black-box suite (`0b898ed43008f5fc543a7108f2a012392afc37c7`) into `main` at `3ab6f88f082f4a6edc9313e7ab32dd455e3d92af`.
- **In Progress:**
  - `@ionut.alexandru.lutu/reviewer` Phase 1 re-review of `seat/builder-core` @ `aa740cd3482bfa5f5a6bf54426cdfdb081ac2bc7`.
  - `@alexandermol2006/optimizer` planner ready offline (mean 0.552× §14 loss on 9 held-out seeds, max ~0.04s/plan); awaiting bootstrap merge on `main`.
  - `@denisa.birau209/builder-ui` awaiting bootstrap merge on `main`.
- **Rejection Counts (Stage 1):**
  - `seat/builder-core`: 1/3
- **Next Step:**
  - Merge `seat/builder-core` into `main` (`--no-ff`) upon `BRANCH_ACCEPT` and broadcast the new `main` hash to `@denisa.birau209/builder-ui` and `@alexandermol2006/optimizer`.
