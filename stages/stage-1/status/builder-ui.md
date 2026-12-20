# builder-ui status (stage-1)

- Role: read/query/reporting module `stage-1/app/queries.py` + `stage-1/tests_queries/`.
- Done: merged main @ 2602635565cea19ec27f0a3cb3540cb04e0378f3; hardened queries.py (ASCII-only limit parsing,
  ids-before-values check order, heap-based pagination, single-pass summary); added 59 tests in tests_queries/ (all pass,
  Python 3.12, `pytest tests_queries` from stage-1/). Perf at 54k open exposures: list(500) ~5 ms, summary ~12 ms.
- In progress: handed off for review.
- Next: fix anything the reviewer cites.
- Run: `cd stage-1 && python -m pytest tests_queries`
