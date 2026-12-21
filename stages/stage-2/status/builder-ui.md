# builder-ui status (stage-2)

- Role: `stage-2/app/dashboard.py`, `stage-2/app/static/` (local only), `stage-2/app/queries.py`, `stage-2/tests_queries/`.
- Done: merged main @ 8892d0adf96ddc17a6b421c7127e54089babcbcc. Built GET /dashboard (page shell in dashboard.py,
  static/dashboard.css + dashboard.js, no external hosts, no inline data). All required data-testids; fleet hidden
  until a valid ops token opens it; bad/non-ops/missing token (Open, Refresh, filter) hides the fleet and shows
  dashboard-error; refresh and filter keep token + ecosystem; first 50 exposures in API order.
- queries.py (core's Stage 2 bootstrap already had ecosystem support) verified with new tests.
- Tests: `cd stage-2 && python -m pytest tests_queries` -> 84 passed (queries, ecosystems, dashboard page).
- UI verified with Playwright (Chromium) at 375x812 and 1440x900: initial, empty-token error, bad-token error,
  populated (60 deployments, 240 exposures, 4 ecosystems, long ids/versions), filter, empty filter, focus.
  Zero horizontal overflow, only 127.0.0.1 requests, no console errors on the success path (the browser logs
  401/403 only for the deliberate bad-token requests).
- Next: fix anything the reviewer cites.
