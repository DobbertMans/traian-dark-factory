"""Deterministic parameter sweep of the planner against the starting policy.
Usage: sweep.py tune|held [json-list-of-param-dicts]"""
import _env  # noqa: F401
import sys, json, itertools, pathlib, multiprocessing as mp
import app.planner as pc
import baseline
from run_quarter import run

PROFILES = {
    "default": dict(),
    "large": dict(deployments=300, teams=20, packages=100, advisories=600, days=180),
    "small": dict(deployments=60, teams=4, packages=30, advisories=120, days=60),
}
TUNE = [("default", s) for s in (1, 2, 3, 4, 5, 6)] + [("small", s) for s in (11, 12)]
HELD = [("default", s) for s in (101, 102, 103, 104, 105)] + [("large", 201), ("large", 202), ("small", 301), ("small", 302)]

_base = {}

def job(args):
    which, prof, seed, params = args
    key = (prof, seed)
    loss, svc, _ = run(seed, pc.plan, pc.Params(**params), **PROFILES[prof])
    return which, prof, seed, loss, max(svc.plan_times)

def base_job(args):
    prof, seed = args
    loss, svc, _ = run(seed, baseline.baseline, None, **PROFILES[prof])
    return prof, seed, loss

def evaluate(pool, cands, seeds):
    bases = dict(((p, s), l) for p, s, l in pool.map(base_job, seeds))
    jobs = [(i, p, s, c) for i, c in enumerate(cands) for p, s in seeds]
    res = {}
    for i, p, s, loss, pt in pool.map(job, jobs):
        res.setdefault(i, []).append((p, s, loss, pt))
    out = []
    for i, c in enumerate(cands):
        ratios = [l / bases[(p, s)] for p, s, l, _ in res[i]]
        score = [100 * min(1, max(0, 1 - r)) for r in ratios]
        out.append(dict(params=c, mean_ratio=sum(ratios) / len(ratios), worst_ratio=max(ratios),
                        mean_score=sum(score) / len(score), max_plan_s=max(x[3] for x in res[i])))
    return out

if __name__ == "__main__":
    which = sys.argv[1]
    cands = json.loads(sys.argv[2]) if len(sys.argv) > 2 else [{}]
    seeds = TUNE if which == "tune" else HELD
    with mp.Pool(max(1, mp.cpu_count() - 1)) as pool:
        for r in sorted(evaluate(pool, cands, seeds), key=lambda r: r["mean_ratio"]):
            print(f"{r['mean_ratio']:.4f} worst {r['worst_ratio']:.4f} score {r['mean_score']:.1f} plan<= {r['max_plan_s']:.3f}s {r['params']}")
