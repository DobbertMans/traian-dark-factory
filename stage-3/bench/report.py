"""Baseline (spec section 14) vs shipped planner on tuning and held-out seeds, every profile,
with the simulator's own audit on every candidate quarter.  Writes bench/results.json.

    python bench/report.py            (EXPOSURE_TEST_DIR=<dir with world_2.py> if not default)
"""
import _env  # noqa: F401
import json
import multiprocessing as mp
import pathlib

import app.planner as pc
import baseline
from run_quarter import run
from sweep import HELD, PROFILES, TUNE


def one(args):
    split, prof, seed = args
    lb, sb, _ = run(seed, baseline.baseline, None, audit=True, **PROFILES[prof])
    lc, sc, _ = run(seed, pc.plan, pc.DEFAULT, audit=True, **PROFILES[prof])
    return dict(split=split, profile=prof, seed=seed, baseline_loss=lb, candidate_loss=lc,
                ratio=round(lc / lb, 4), score=round(100 * min(1, max(0, 1 - lc / lb)), 1),
                plan_p50_s=pct(sc.plan_times, .5), plan_p99_s=pct(sc.plan_times, .99),
                plan_max_s=round(max(sc.plan_times), 4), audit="ok")


def pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 4)


if __name__ == "__main__":
    jobs = [("tune", p, s) for p, s in TUNE] + [("held", p, s) for p, s in HELD]
    with mp.Pool(max(1, mp.cpu_count() - 1)) as pool:
        rows = pool.map(one, jobs)
    summary = {}
    for split in ("tune", "held"):
        r = [x for x in rows if x["split"] == split]
        summary[split] = dict(
            n=len(r), mean_ratio=round(sum(x["ratio"] for x in r) / len(r), 4),
            worst_ratio=max(x["ratio"] for x in r),
            mean_score=round(sum(x["score"] for x in r) / len(r), 1),
            plan_max_s=max(x["plan_max_s"] for x in r))
    out = dict(params=pc.DEFAULT.__dict__, summary=summary, quarters=rows,
               note="in-process planner latency only; HTTP latency in http_latency (if present)")
    path = pathlib.Path(__file__).with_name("results.json")
    if path.exists():
        prev = json.loads(path.read_text())
        for k in prev:
            if k not in out:
                out[k] = prev[k]
    path.write_text(json.dumps(out, indent=1))
    print(json.dumps(summary, indent=1))
