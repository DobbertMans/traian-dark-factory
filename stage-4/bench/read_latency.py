"""Latency of the reads of the past (`as_of`, `as_of` + `known`) against the real service after a played
quarter: the held scorer audits these, and any request over `world_4.REQUEST_LIMIT` breaks a quarter.

    python bench/read_latency.py [--seed 102] [--profile standard] [--size default]
"""
import _env  # noqa: F401
import argparse
import time

import world_4 as w
from http_check import TimedHttp, serve
from sweep import sizes

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, default=102)
ap.add_argument("--profile", default="standard")
ap.add_argument("--size", default="default")
ap.add_argument("--limit", type=float, default=30.0, help="request timeout while measuring (the real limit is 1 s)")
a = ap.parse_args()
proc, url = serve(False)
try:
    svc = TimedHttp(url, limit=a.limit)
    world = w.World(w.make_quarter(a.seed, profile=a.profile, **sizes(a.profile, a.size)), svc, 4)
    world.play()
    days = len(world.quarter["days"])
    rows = []
    for known in sorted({k for k, _ in world.knew}) + [None]:
        for as_of in (days - 1, days // 2, 10):
            params = {"as_of": as_of} if known is None else {"as_of": as_of, "known": known}
            if known is not None and not (as_of <= known):
                continue
            for path in ("/summary", "/exposures"):
                t = time.monotonic()
                svc.get(path, world.ops, limit=500, **params) if path == "/exposures" else svc.get(path, world.ops, **params)
                rows.append((time.monotonic() - t, path, params))
    rows.sort(key=lambda r: -r[0])
    print("limit", w.REQUEST_LIMIT)
    for r in rows[:8]:
        print(round(r[0], 3), r[1], r[2])
    print("plan p99", sorted(svc.plan_times)[int(.99 * len(svc.plan_times))])
finally:
    proc.terminate()
    proc.wait(10)
