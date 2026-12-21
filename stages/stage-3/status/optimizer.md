# Optimizer status — Stage 3

- **Owned:** `stage-3/app/planner.py`, `stage-3/bench/`, this file.
- **Done:** dependency-aware slot-sharing planner (bundles of one deployment's upgrades that leave every requirement of/on an upgraded package holding; greedy by expected loss avoided per slot, bundles that share (package, version) slot units valued together; exhaustive phase 2 for rule 4). Merged main @ 133b4d4.
- **Checks:** `bench/report.py` (every profile of `world_3.PROFILES`, tune + held, world_2 audit), `bench/http_check.py` (real service, `world_3.audit(days="all")`), `bench/check_rules.py` (20,000 random worlds, independent rule 3/4 verifier).
- **Result (loss / stage-3 starting policy):** tune mean 0.512, held mean 0.452 (standard 0.421, shared 0.455, staggered 0.479); HTTP idle plan p99 <= 0.12 s.
- **Phase 2 fix (REJECT aaf7be2):** the pick loop exited when the last slot was spent, skipping the zero-cost sweep that lets other deployments join the shared (package, version) slot just paid for. Fixed: a final zero-cost sweep after the loop; `tests_unit` 9/9, `check_rules.py` 20,000 worlds clean, `bench/results.json` refreshed (tune 0.502, held 0.432).
- **Next:** reviewer re-verification.
