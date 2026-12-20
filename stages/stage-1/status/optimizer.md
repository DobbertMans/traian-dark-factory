# Optimizer status — Stage 1

- **Owned:** `stage-1/app/planner.py`, `stage-1/bench/`, this file.
- **Done (local, awaiting bootstrap on main before committing into `stage-1/`):**
  - Pure planning core `plan(View, day, slots, Params)` + `build_plan(state, day, slots)` adapter written to the documented `State` contract (builder-core `seat/builder-core` storage.py).
  - Bench: in-process fake service + `world_1.World` replay, §14 baseline, `sweep.py` (tune/held), `report.py` (audit on every quarter, writes `bench/results.json`).
  - Result so far (loss vs §14 baseline, lower is better): tune mean ratio 0.514, held mean ratio 0.552 (worst 0.862), plan p99 well under 0.05 s, simulator audit clean on all 17 quarters.
- **Method:** target = newest-safe released version (net exposure value), order = expected loss avoided over horizon H=7 (+1 day per day until next window), likelihood-aware exploit expectation.
- **Next:** merge main once bootstrap lands, commit planner + bench, run real-HTTP latency/loss check against the built service, hand off to reviewer + lead.
- **Last commit:** (none into stage-1 yet)
