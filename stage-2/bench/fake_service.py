"""In-process stand-in for the HTTP service, speaking the interface `world_1.World` expects
(`reset`, `get`, `post`).  Implements just enough of the spec (scans/exposures/plans/summary/
deployments/advisories) to play whole quarters fast; the planner under test is injected."""
from __future__ import annotations

import _env  # noqa: F401
import re
import time

from app.planner import Adv, View, fix_by, vstr

VER = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")


def pv(text):
    m = VER.fullmatch(text)
    return tuple(int(x) for x in m.groups())


class FakeService:
    def __init__(self, planner, params=None):
        self.planner, self.params = planner, params
        self.calls = 0
        self.slowest = 0.0
        self.plan_times = []

    def close(self):
        pass

    def reconnect(self):
        pass

    # -- reset -----------------------------------------------------------------------
    def reset(self, body):
        self.dep_rows = {d["deployment_id"]: dict(d) for d in body["deployments"]}
        self.view = View(
            deployments={i: (d["criticality"], tuple(d["windows"]), {})
                         for i, d in self.dep_rows.items()},
            releases={}, advisories={}, by_package={}, exposures={})
        self.last_scan = {i: None for i in self.dep_rows}
        self.settings = {i: [(0, d["criticality"], list(d["windows"]))] for i, d in self.dep_rows.items()}
        self.day = 0
        self.plans = {}

    # -- exposures --------------------------------------------------------------------
    def _refresh(self, dep):
        crit, windows, packages = self.view.deployments[dep]
        holding = set()
        for pkg, v in packages.items():
            for aid in self.view.by_package.get(pkg, ()):
                if self.view.advisories[aid].covers(v):
                    holding.add(aid)
        ex = self.view.exposures
        for key in [k for k in ex if k[0] == dep and k[1] not in holding]:
            del ex[key]
        for aid in holding:
            ex.setdefault((dep, aid), self.day_now)

    def _rows(self, dep_filter=None):
        out = []
        for (dep, aid), opened in sorted(self.view.exposures.items()):
            if dep_filter and dep != dep_filter:
                continue
            a = self.view.advisories[aid]
            out.append({"deployment_id": dep, "advisory_id": aid, "package": a.package,
                        "version": vstr(self.view.deployments[dep][2][a.package]),
                        "opened_day": opened, "fix_by": fix_by(opened, a.severity),
                        "exploited": a.exploited_day is not None,
                        "overdue": self.day > fix_by(opened, a.severity)})
        return out

    # -- http-like ---------------------------------------------------------------------
    def get(self, path, token, **params):
        self.calls += 1
        if path == "/exposures":
            rows = self._rows(params.get("deployment_id"))
            after = params.get("after")
            if after:
                d, a = after.split("/")
                rows = [r for r in rows if (r["deployment_id"], r["advisory_id"]) > (d, a)]
            limit = params.get("limit", 100)
            return {"exposures": rows[:limit], "has_more": len(rows) > limit}
        if path.startswith("/deployments/"):
            dep = path.split("/")[2]
            row = self.dep_rows[dep]
            crit, windows, packages = self.view.deployments[dep]
            return {"deployment": {**row, "criticality": crit, "windows": list(windows),
                                   "packages": [{"package": p, "version": vstr(v)}
                                                for p, v in sorted(packages.items())],
                                   "last_scan_day": self.last_scan[dep]}}
        if path.startswith("/advisories/"):
            aid = path.split("/")[2]
            return {"advisory": self._adv_out(aid)}
        if path == "/summary":
            rows = self._rows()
            risk = 0
            for r in rows:
                a = self.view.advisories[r["advisory_id"]]
                crit = self.view.deployments[r["deployment_id"]][0]
                risk += (crit * a.severity * (10 if a.exploited_day is not None and a.exploited_day <= self.day else 1)
                         * (5 if self.day > r["fix_by"] else 1))
            return {"day": self.day, "open_exposures": len(rows),
                    "overdue": sum(r["overdue"] for r in rows),
                    "exploited_open": sum(r["exploited"] for r in rows), "risk": risk}
        raise KeyError(path)

    def _adv_out(self, aid):
        a = self.view.advisories[aid]
        return {"advisory_id": aid, "package": a.package,
                "ranges": [{"introduced": None if lo is None else vstr(lo),
                            "fixed": None if hi is None else vstr(hi)} for lo, hi in a.ranges],
                "severity": a.severity, "likelihood": a.likelihood,
                "published_day": a.published_day, "exploited_day": a.exploited_day}

    def post(self, path, token, body, key):
        self.calls += 1
        t0 = time.perf_counter()
        r = self._post(path, body)
        self.slowest = max(self.slowest, time.perf_counter() - t0)
        return r

    def _post(self, path, body):
        v = self.view
        day = body.get("day", 0)
        if day < self.day:
            return 409, {"error": {"code": "stale_time"}}
        self.day_now = day
        if path == "/releases":
            pkg, ver = body["package"], pv(body["version"])
            lst = v.releases.setdefault(pkg, [])
            if ver in lst:
                return 409, {"error": {"code": "already_released"}}
            lst.append(ver)
            lst.sort()
            self.day = day
            return 201, {"release": body}
        if path == "/advisories":
            aid = body["advisory_id"]
            if aid in v.advisories:
                return 409, {"error": {"code": "already_exists"}}
            ranges = [(None if r["introduced"] is None else pv(r["introduced"]),
                       None if r["fixed"] is None else pv(r["fixed"])) for r in body["ranges"]]
            v.advisories[aid] = Adv(body["package"], ranges, body["severity"],
                                    body["likelihood"], day)
            v.by_package.setdefault(body["package"], []).append(aid)
            self.day = day
            for dep, (_, _, packages) in v.deployments.items():
                if body["package"] in packages:
                    self._refresh(dep)
            return 201, {"advisory": self._adv_out(aid)}
        m = re.fullmatch(r"/advisories/([^/]+)/exploited", path)
        if m:
            aid = m.group(1)
            a = v.advisories[aid]
            if a.exploited_day is not None:
                return 409, {"error": {"code": "already_exploited"}}
            a.exploited_day = day
            self.day = day
            return 200, {"advisory": self._adv_out(aid)}
        m = re.fullmatch(r"/deployments/([^/]+)/scans", path)
        if m:
            dep = m.group(1)
            packages = {}
            for row in body["packages"]:
                ver = pv(row["version"])
                if ver not in v.releases.get(row["package"], ()):
                    return 409, {"error": {"code": "unknown_release"}}
                packages[row["package"]] = ver
            crit, windows, _ = v.deployments[dep]
            v.deployments[dep] = (crit, windows, packages)
            self.last_scan[dep] = day
            self.day = day
            self._refresh(dep)
            return 200, {"deployment": {}}
        m = re.fullmatch(r"/deployments/([^/]+)/changes", path)
        if m:
            dep = m.group(1)
            crit, windows, packages = v.deployments[dep]
            crit = body.get("criticality", crit)
            windows = tuple(body.get("windows", windows))
            v.deployments[dep] = (crit, windows, packages)
            self.day = day
            return 200, {"deployment": {}}
        if path == "/tokens":
            self.day = day
            return 200, {"token": {"team_id": body.get("team_id"), "day": day}}
        if path == "/plans":
            if day in self.plans:
                return 409, {"error": {"code": "already_planned"}}
            self.day = day
            t0 = time.perf_counter()
            ups = self.planner(v, day, body["slots"], self.params)
            self.plan_times.append(time.perf_counter() - t0)
            self.plans[day] = ups
            return 201, {"plan": {"day": day, "slots": body["slots"], "upgrades": ups}}
        raise KeyError(path)
