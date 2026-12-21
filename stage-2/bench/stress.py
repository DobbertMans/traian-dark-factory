"""Worst-case planner latency: 300 deployments x 30 packages, 100 packages (75 shareable), 30
releases each, 600 advisories, every deployment on every window, nearly every exposure open."""
import _env  # noqa: F401
import random
import time

from app.planner import Adv, View, plan


def build(seed=1):
    rng = random.Random(seed)
    pkgs = [("plain" if i % 4 == 0 else ("wren", "heron", "crane")[i % 3], f"lib{i:03}") for i in range(100)]
    releases = {p: [(v,) for v in range(30)] for p in pkgs}
    text = {(p, (v,)): f"{v}.0.0" for p in pkgs for v in range(30)}
    advisories, by_pkg = {}, {p: [] for p in pkgs}
    for n in range(600):
        p = rng.choice(pkgs)
        lo = rng.randrange(0, 20)
        advisories[f"A{n}"] = Adv(p, [((lo,), (lo + rng.randrange(1, 10),))], rng.randint(5, 100),
                                  rng.randint(1, 900), rng.randrange(0, 30))
        by_pkg[p].append(f"A{n}")
    deps, exposures = {}, {}
    for d in range(300):
        run = {p: (rng.randrange(0, 12),) for p in rng.sample(pkgs, 30)}
        deps[f"d{d:03}"] = (rng.randint(1, 5), tuple(range(7)), run)
        for p, v in run.items():
            for aid in by_pkg[p]:
                if advisories[aid].covers(v):
                    exposures[(f"d{d:03}", aid)] = rng.randrange(0, 30)
    return View(deployments=deps, releases=releases, text=text, yanked=set(), advisories=advisories,
                by_package=by_pkg, exposures=exposures, frozen={})


if __name__ == "__main__":
    view = build()
    print("open exposures:", len(view.exposures))
    for slots in (0, 18, 150, 1000):
        t = time.perf_counter()
        out = plan(view, 40, slots)
        print(f"slots={slots:5d} upgrades={len(out):5d} {time.perf_counter() - t:.3f}s")
