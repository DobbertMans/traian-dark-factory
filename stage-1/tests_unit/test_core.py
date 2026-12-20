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
        self.assertEqual(p.json()["plan"]["upgrades"], [{"deployment_id": "d1", "package": "libz", "version": "1.2.0"}])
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


if __name__ == "__main__":
    unittest.main()
