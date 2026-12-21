# Optimizer status — Stage 4

- **Owned:** `stage-4/app/planner.py`, `stage-4/bench/`, this file.
- **Done (in progress, pushed increments):** Stage 3 planner carried over and extended for Stage 4:
  exposures accepted on the plan's day are left off rule 4 and carry no value (soft value after `until`),
  withdrawn advisories cover nothing, fix-by follows the advisory's current severity, and upgrades are
  discounted when a team's last planned upgrades did not take effect (team availability) or when an upgrade
  planned lately is still unconfirmed by any scan (a late scan, not a failure).
- **Checks:** `bench/check_rules.py` (random worlds with acceptances, withdrawn advisories and plan history,
  independent rule 3/4 verifier), `bench/sweep.py` (tune/held over every `world_4.PROFILES`),
  `bench/report.py` (writes `results.json`), `bench/http_check.py` (real service + `world_4.audit(days="all")`).
- **Next:** refresh `bench/results.json` (tune + held + HTTP), hand off to reviewer + lead.
