# builder-core status — Stage 1
- Done: bootstrap skeleton (Dockerfile, RUN.md, FastAPI app, SQLite WAL op-log storage with replay,
  all mutations §§5-8,10,12,13, auth/check order §4, starting-policy planner stub, query stub, unit tests).
- Verified: `python -m unittest discover -s tests_unit -t .` (2 OK); manual SIGKILL restart keeps write + idempotent replay.
- Not yet: docker build run locally (no docker run in this pass), crash_parallel_probe run, requirements.json cross-check.
- Next: run probe + docker build, align with requirements.json once on main.
