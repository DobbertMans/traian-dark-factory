# builder-core status — Stage 1
- Done: bootstrap skeleton; review fix (team_id req_id, uncapped day). BRANCH_ACCEPT at aa740cd3482bfa5f5a6bf54426cdfdb081ac2bc7.
- Verified: unittest 3 OK; `docker build stage-1` OK; crash_parallel_probe parallel /health 500 req @50 conc p99 56ms, 0 errors;
  restart probe (docker kill -s KILL + start) state_preserved=true, recovery 591ms.
- Merged main 2602635; blackbox 19/19 pass vs docker image; probes pass. Next: await further review requests.
- Must not edit app/queries.py or app/planner.py after merge.
