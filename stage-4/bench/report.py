"""Baseline (stage-4 starting policy) vs shipped planner on tuning and held-out seeds, every profile of
world_4.PROFILES, with the in-process world_4 rule 3/4 checks on every plan.  Writes
bench/results.json.    python bench/report.py"""
import _env  # noqa: F401
import json
import multiprocessing as mp
import pathlib

import app.planner as pc
import baseline
from run_quarter import run
from sweep import HELD, TUNE, bases, sizes


def pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 4)


def one(args):
    split, (prof, size, seed), lb = args
    lc, sc, _ = run(seed, pc.plan, pc.DEFAULT, audit=True, profile=prof, **sizes(prof, size))
    return dict(split=split, profile=prof, size=size, seed=seed, baseline_loss=lb, candidate_loss=lc,
                ratio=round(lc / lb, 4), plan_p50_s=pct(sc.plan_times, .5), plan_p99_s=pct(sc.plan_times, .99),
                plan_max_s=round(max(sc.plan_times), 4), rules="world_4 rule 3/4 checks passed on every plan")


if __name__ == "__main__":
    seeds = [("tune", s) for s in TUNE] + [("held", s) for s in HELD]
    with mp.Pool(max(1, mp.cpu_count() - 1)) as pool:
        losses = bases(pool, [s for _, s in seeds])     # starting-policy losses (cached: it is slow)
        rows = pool.map(one, [(sp, s, lb) for (sp, s), lb in zip(seeds, losses)])
    summary = {}
    for split in ("tune", "held"):
        r = [x for x in rows if x["split"] == split]
        by_profile = {}
        for pr in sorted({x["profile"] for x in r}):
            q = [x["ratio"] for x in r if x["profile"] == pr]
            by_profile[pr] = dict(n=len(q), mean_ratio=round(sum(q) / len(q), 4), worst_ratio=max(q))
        summary[split] = dict(n=len(r), mean_ratio=round(sum(x["ratio"] for x in r) / len(r), 4),
                              worst_ratio=max(x["ratio"] for x in r), by_profile=by_profile,
                              plan_max_s=max(x["plan_max_s"] for x in r))
    path = pathlib.Path(__file__).with_name("results.json")
    out = dict(params=pc.DEFAULT.__dict__, summary=summary, quarters=rows)
    if path.exists():
        out.update({k: v for k, v in json.loads(path.read_text()).items() if k not in out})
    path.write_text(json.dumps(out, indent=1))
    print(json.dumps(summary, indent=1))
