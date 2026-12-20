# Optimizer status — Stage 2

- **Owned:** `stage-2/app/planner.py`, `stage-2/bench/`, this file.
- **Done:** slot-sharing planner integrated (merged main @ 8892d0a); benchmarked in-process (`bench/report.py`, `world_2` audit clean on 17 quarters), over the real HTTP service (`bench/http_check.py`, audit clean, loss ratios match in-process), and worst-case latency (`bench/stress.py`: 11k open exposures, plan 0.08 s).
- **Result (loss / stage-2 starting policy):** tune mean 0.480, held mean 0.441 (worst 0.714); HTTP seeds 101/102/103/large-201: 0.429/0.374/0.345/0.304; plan p99 <= 0.008 s over HTTP.
- **Next:** hand off to reviewer + lead; fix anything rejected.

- **Review fix (REJECT 843dd85):** phase-2 rule-4 fill charged a slot for a non-`plain` upgrade joining an already-open (package, version) slot. Fixed; added `bench/check_rules.py` (30,000 random worlds, independent verifier; old planner fails at case 428, new one passes). Benchmarks unchanged.
