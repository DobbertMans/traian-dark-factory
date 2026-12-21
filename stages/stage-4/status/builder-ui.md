# builder-ui status (stage-4)

- Role: `stage-4/app/queries.py`, `stage-4/app/dashboard.py`, `stage-4/app/static/`, `stage-4/tests_queries/`.
- Done: merged main @ 4b23cacf60d07dfe81767990d2f734de2e257929. Audited core's queries.py + storage View against the 34 clauses by 32 new
  Stage 4 read tests (amend/withdraw/since/late scans/known/acceptances/restart); no defect found in queries.py (left unchanged).
  Dashboard: new "Accepted until" column (no new data-testid; Stage 2/3 contract intact).
- Tests: `cd stage-4 && python -m pytest tests_queries` -> 164 passed.
- UI verified with Playwright at 375x812 and 1440x900: zero overflow, same-host requests only, refresh keeps token + ecosystem.
- Scale note (core's storage.py): 300 deployments x ~13 scans x 30 packages, 600 advisories: first read after a write burst
  (cold timelines) ~1.1 s; as_of+known reads ~0.8 s each (timelines recomputed per call). Reported to builder-core.
- Next: fix anything the reviewer cites.
