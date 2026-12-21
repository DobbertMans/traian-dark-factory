import _env  # noqa: F401
import sys, time, pathlib
import world_2 as w
from fake_service import FakeService
import app.planner as pc
import baseline

def run(seed, planner, params=None, audit=False, **kw):
    q = w.make_quarter(seed, **kw)
    svc = FakeService(planner, params)
    t = time.time()
    world = w.World(q, svc, 2)
    world.play()
    if audit:
        w.audit(world)
    return world.result.loss, svc, time.time() - t

if __name__ == "__main__":
    for seed in (1, 2):
        lb, sb, tb = run(seed, baseline.baseline, audit=True)
        lc, sc, tc = run(seed, pc.plan, pc.Params(), audit=True)
        print(seed, lb, lc, round(lc / lb, 4), round(tb, 1), round(tc, 1), max(sc.plan_times))
