import os
import tempfile
import unittest

from fastapi.testclient import TestClient

RESET = {"teams": [{"team_id": "t1", "token": "T1"}, {"team_id": "t2", "token": "T2"}],
         "deployments": [{"deployment_id": "d1", "team_id": "t1", "criticality": 3, "windows": [0, 3]},
                         {"deployment_id": "d2", "team_id": "t2", "criticality": 1, "windows": [1]}],
         "feed_token": "F", "scanner_token": "S", "ops_token": "O"}


def H(tok, key=None):
    h = {"Authorization": f"Bearer {tok}"}
    if key:
        h["Idempotency-Key"] = key
    return h


class CoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        os.environ["DATA_DIR"] = self.dir
        from app import main
        main.store = None
        self.main = main
        self.c = TestClient(main.app)
        self.assertEqual(self.c.post("/_test/reset", json=RESET).status_code, 204)

    def restart(self):
        self.main.store.db.close()
        self.main.store = None
        self.c = TestClient(self.main.app)

    def post(self, path, tok, body, key):
        return self.c.post(path, json=body, headers=H(tok, key))

    def test_flow(self):
        c = self.c
        self.assertEqual(c.get("/health").status_code, 200)
        self.assertEqual(self.post("/releases", "F", {"package": "libz", "version": "1.0.0", "day": 0}, "r1").status_code, 201)
        self.assertEqual(self.post("/releases", "F", {"package": "libz", "version": "1.2.0", "day": 0}, "r2").status_code, 201)
        r = self.post("/releases", "F", {"package": "libz", "version": "1.2.0", "day": 0}, "r3")
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "already_released"))
        r = self.post("/deployments/d1/scans", "S", {"day": 4, "packages": [{"package": "libz", "version": "1.0.0"}]}, "s1")
        self.assertEqual(r.status_code, 200)
        r = self.post("/advisories", "F", {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": "1.0.0", "fixed": "1.2.0"}],
                                          "severity": 75, "likelihood": 120, "day": 5}, "a1")
        self.assertEqual(r.status_code, 201, r.text)
        ex = c.get("/exposures", headers=H("O")).json()
        self.assertEqual(ex["exposures"][0]["fix_by"], 35)
        self.assertEqual(c.get("/exposures", headers=H("T2")).json()["exposures"], [])
        self.assertEqual(c.get("/deployments/d1", headers=H("T2")).status_code, 404)
        r = self.post("/releases", "F", {"package": "libz", "version": "1.3.0", "day": 2}, "r4")
        self.assertEqual(r.json()["error"]["code"], "stale_time")
        r2 = self.post("/releases", "F", {"package": "libz", "version": "1.3.0", "day": 2}, "r4")
        self.assertEqual(r2.json(), r.json())
        self.assertEqual(self.post("/releases", "F", {"package": "libz", "version": "1.4.0", "day": 9}, "r4").status_code, 409)
        p = self.post("/plans", "O", {"day": 7, "slots": 5}, "p1")
        self.assertEqual(p.json()["plan"]["upgrades"], [{"deployment_id": "d1", "ecosystem": "plain", "package": "libz", "version": "1.2.0"}])
        summ = c.get("/summary", headers=H("O")).json()
        exp = c.get("/_test/export").json()
        self.restart()
        self.assertEqual(self.c.get("/summary", headers=H("O")).json(), summ)
        self.assertEqual(self.post("/plans", "O", {"day": 7, "slots": 5}, "p1").json(), p.json())
        self.c.post("/_test/reset", json=RESET)
        self.assertEqual(self.c.post("/_test/import", json=exp).status_code, 204)
        self.assertEqual(self.c.get("/summary", headers=H("O")).json(), summ)
        self.assertEqual(self.c.post("/_test/import", json={"x": 1}).status_code, 422)

    def test_validation_and_auth(self):
        self.assertEqual(self.c.get("/summary").status_code, 401)
        self.assertEqual(self.c.get("/summary", headers=H("T1")).status_code, 403)
        self.assertEqual(self.post("/releases", "F", {"package": "libz", "version": "01.0.0", "day": 0}, "k").status_code, 422)
        self.assertEqual(self.post("/releases", "F", {"package": "libz", "version": "1.0.0", "day": 0, "x": 1}, "k").status_code, 422)
        self.assertEqual(self.c.post("/releases", json={"package": "libz", "version": "1.0.0", "day": 0}, headers=H("F")).status_code, 422)
        r = self.post("/tokens", "O", {"team_id": "t1", "token": "N1", "day": 1}, "t")
        self.assertEqual(r.json(), {"token": {"team_id": "t1", "day": 1}})
        self.assertEqual(self.c.get("/deployments/d1", headers=H("T1")).status_code, 401)
        self.assertEqual(self.c.get("/deployments/d1", headers=H("N1")).status_code, 200)
        self.assertEqual(self.post("/tokens", "O", {"role": "feed", "token": "T1", "day": 1}, "t2").json()["error"]["code"], "token_taken")

    def test_tokens_bad_team_id(self):
        for tid in ("", "bad id!"):
            r = self.post("/tokens", "O", {"team_id": tid, "token": "X", "day": 0}, "bt" + str(len(tid)))
            self.assertEqual(r.status_code, 422)

    def test_stage2_ecosystems_yanks_freezes_slots(self):
        P = self.post
        for i, v in enumerate(["1.9", "2.0", "2.0.0.1"]):
            self.assertEqual(P("/releases", "F", {"ecosystem": "heron", "package": "libz", "version": v, "day": 0}, f"h{i}").status_code, 201)
        r = P("/releases", "F", {"ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 0}, "hdup")
        self.assertEqual(r.json()["error"]["code"], "already_released")
        self.assertEqual(P("/releases", "F", {"ecosystem": "bogus", "package": "libz", "version": "1.0.0", "day": 0}, "x").status_code, 422)
        self.assertEqual(P("/releases", "F", {"ecosystem": "heron", "package": "libz", "version": "1.0.0-1", "day": 0}, "x2").status_code, 422)
        for d in ("d1", "d2"):
            self.assertEqual(P(f"/deployments/{d}/scans", "S", {"day": 0, "packages": [{"ecosystem": "heron", "package": "libz", "version": "1.9"}]}, "s" + d).status_code, 200)
        r = P("/advisories", "F", {"advisory_id": "H1", "ecosystem": "heron", "package": "libz", "ranges": [{"introduced": None, "fixed": "2.0"}],
                                  "severity": 95, "likelihood": 1, "day": 0}, "ah")
        self.assertEqual(r.json()["advisory"]["ranges"], [{"introduced": None, "fixed": "2.0"}])
        ex = self.c.get("/exposures?ecosystem=heron", headers=H("O")).json()["exposures"]
        self.assertEqual([(e["deployment_id"], e["ecosystem"], e["version"]) for e in ex], [("d1", "heron", "1.9"), ("d2", "heron", "1.9")])
        self.assertEqual(self.c.get("/exposures?ecosystem=plain", headers=H("O")).json()["exposures"], [])
        self.assertEqual(self.c.get("/exposures?ecosystem=x", headers=H("O")).status_code, 422)
        y = P("/yanks", "F", {"ecosystem": "heron", "package": "libz", "version": "2.0.0", "day": 1}, "y1")
        self.assertEqual(y.json(), {"yank": {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 1}})
        self.assertEqual(P("/yanks", "F", {"ecosystem": "heron", "package": "libz", "version": "2.0", "day": 1}, "y2").json()["error"]["code"], "already_yanked")
        self.assertEqual(P("/yanks", "F", {"ecosystem": "heron", "package": "libz", "version": "3.0", "day": 1}, "y3").json()["error"]["code"], "unknown_release")
        self.assertEqual(P("/freezes", "T1", {"deployment_id": "d2", "from": 1, "until": 2, "day": 1}, "f0").status_code, 404)
        self.assertEqual(P("/freezes", "O", {"deployment_id": "d2", "from": 0, "until": 2, "day": 1}, "f1").status_code, 422)
        f = P("/freezes", "T1", {"deployment_id": "d1", "from": 7, "until": 7, "day": 1}, "f2")
        self.assertEqual(f.status_code, 201)
        # d2 window is day%7==1; d1 window 0,3. Day 8: d2 open, d1 not in window. Both should share slot when allowed.
        self.post("/deployments/d1/changes", "O", {"day": 1, "windows": [1]}, "c1")
        p = P("/plans", "O", {"day": 8, "slots": 1}, "p8").json()["plan"]["upgrades"]
        self.assertEqual(p, [{"deployment_id": "d1", "ecosystem": "heron", "package": "libz", "version": "2.0.0.1"},
                             {"deployment_id": "d2", "ecosystem": "heron", "package": "libz", "version": "2.0.0.1"}])

    def test_import_stage1_document(self):
        import hashlib, json
        log = [{"op": "reset", "args": {"teams": [["t1", "T1"]], "deployments": [["d1", "t1", 3, [0]]], "feed": "F", "scanner": "S", "ops": "O"}},
               {"op": "releases", "args": {"package": "libz", "version": "1.0.0", "day": 2}},
               {"op": "scans", "args": {"deployment_id": "d1", "day": 3, "packages": [["libz", "1.0.0"]]}}]
        resp = {"release": {"package": "libz", "version": "1.0.0", "day": 2}}
        idem = [["feed", "k1", {"fp": "/releases\n" + json.dumps({"day": 2, "package": "libz", "version": "1.0.0"}, sort_keys=True, separators=(",", ":")),
                                "status": 201, "body": resp}]]
        c = lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"))
        sig = hashlib.sha256(("exposure-stage1-export" + c(log) + c(idem)).encode()).hexdigest()
        r = self.c.post("/_test/import", json={"format": "exposure-export-v1", "log": log, "idem": idem, "sig": sig})
        self.assertEqual(r.status_code, 204)
        d = self.c.get("/deployments/d1", headers=H("O")).json()["deployment"]
        self.assertEqual(d["packages"], [{"ecosystem": "plain", "package": "libz", "version": "1.0.0"}])
        r = self.post("/releases", "F", {"package": "libz", "version": "1.0.0", "day": 2}, "k1")
        self.assertEqual((r.status_code, r.json()), (201, resp))
        self.assertEqual(self.post("/releases", "F", {"package": "libz", "version": "1.1.0", "day": 2}, "k2").json()["error"]["code"], "stale_time")

    def _example(self, slots, day=7):
        P = self.post
        rel = lambda pkg, v, req, k: P("/releases", "F", dict({"ecosystem": "wren", "package": pkg, "version": v, "day": 0}, **({"requires": req} if req else {})), k)
        lt11 = [{"package": "libz", "range": {"introduced": None, "fixed": "1.1.0"}}]
        r = rel("libz", "1.0.0", None, "r1"); self.assertEqual(r.json()["release"]["requires"], [])
        rel("libz", "1.1.0", None, "r2"); rel("libz", "2.0.0", None, "r3")
        rel("api", "1.0.0", lt11, "r4"); rel("worker", "1.0.0", lt11, "r5")
        r = rel("api", "2.0.0", [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": None}}], "r6")
        self.assertEqual(r.json()["release"]["requires"], [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": None}}])
        rel("worker", "2.0.0", [{"package": "libz", "range": {"introduced": "1.1.0", "fixed": "2.0.0"}}], "r7")
        P("/deployments/d1/scans", "S", {"day": 1, "packages": [{"ecosystem": "wren", "package": p, "version": "1.0.0"} for p in ("libz", "api", "worker")]}, "s1")
        P("/advisories", "F", {"advisory_id": "A1", "ecosystem": "wren", "package": "libz", "ranges": [{"introduced": None, "fixed": "1.1.0"}],
                               "severity": 50, "likelihood": 1, "day": 2}, "a1")
        return P("/plans", "O", {"day": day, "slots": slots}, "p")

    def test_stage3_requires_via_and_coupgrade(self):
        p = self._example(3).json()["plan"]["upgrades"]
        self.assertEqual(sorted((u["package"], u["version"]) for u in p), [("api", "2.0.0"), ("libz", "1.1.0"), ("worker", "2.0.0")])
        ex = self.c.get("/exposures", headers=H("O")).json()["exposures"]
        self.assertEqual(ex[0]["via"], ["api", "worker"])
        bad = {"ecosystem": "wren", "package": "x", "version": "1.0.0", "day": 7, "requires": [{"package": "x", "range": {"introduced": None, "fixed": None}}]}
        self.assertEqual(self.post("/releases", "F", bad, "b1").status_code, 422)

    def test_stage3_two_slots_no_plan(self):
        self.assertEqual(self._example(2).json()["plan"]["upgrades"], [])

    def test_stage3_as_of(self):
        self._example(3)
        self.post("/deployments/d1/scans", "S", {"day": 8, "packages": [{"ecosystem": "wren", "package": "libz", "version": "1.1.0"}]}, "s9")
        self.post("/deployments/d1/changes", "O", {"day": 9, "criticality": 5}, "c9")
        g = lambda q: self.c.get(q, headers=H("O"))
        self.assertEqual(g("/exposures").json()["exposures"], [])
        old = g("/exposures?as_of=7").json()["exposures"]
        self.assertEqual((old[0]["version"], old[0]["via"]), ("1.0.0", ["api", "worker"]))
        self.assertEqual(g("/exposures?as_of=1").json()["exposures"], [])
        self.assertEqual(g("/summary?as_of=7").json(), {"day": 7, "open_exposures": 1, "overdue": 0, "exploited_open": 0, "risk": 150})
        d = g("/deployments/d1?as_of=8").json()["deployment"]
        self.assertEqual((d["criticality"], d["last_scan_day"], len(d["packages"])), (3, 8, 1))
        self.assertIsNone(g("/deployments/d1?as_of=0").json()["deployment"]["last_scan_day"])
        for bad in ("10", "-1", "x", "01"):
            self.assertEqual(g("/exposures?as_of=" + bad).status_code, 422, bad)
        self.assertEqual(g("/exposures?limit=0&as_of=x").json()["error"]["message"].startswith("limit"), True)

    def test_import_older_doc_sets_floor(self):
        import hashlib, json
        log = [{"op": "reset", "args": {"teams": [["t1", "T1"]], "deployments": [["d1", "t1", 3, [0]]], "feed": "F", "scanner": "S", "ops": "O"}},
               {"op": "releases", "args": {"ecosystem": "heron", "package": "libz", "version": "1.0", "day": 5}}]
        c = lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"))
        sig = hashlib.sha256(("exposure-stage2-export" + c(log) + c([])).encode()).hexdigest()
        self.assertEqual(self.c.post("/_test/import", json={"format": "exposure-export-v2", "log": log, "idem": [], "sig": sig}).status_code, 204)
        self.assertEqual(self.c.get("/summary?as_of=4", headers=H("O")).status_code, 422)
        self.assertEqual(self.c.get("/summary?as_of=5", headers=H("O")).status_code, 200)
        exp = self.c.get("/_test/export").json()
        self.restart()
        self.assertEqual(self.c.get("/summary?as_of=4", headers=H("O")).status_code, 422)
        self.c.post("/_test/import", json=exp)
        self.assertEqual(self.c.get("/summary?as_of=4", headers=H("O")).status_code, 422)

    def _s4_base(self):
        P = self.post
        for i, v in enumerate(["1.0.0", "1.2.0", "1.5.0"]):
            P("/releases", "F", {"package": "libz", "version": v, "day": 0}, f"r{i}")
        P("/deployments/d1/scans", "S", {"day": 1, "packages": [{"package": "libz", "version": "1.0.0"}]}, "s1")
        P("/advisories", "F", {"advisory_id": "A1", "package": "libz", "ranges": [{"introduced": None, "fixed": "1.2.0"}],
                               "severity": 50, "likelihood": 1, "day": 2}, "a1")

    def test_stage4_amend_withdraw_flag(self):
        P, g = self.post, lambda q: self.c.get(q, headers=H("O"))
        self._s4_base()
        self.assertEqual(g("/exposures").json()["exposures"][0]["fix_by"], 92)
        r = P("/advisories/A1/amendments", "F", {"day": 5, "severity": 95}, "m1").json()["advisory"]
        self.assertEqual((r["severity"], r["amended_day"], r["withdrawn_day"]), (95, 5, None))
        self.assertEqual(g("/exposures").json()["exposures"][0]["fix_by"], 9)          # moves with severity
        self.assertEqual(g("/exposures?as_of=4").json()["exposures"][0]["fix_by"], 92)  # severity on the day read
        self.assertEqual(P("/advisories/A1/amendments", "F", {"day": 5}, "m2").status_code, 422)
        self.assertEqual(P("/advisories/A1/exploited", "F", {"day": 6, "since": 1}, "x0").json()["error"]["code"], "before_publication")
        self.assertEqual(P("/advisories/A1/exploited", "F", {"day": 6, "since": 7}, "x1").status_code, 422)
        self.assertEqual(P("/advisories/A1/exploited", "F", {"day": 6, "since": 3}, "x2").json()["advisory"]["exploited_day"], 3)
        self.assertTrue(g("/exposures?as_of=3").json()["exposures"][0]["exploited"])
        self.assertFalse(g("/exposures?as_of=2").json()["exposures"][0]["exploited"])
        P("/advisories/A1/amendments", "F", {"day": 7, "ranges": [{"introduced": "1.1.0", "fixed": None}]}, "m3")
        self.assertEqual(g("/exposures").json()["exposures"], [])
        self.assertEqual(len(g("/exposures?as_of=6").json()["exposures"]), 1)
        P("/advisories/A1/amendments", "F", {"day": 8, "ranges": [{"introduced": None, "fixed": None}]}, "m4")
        self.assertEqual(g("/exposures").json()["exposures"][0]["opened_day"], 8)
        w = P("/advisories/A1/withdrawal", "F", {"day": 9}, "w1").json()["advisory"]
        self.assertEqual(w["withdrawn_day"], 9)
        self.assertEqual(g("/exposures").json()["exposures"], [])
        for path, body in (("amendments", {"day": 9, "severity": 1}), ("withdrawal", {"day": 9}), ("exploited", {"day": 9})):
            self.assertEqual(P(f"/advisories/A1/{path}", "F", body, "z" + path).json()["error"]["code"], "withdrawn")

    def test_stage4_late_scan_and_known(self):
        P, g = self.post, lambda q: self.c.get(q, headers=H("O"))
        self._s4_base()
        P("/deployments/d1/scans", "S", {"day": 10, "packages": [{"package": "libz", "version": "1.0.0"}]}, "s10")
        P("/releases", "F", {"package": "other", "version": "1.0.0", "day": 20}, "r20")
        # late scan for day 6 says it ran 1.2.0 on days 6..9
        r = P("/deployments/d1/scans", "S", {"day": 6, "packages": [{"package": "libz", "version": "1.2.0"}]}, "s6")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["deployment"]["last_scan_day"], 10)
        self.assertEqual(P("/deployments/d1/scans", "S", {"day": 5, "packages": []}, "s5").json()["error"]["code"], "stale_time")
        self.assertEqual(g("/exposures?as_of=7").json()["exposures"], [])
        now = g("/exposures").json()["exposures"]
        self.assertEqual(now[0]["opened_day"], 10)
        # as known at end of day 10 (before the late scan arrived on day 20)
        old = g("/exposures?as_of=7&known=10").json()["exposures"]
        self.assertEqual((old[0]["opened_day"], old[0]["version"]), (2, "1.0.0"))
        self.assertEqual(g("/deployments/d1?as_of=7").json()["deployment"]["last_scan_day"], 6)
        self.assertEqual(g("/summary?known=10").status_code, 422)
        self.assertEqual(g("/summary?as_of=7&known=6").status_code, 422)
        self.assertEqual(g("/summary?as_of=7&known=21").status_code, 422)
        self.assertEqual(g("/summary?as_of=7&known=10").json()["open_exposures"], 1)

    def test_stage4_acceptances(self):
        P, g = self.post, lambda q: self.c.get(q, headers=H("O"))
        self._s4_base()
        self.assertEqual(P("/acceptances", "T2", {"deployment_id": "d1", "advisory_id": "A1", "until": 9, "day": 3}, "q0").status_code, 404)
        self.assertEqual(P("/acceptances", "T1", {"deployment_id": "d1", "advisory_id": "NOPE", "until": 9, "day": 3}, "q1").json()["error"]["code"], "not_exposed")
        self.assertEqual(P("/acceptances", "T1", {"deployment_id": "d1", "advisory_id": "A1", "until": 2, "day": 3}, "q2").status_code, 422)
        a = P("/acceptances", "T1", {"deployment_id": "d1", "advisory_id": "A1", "until": 200, "day": 3}, "q3")
        self.assertEqual(a.json(), {"acceptance": {"deployment_id": "d1", "advisory_id": "A1", "from": 3, "until": 200}})
        P("/releases", "F", {"package": "x", "version": "1.0.0", "day": 100}, "r100")
        e = g("/exposures").json()["exposures"][0]
        self.assertEqual((e["accepted_until"], e["overdue"]), (200, False))
        self.assertEqual(g("/summary").json()["risk"], 0)
        self.assertIsNone(g("/exposures?as_of=2").json()["exposures"][0]["accepted_until"])
        self.assertEqual(P("/plans", "O", {"day": 105, "slots": 5}, "pl").json()["plan"]["upgrades"], [])

    def test_import_v3_floors(self):
        import hashlib, json
        log = [{"op": "reset", "args": {"teams": [["t1", "T1"]], "deployments": [["d1", "t1", 3, [0]]], "feed": "F", "scanner": "S", "ops": "O"}},
               {"op": "releases", "args": {"ecosystem": "plain", "package": "libz", "version": "1.0.0", "day": 30, "requires": []}}]
        c = lambda x: json.dumps(x, sort_keys=True, separators=(",", ":"))
        sig = hashlib.sha256(("exposure-stage3-export" + c(log) + c([])).encode()).hexdigest()
        self.assertEqual(self.c.post("/_test/import", json={"format": "exposure-export-v3", "log": log, "idem": [], "sig": sig}).status_code, 204)
        P = self.post
        self.assertEqual(P("/deployments/d1/scans", "S", {"day": 29, "packages": []}, "s").json()["error"]["code"], "stale_time")
        self.assertEqual(P("/deployments/d1/scans", "S", {"day": 30, "packages": []}, "s2").status_code, 200)
        self.assertEqual(self.c.get("/summary?as_of=10", headers=H("O")).status_code, 200)
        self.assertEqual(self.c.get("/summary?as_of=10&known=29", headers=H("O")).status_code, 422)
        self.restart()
        self.assertEqual(P("/deployments/d1/scans", "S", {"day": 29, "packages": []}, "s3").json()["error"]["code"], "stale_time")


if __name__ == "__main__":
    unittest.main()
