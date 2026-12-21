"""Differential check: as_of/known views (with timeline reuse) equal a from-scratch replay
of only the entries accepted before the `known` cutoff."""
import random
import unittest

from app import mutations
from app.storage import INF, View


def _snap(v):
    return sorted((k, e["opened_day"], e["fix_by"], v.exposure_view(e)["version"],
                   v.exposure_view(e)["exploited"], v.exposure_view(e)["accepted_until"])
                  for k, e in v.exposures.items())


class KnownDiffTest(unittest.TestCase):
    def test_random_histories(self):
        for seed in range(25):
            R = random.Random(seed)
            log = [{"op": "reset", "args": {"teams": [["t", "T"]], "deployments": [[f"d{i}", "t", 3, [0]] for i in range(6)],
                                            "feed": "F", "scanner": "S", "ops": "O"}}]
            for v in range(5):
                log.append({"op": "releases", "args": {"ecosystem": "plain", "package": "p", "version": f"1.{v}.0", "day": 0, "requires": []}})
            s = mutations.replay(log)
            day, nadv = 0, 0
            for _ in range(120):
                r = R.random()
                if r < 0.5:
                    d = max(0, s.max_day - R.randint(0, 14)) if R.random() < 0.4 else s.max_day + R.randint(0, 2)
                    d = max(d, s.max_day - 14)
                    e = {"op": "scans", "args": {"deployment_id": f"d{R.randint(0, 5)}", "day": d,
                                                 "packages": [["plain", "p", f"1.{R.randint(0, 4)}.0"]] if R.random() < 0.9 else []}}
                elif r < 0.65:
                    nadv += 1
                    e = {"op": "advisories", "args": {"advisory_id": f"A{nadv}", "ecosystem": "plain", "package": "p",
                                                      "ranges": [[None, f"1.{R.randint(1, 4)}.0"]], "severity": R.randint(0, 100),
                                                      "likelihood": 1, "day": s.max_day + R.randint(0, 2)}}
                elif r < 0.8 and nadv:
                    e = {"op": "amendments", "args": {"advisory_id": f"A{R.randint(1, nadv)}", "day": s.max_day + R.randint(0, 1),
                                                      "ranges": [[f"1.{R.randint(0, 2)}.0", None]]}}
                    if s.advisories[e["args"]["advisory_id"]]["withdrawn_day"] is not None:
                        continue
                elif r < 0.85 and nadv:
                    aid = f"A{R.randint(1, nadv)}"
                    if s.advisories[aid]["withdrawn_day"] is not None or s.advisories[aid]["exploited_day"] is not None:
                        continue
                    day_ = s.max_day + 1
                    e = {"op": "exploited", "args": {"advisory_id": aid, "day": day_,
                                                     "since": R.randint(s.advisories[aid]["published_day"], day_)}}
                elif r < 0.9 and s.exposures:
                    did, aid = R.choice(sorted(s.exposures))
                    e = {"op": "acceptances", "args": {"deployment_id": did, "advisory_id": aid, "day": s.max_day,
                                                       "until": s.max_day + R.randint(0, 5)}}
                elif r < 0.95 and nadv:
                    aid = f"A{R.randint(1, nadv)}"
                    if s.advisories[aid]["withdrawn_day"] is not None:
                        continue
                    e = {"op": "withdrawal", "args": {"advisory_id": aid, "day": s.max_day + R.randint(0, 1)}}
                else:
                    e = {"op": "changes", "args": {"deployment_id": f"d{R.randint(0, 5)}", "day": s.max_day + 1, "criticality": R.randint(1, 5)}}
                log.append(e)
                s, _ = mutations.apply_entry(s, e)
                s.now()   # keep caches warm, as the service does
            for _ in range(30):
                D = R.randint(0, s.max_day)
                K = R.randint(D, s.max_day)
                got = s.view_at(D, K)
                # reference: replay only entries accepted before the first one with day > K
                prefix = [log[0]]
                for e in log[1:]:
                    if e["args"]["day"] > K:
                        break
                    prefix.append(e)
                ref = mutations.replay(prefix)
                exp = View(ref, D, INF)
                self.assertEqual(_snap(got), _snap(exp), f"seed {seed} D={D} K={K}")


if __name__ == "__main__":
    unittest.main()
