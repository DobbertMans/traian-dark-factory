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


if __name__ == "__main__":
    unittest.main()
