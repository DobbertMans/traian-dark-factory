"""Planner vs the stage-4 starting policy over every profile of world_4.PROFILES; baseline losses are
cached in a temp file (the baseline is slow).  Usage: sweep.py tune|held [json list of Params dicts]"""
import _env  # noqa: F401
import json
import multiprocessing as mp
import os
import pathlib
import tempfile

import app.planner as pc
import baseline
import world_3
import world_4
from run_quarter import run

PROFS = world_4.PROFILES
SIZES = {"default": dict(), "large": dict(deployments=300, teams=20, packages=100, advisories=600, days=180),
         "small": dict(deployments=60, teams=4, packages=30, advisories=120, days=60)}
TUNE = [(pr, "default", s) for pr in PROFS for s in (1, 2, 3)] + \
    [(pr, "small", s) for pr in PROFS for s in (11, 12)]
HELD = [(pr, "default", s) for pr in PROFS for s in (101, 102, 103)] + \
    [(pr, "small", s) for pr in PROFS for s in (301, 302)] + [(pr, "large", 201) for pr in PROFS]
CACHE = pathlib.Path(tempfile.gettempdir()) / "exposure_stage4_baseline_cache.json"


def sizes(profile, size):
    kw = dict(SIZES[size])
    if profile != "standard" and size == "large":
        kw.update(packages=kw["packages"] - 3 * len(world_3.WAVE_DAYS), advisories=kw["advisories"] - len(world_3.WAVE_DAYS))
    return kw


def base_job(a):
    pr, size, seed = a
    return run(seed, baseline.baseline, None, profile=pr, **sizes(pr, size))[0]


def job(a):
    pr, size, seed, params = a
    loss, svc, _ = run(seed, pc.plan, pc.Params(**params), profile=pr, **sizes(pr, size))
    return loss, max(svc.plan_times)


def bases(pool, seeds):
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    todo = [s for s in seeds if "|".join(map(str, s)) not in cache]
    for s, loss in zip(todo, pool.map(base_job, todo)):
        cache["|".join(map(str, s))] = loss
    CACHE.write_text(json.dumps(cache))
    return [cache["|".join(map(str, s))] for s in seeds]


if __name__ == "__main__":
    import sys
    which = sys.argv[1]
    cands = json.loads(sys.argv[2]) if len(sys.argv) > 2 else [{}]
    seeds = TUNE if which == "tune" else HELD
    with mp.Pool(max(1, mp.cpu_count() - 1)) as pool:
        bs = bases(pool, seeds)
        res = pool.map(job, [(*s, c) for c in cands for s in seeds])
    n = len(seeds)
    for i, c in enumerate(cands):
        r = res[i * n:(i + 1) * n]
        ratios = [loss / b for (loss, _), b in zip(r, bs)]
        print(f"{sum(ratios) / n:.4f} worst {max(ratios):.4f} plan<={max(x[1] for x in r):.3f}s {c}")
        for s, x in zip(seeds, ratios):
            print("   ", s, round(x, 3))
