"""In-process stand-in for the stage-4 service (interface of world_4.World: reset/get/post). The planner's
exposure/acceptance view is the one the world says the service shows; the rest is built from the requests."""
from __future__ import annotations

import _env  # noqa: F401

import re
import time

from app.planner import Adv, View
from world_3 import order


def key_of(row):
    return (row.get("ecosystem", "plain"), row["package"])


class FakeService:
    def __init__(self, planner, params=None):
        self.planner, self.params = planner, params
        self.calls, self.slowest, self.plan_times = 0, 0.0, []
        self.hist = []

    def close(self):
        pass

    def reconnect(self):
        pass

    def reset(self, body):
        self.dep_rows = {d["deployment_id"]: dict(d) for d in body["deployments"]}
        self.view = View(
            deployments={i: (d["criticality"], tuple(d["windows"]), {})
                         for i, d in self.dep_rows.items()},
            releases={}, text={}, yanked=set(), advisories={}, by_package={}, exposures={}, frozen={},
            needs={}, accepted={}, team={i: d["team_id"] for i, d in self.dep_rows.items()}, history=[])
        self.scan_log = {i: [] for i in self.dep_rows}
        self.adv_rows = {}
        self.accept_log = {}
        self.hi = 0
        self.seq = 0
        self.plans = {}
        self.world = None

    def _running(self, dep):
        log = self.scan_log[dep]
        if not log:
            return {}
        return max(log, key=lambda x: x[:2])[2]

    def _sync(self, day):
        """Planner's view of the exposures and acceptances, as the world says the service shows them."""
        v = self.view
        v.exposures, v.accepted = {}, {}
        for r in self.world.rows_at(day):
            key = (r["deployment_id"], r["advisory_id"])
            v.exposures[key] = r["opened_day"]
            if r["accepted_until"] is not None:
                v.accepted[key] = r["accepted_until"]

    def _rows(self, dep_filter=None, eco=None):
        rows = [r for r in self.world.rows_at(self.world.accepted)
                if (not dep_filter or r["deployment_id"] == dep_filter) and (not eco or r["ecosystem"] == eco)]
        return rows

    def get(self, path, token, **params):
        self.calls += 1
        if path == "/exposures":
            rows = self._rows(params.get("deployment_id"), params.get("ecosystem"))
            after = params.get("after")
            if after:
                d, a = after.split("/")
                rows = [r for r in rows if (r["deployment_id"], r["advisory_id"]) > (d, a)]
            limit = params.get("limit", 100)
            return {"exposures": rows[:limit], "has_more": len(rows) > limit}
        raise KeyError(path)

    def _adv_out(self, aid):
        a = self.view.advisories[aid]
        return {**self.adv_rows[aid], "published_day": a.published_day, "exploited_day": a.exploited_day}

    def post(self, path, token, body, key):
        self.calls += 1
        t0 = time.perf_counter()
        r = self._post(path, body)
        if path != "/plans":
            self.slowest = max(self.slowest, time.perf_counter() - t0)
        return r

    def _post(self, path, body):
        v = self.view
        day = body.get("day", 0)
        m = re.fullmatch(r"/deployments/([^/]+)/scans", path)
        if day < self.hi - (14 if m else 0):
            return 409, {"error": {"code": "stale_time"}}
        self.hi = max(self.hi, day)
        self.seq += 1
        if path == "/releases":
            pkg = key_of(body)
            vk = order(pkg[0], body["version"])
            lst = v.releases.setdefault(pkg, [])
            if vk in lst:
                return 409, {"error": {"code": "already_released"}}
            lst.append(vk)
            lst.sort()
            v.text[(pkg, vk)] = body["version"]
            v.needs[(pkg, vk)] = tuple(
                ((pkg[0], r["package"]),
                 None if r["range"]["introduced"] is None else order(pkg[0], r["range"]["introduced"]),
                 None if r["range"]["fixed"] is None else order(pkg[0], r["range"]["fixed"]))
                for r in body.get("requires", ()))
            return 201, {"release": {**body, "requires": body.get("requires", [])}}
        if path == "/yanks":
            pkg = key_of(body)
            vk = order(pkg[0], body["version"])
            rel = [v.text[(pkg, vk)]] if vk in v.releases.get(pkg, ()) else []
            if not rel:
                return 409, {"error": {"code": "unknown_release"}}
            if (pkg, vk) in v.yanked:
                return 409, {"error": {"code": "already_yanked"}}
            v.yanked.add((pkg, vk))
            return 200, {"yank": {**({"ecosystem": pkg[0]}), "package": pkg[1],
                                  "version": rel[0], "day": day}}
        if path == "/freezes":
            v.frozen.setdefault(body["deployment_id"], []).append((body["from"], body["until"]))
            return 201, {"freeze": body}
        if path == "/advisories":
            aid = body["advisory_id"]
            if aid in v.advisories:
                return 409, {"error": {"code": "already_exists"}}
            pkg = key_of(body)
            eco = pkg[0]
            ranges = [(None if r["introduced"] is None else order(eco, r["introduced"]),
                       None if r["fixed"] is None else order(eco, r["fixed"]))
                      for r in body["ranges"]]
            v.advisories[aid] = Adv(pkg, ranges, body["severity"], body["likelihood"], day)
            v.by_package.setdefault(pkg, []).append(aid)
            self.adv_rows[aid] = {k: x for k, x in body.items() if k != "day"}
            self.adv_rows[aid].setdefault("ecosystem", "plain")
            return 201, {"advisory": self._adv_out(aid)}
        m = re.fullmatch(r"/advisories/([^/]+)/exploited", path)
        if m:
            a = v.advisories[m.group(1)]
            if a.withdrawn:
                return 409, {"error": {"code": "withdrawn"}}
            if a.exploited_day is not None:
                return 409, {"error": {"code": "already_exploited"}}
            a.exploited_day = body.get("since", day)
            return 200, {"advisory": self._adv_out(m.group(1))}
        m = re.fullmatch(r"/advisories/([^/]+)/amendments", path)
        if m:
            aid = m.group(1)
            a = v.advisories[aid]
            if a.withdrawn:
                return 409, {"error": {"code": "withdrawn"}}
            if "severity" in body:
                a.severity = body["severity"]
            if "ranges" in body:
                eco = a.package[0]
                a.ranges = [(None if r["introduced"] is None else order(eco, r["introduced"]),
                             None if r["fixed"] is None else order(eco, r["fixed"]))
                            for r in body["ranges"]]
            return 200, {"advisory": self._adv_out(aid)}
        m = re.fullmatch(r"/advisories/([^/]+)/withdrawal", path)
        if m:
            a = v.advisories[m.group(1)]
            if a.withdrawn:
                return 409, {"error": {"code": "withdrawn"}}
            a.withdrawn = True
            return 200, {"advisory": self._adv_out(m.group(1))}
        if path == "/acceptances":
            key = (body["deployment_id"], body["advisory_id"])
            self.accept_log.setdefault(key, []).append((day, body["until"]))
            return 201, {"acceptance": {**body, "from": day}}
        if m:
            pass
        m = re.fullmatch(r"/deployments/([^/]+)/scans", path)
        if m:
            dep = m.group(1)
            packages, texts = {}, {}
            for row in body["packages"]:
                pkg = key_of(row)
                vk = order(pkg[0], row["version"])
                if vk not in v.releases.get(pkg, ()):
                    return 409, {"error": {"code": "unknown_release"}}
                packages[pkg], texts[pkg] = vk, row["version"]
            self.scan_log[dep].append((day, self.seq, packages, texts))
            crit, windows, _ = v.deployments[dep]
            v.deployments[dep] = (crit, windows, self._running(dep))
            return 200, {"deployment": {}}
        m = re.fullmatch(r"/deployments/([^/]+)/changes", path)
        if m:
            dep = m.group(1)
            crit, windows, packages = v.deployments[dep]
            v.deployments[dep] = (body.get("criticality", crit), tuple(body.get("windows", windows)),
                                  packages)
            return 200, {"deployment": {}}
        if path == "/tokens":
            return 200, {"token": {"team_id": body.get("team_id"), "day": day}}
        if path == "/plans":
            if day in self.plans:
                return 409, {"error": {"code": "already_planned"}}
            self._sync(day)
            v.history = [h for h in self.hist if h[0] >= day - 20]
            t0 = time.perf_counter()
            ups = self.planner(v, day, body["slots"], self.params)
            self.plan_times.append(time.perf_counter() - t0)
            self.plans[day] = ups
            for u in ups:
                pk = (u["ecosystem"], u["package"])
                self.hist.append((day, u["deployment_id"], pk, order(pk[0], u["version"])))
            return 201, {"plan": {"day": day, "slots": body["slots"], "upgrades": ups}}
        raise KeyError(path)
