# builder-core status — Stage 3
- Done (bootstrap): `requires` on releases (<=10, distinct, not self, ranges in ecosystem order, always shown);
  `via` on exposures (storage.State.via); history (scans/attrs/all_exposures) + State.view_at(day) +
  parse_as_of (0..highest, >= min_as_of_day floor) wired into queries for /exposures, /summary, /deployments/{id};
  stage-2 (and stage-1) import with floor persisted as a log entry; export format v3;
  State.rule3_ok helper; planner = Stage 3 starting policy (bounded co-upgrade search).
- Verified: unittest 9 OK (spec co-upgrade example: 3 slots -> 3 upgrades, 2 slots -> none); docker build;
  real stage-2 container export -> stage-3 import (204, via, floor 422, key replay verbatim, floor survives SIGKILL);
  inherited blackbox 32/34 (2 fail only because release records now carry "requires"); probe p99 64ms.
- Next: after merge, never edit queries/planner/dashboard/static.
