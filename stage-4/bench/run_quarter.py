import _env  # noqa: F401
import time

import baseline
import app.planner as pc
import world_3 as w
from fake_service import FakeService


def run(seed, planner, params=None, audit=False, profile="standard", **kw):
    """Play one quarter in-process (planner under test behind a fake service); the world's rule 3/4
    checks run on every plan, and `audit` also runs world_2's audit of everything reported."""
    q = w.make_quarter(seed, profile=profile, **kw)
    svc = FakeService(planner, params)
    t = time.time()
    world = w.World(q, svc, 3)
    world.play()
    if audit:
        w.world_2.audit(world)
    return world.result.loss, svc, time.time() - t


if __name__ == "__main__":
    for seed in (1,):
        lb, sb, tb = run(seed, baseline.baseline, audit=True)
        lc, sc, tc = run(seed, pc.plan, pc.DEFAULT, audit=True)
        print(seed, lb, lc, round(lc / lb, 4), round(tb, 1), round(tc, 1), round(max(sc.plan_times), 3))
