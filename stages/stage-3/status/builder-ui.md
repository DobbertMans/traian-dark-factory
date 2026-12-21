# builder-ui status (stage-3)

- Role: `stage-3/app/queries.py`, `stage-3/app/dashboard.py`, `stage-3/app/static/`, `stage-3/tests_queries/`.
- Done: merged main @ a9e22677cbafd14861d7662d87686fb7065e2064. Core's bootstrap queries.py (as_of via state.parse_as_of / view_at,
  checked after limit/after/ecosystem; 404 ids first) reviewed and left unchanged: behaviour verified by tests.
  Dashboard: added a "Brought in by" column showing each exposure's `via` (no new data-testid; all Stage 2 testids unchanged).
- Tests: `cd stage-3 && python -m pytest tests_queries` -> 132 passed (queries, ecosystems, dashboard page, via, as_of).
- UI re-verified with Playwright at 375x812 and 1440x900: zero overflow, only same-host requests, refresh keeps token+ecosystem.
- Next: fix anything the reviewer cites.
