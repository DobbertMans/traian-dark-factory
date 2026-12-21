"""Play quarters over HTTP against the real service (world_4.World + its audit), for the shipped
planner and the section 14 baseline, and record loss and request latency.

    python bench/http_check.py [--seeds 1,2,3] [--profile default|large|small] [--out results.json]
"""
import _env  # noqa: F401
import argparse
import json
import pathlib
import socket
import subprocess
import sys
import tempfile
import time

import httpx
import world_4 as w
from sweep import SIZES, sizes

HERE = pathlib.Path(__file__).resolve().parent


class TimedHttp(w.Http):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.plan_times, self.times, self.worst = [], [], (0.0, None)

    def _timed(self, method, path, **kwargs):
        t = time.monotonic()
        r = super()._timed(method, path, **kwargs)
        dt = time.monotonic() - t
        self.times.append(dt)
        if dt > self.worst[0]:
            self.worst = (dt, f"{method} {path}")
        if path == "/plans":
            self.plan_times.append(dt)
        return r


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def serve(baseline):
    port, data = free_port(), tempfile.mkdtemp()
    cmd = [sys.executable, str(HERE / "serve.py"), str(port), data] + (["--baseline"] if baseline else [])
    proc = subprocess.Popen(cmd)
    url = f"http://127.0.0.1:{port}"
    for _ in range(200):
        try:
            if httpx.get(url + "/health", timeout=1).status_code == 200:
                return proc, url
        except httpx.HTTPError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("service did not start")


def pct(xs, q):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(q * len(xs)))], 4) if xs else None


def play(seed, size, wprofile, baseline):
    if baseline:           # the starting policy is slow in pure Python: play it in-process
        from run_quarter import run
        import baseline as policy
        loss = run(seed, policy.baseline, None, profile=wprofile, **sizes(wprofile, size))[0]
        return dict(loss=loss)
    proc, url = serve(baseline)
    try:
        svc = TimedHttp(url)
        world = w.World(w.make_quarter(seed, profile=wprofile, **sizes(wprofile, size)), svc, 4)
        world.play()
        w.audit(world, days="all")
        svc.close()
        return dict(loss=world.result.loss, calls=svc.calls, slowest_s=round(svc.slowest, 4),
                    slowest_req=svc.worst[1], p50_s=pct(svc.times, .5), p99_s=pct(svc.times, .99),
                    plan_p50_s=pct(svc.plan_times, .5), plan_p99_s=pct(svc.plan_times, .99),
                    plan_max_s=round(max(svc.plan_times), 4), audit="ok")
    finally:
        proc.terminate()
        proc.wait(10)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", default="101,102")
    ap.add_argument("--size", default="default")
    ap.add_argument("--wprofile", default="standard")
    ap.add_argument("--out", default=str(HERE / "http_results.json"))
    a = ap.parse_args()
    rows = []
    for seed in map(int, a.seeds.split(",")):
        base = play(seed, a.size, a.wprofile, True)
        cand = play(seed, a.size, a.wprofile, False)
        ratio = round(cand["loss"] / base["loss"], 4)
        rows.append(dict(profile=a.wprofile, size=a.size, seed=seed, ratio=ratio, baseline=base, candidate=cand))
        print(seed, a.wprofile, a.size, "ratio", ratio, "cand plan p99", cand["plan_p99_s"],
              "slowest", cand["slowest_s"], flush=True)
    pathlib.Path(a.out).write_text(json.dumps(rows, indent=1))
