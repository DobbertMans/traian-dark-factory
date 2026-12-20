# builder-ui status (stage-1)

- Role: read/query/reporting module `stage-1/app/queries.py` + `stage-1/tests_queries/`.
- Done: studied spec Parts 1-5 (§§1-14) on base fb24518a946663877948dbff6a569137bf102a8e.
- In progress: read requirements.json (57 clauses; mine: REQ-S1-016, 019 GET, 020 GET, 021, 023). Waiting for lead to merge the reviewed bootstrap into main before committing into stage-1/.
- Next: merge origin/main (--no-ff), implement get_deployment, get_advisory, list_exposures, get_summary per §8, §9, §11; add tests in stage-1/tests_queries/.
- Last commit: (see git log)
