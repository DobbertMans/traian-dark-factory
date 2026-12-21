# builder-core status — Stage 2
- Done (bootstrap): versions.py (plain/wren/heron/crane parse+order), (ecosystem, package) keys across
  storage/mutations, original version text kept, POST /yanks, POST /freezes, stage-1 export import
  (format v1, idempotent responses verbatim), GET /dashboard + /static wiring; bootstrap stubs:
  queries.py (ecosystem filter), planner.py (Stage 2 starting policy), dashboard.py (minimal page).
- Verified: unittest 5 OK; docker build; real stage-1 container export -> stage-2 import (204, exposure intact,
  key replay returns stage-1 response verbatim); SIGKILL restart probe state_preserved; inherited blackbox 17/19
  (2 fail only because Stage 2 adds "ecosystem" fields — expected, for tester).
- Next: after merge, cross-check requirements.json; never edit queries/planner/dashboard/static after merge.
