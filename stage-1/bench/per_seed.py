import _env  # noqa: F401
import sys, json, pathlib, multiprocessing as mp
import app.planner as pc
from sweep import *
if __name__ == "__main__":
    params = json.loads(sys.argv[1])
    with mp.Pool(9) as pool:
        bases = dict(((p, s), l) for p, s, l in pool.map(base_job, HELD))
        for w, p, s, l, pt in pool.map(job, [(0, p, s, params) for p, s in HELD]):
            print(p, s, bases[(p, s)], l, round(l / bases[(p, s)], 3))
