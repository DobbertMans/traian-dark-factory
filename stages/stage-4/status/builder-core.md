# builder-core status — Stage 4
- Done (bootstrap): event-sourced State (scans/attrs/advisory events/flags/acceptances stamped (day, seq));
  per-deployment exposure timelines (cached, dirty-tracked); View(day, known-limit) for as_of/known;
  amendments, withdrawal (409 withdrawn), exploited `since` (422 / 409 before_publication), late scans
  (>= max-14), acceptances (404/409 not_exposed, accepted_until, weight 0, not overdue), dynamic fix_by;
  v3/v2/v1 import with scan/known floors (+ as_of floor for v2/v1); export v4; minimal queries/planner contract updates.
- Verified: unittest 13 OK; docker build; real stage-3 export -> stage-4 import (204, amended/withdrawn null, replay verbatim,
  late-scan floor 409 also after SIGKILL); inherited blackbox 44 passed 1 skipped; restart probe preserved; p99 56ms.
- Perf: acceptance index; cached per-package sorted advisory events merged per deployment; memoized range checks; timelines pre-built at startup/import; Docker test_scale: cold /summary 11ms, worst as_of+known 218ms (budget assert 0.8s).
- Next: after merge, never edit queries/planner/dashboard/static.
