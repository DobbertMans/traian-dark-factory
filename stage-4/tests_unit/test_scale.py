"""Scale timing: 300 deployments, 100 packages, 600 advisories, 90 days of scans."""
import os
import random
import tempfile
import time
import unittest

from fastapi.testclient import TestClient


class ScaleTest(unittest.TestCase):
    def test_historical_reads_under_budget(self):
        os.environ["DATA_DIR"] = tempfile.mkdtemp()
        from app import main
        main.store = None
        c = TestClient(main.app)
        R = random.Random(1)
        deps = [{"deployment_id": f"d{i}", "team_id": "t1", "criticality": R.randint(1, 5), "windows": [i % 7]}
                for i in range(300)]
        c.post("/_test/reset", json={"teams": [{"team_id": "t1", "token": "T"}], "deployments": deps,
                                     "feed_token": "F", "scanner_token": "S", "ops_token": "O"})
        st = main.store
        from app import mutations
        # Apply directly (no HTTP / fsync) to build a large history quickly.
        def op(name, args):
            st.state, _ = mutations.apply_entry(st.state, {"op": name, "args": args})
        pk = [f"p{i}" for i in range(100)]
        for p in pk:
            for v in range(10):
                op("releases", {"ecosystem": "plain", "package": p, "version": f"1.{v}.0", "day": 0, "requires": []})
        for a in range(600):
            op("advisories", {"advisory_id": f"A{a}", "ecosystem": "plain", "package": R.choice(pk),
                              "ranges": [[None, f"1.{R.randint(1, 9)}.0"]], "severity": R.randint(0, 100),
                              "likelihood": 1, "day": 0})
        for day in range(90):
            for d in R.sample(deps, 30):
                op("scans", {"deployment_id": d["deployment_id"], "day": day,
                             "packages": [["plain", p, f"1.{R.randint(0, 9)}.0"] for p in R.sample(pk, 30)]})
            if day % 10 == 9:
                op("scans", {"deployment_id": "d0", "day": day - 5, "packages": []})   # late scan
        # Startup (Store._load) and /_test/import pre-build the current timelines; mirror that,
        # timing it separately against the 10 s import budget.
        t = time.perf_counter()
        st.state.now()
        self.assertLess(time.perf_counter() - t, 5.0)
        h = {"Authorization": "Bearer O"}
        worst = 0.0
        for q in ("/summary", "/exposures?limit=500", "/summary?as_of=45", "/summary?as_of=30&known=60",
                  "/exposures?as_of=40&known=80&limit=500", "/summary?as_of=88&known=89"):
            t = time.perf_counter()
            r = c.get(q, headers=h)
            dt = time.perf_counter() - t
            print(f"{q}: {dt*1000:.0f}ms")
            worst = max(worst, dt)
            self.assertEqual(r.status_code, 200, q)
        self.assertLess(worst, 0.8, f"slowest historical read {worst:.3f}s")
        main.store.db.close()
        main.store = None


if __name__ == "__main__":
    unittest.main()
