# Optimizer status — Stage 4

- **Owned:** `stage-4/app/planner.py`, `stage-4/bench/`, this file.
- **Done:** Stage 3 planner extended for Stage 4: exposures accepted on the plan's day are left off rule 4 (and carry no value),
  withdrawn advisories cover nothing, fix-by follows the advisory's current severity, and upgrades are discounted when
  (a) a team's latest planned upgrades did not take effect (team unavailable, `fail_aware`) or (b) an upgrade planned lately is
  still unconfirmed by any scan, i.e. probably reported late rather than failed (`pend_aware`, the big win).
- **Checks:** `bench/check_rules.py` 20,000 random worlds (acceptances, withdrawn advisories, plan history) clean; `tests_unit` 13/13;
  `bench/report.py` (every `world_4.PROFILES`, 20 tune + 24 held quarters, in-process world_4 rule 3/4 checks every plan);
  `bench/http_check.py` real service + `world_4.audit(days="all")`, 8 quarters (2 seeds x 4 profiles) all pass.
- **Result (loss / stage-4 starting policy):** tune mean 0.453 (worst 0.708), held mean 0.402 (worst 0.894; standard 0.404, shared 0.368,
  staggered 0.446, interrupted 0.389); real HTTP mean 0.401; plan p99 <= 0.22 s under load (large quarter 0.10-0.17 s on a quiet machine).
  Ablation on held: planner without the late/failed-upgrade discount 0.418, without team awareness 0.405.
- **Finding for other owners (not the planner):** `GET /summary` with `as_of` / `known` is slow: 0.48 s on a default quarter, 1.14 s
  (> 1 s limit) on a large one (`python bench/read_latency.py --seed 201 --size large`); the held scorer audits these reads.
- **Next:** reviewer re-verification; fix anything the reviewer finds.
