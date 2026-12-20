# builder-core status — Stage 1
- Done: bootstrap skeleton; review fix (team_id req_id, uncapped day). BRANCH_ACCEPT at aa740cd3482bfa5f5a6bf54426cdfdb081ac2bc7.
- Verified: unittest 3 OK; `docker build stage-1` OK; crash_parallel_probe parallel /health 500 req @50 conc p99 56ms, 0 errors;
  restart probe (docker kill -s KILL + start) state_preserved=true, recovery 591ms.
- Next: after lead merges bootstrap into main, cross-check core modules against stages/stage-1/requirements.json and tests_blackbox.
- Must not edit app/queries.py or app/planner.py after merge.
