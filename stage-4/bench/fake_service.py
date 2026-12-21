"""In-process stand-in for the stage-2 service (interface of world_2.World: reset/get/post)."""
from __future__ import annotations

import _env  # noqa: F401

import re
import time

from app.planner import Adv, View, fix_by
from world_3 import order


def key_of(row):
    return (row.get("ecosystem", "plain"), row["package"])


class FakeService:
    def __init__(self, planner, params=None):
        self.planner, self.params = planner, params
        self.calls, self.slowest, self.plan_times = 0, 0.0, []

    def close(self):
        pass

    def reconnect(self):
        pass

    def reset(self, body):
        self.dep_rows = {d["deployment_id"]: dict(d) for d in body["deployments"]}
        self.view = View(
            deployments={i: (d["criticality"], tuple(d["windows"]), {})
                         for i, d in self.dep_rows.items()},
            releases={}, text={}, yanked=set(), advisories={}, by_package={}, exposures={}, frozen={}, needs={})
        self.texts = {i: {} for i in self.dep_rows}      # dep -> {pkg key: scanned text}
        self.adv_rows = {}
        self.last_scan = {i: None for i in self.dep_rows}
        self.day = 0
        self.plans = {}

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

    def _rows(self, dep_filter=None, eco=None):
        out = []
        for (dep, aid), opened in sorted(self.view.exposures.items()):
            if dep_filter and dep != dep_filter:
                continue
            a = self.view.advisories[aid]
            if eco and a.package[0] != eco:
                continue
            out.append({"deployment_id": dep, "advisory_id": aid, "ecosystem": a.package[0],
                        "package": a.package[1], "version": self.texts[dep][a.package],
                        "opened_day": opened, "fix_by": fix_by(opened, a.severity),
                        "exploited": a.exploited_day is not None,
                        "overdue": self.day > fix_by(opened, a.severity),
                        "via": self._via(dep)[a.package]})
        return out

    def _via(self, dep):
        running = self.view.deployments[dep][2]
        needs = self.view.needs
        edges = {k: [d for d, _, _ in needs.get((k, v), ()) if d in running] for k, v in running.items()}
        required = {d for found in edges.values() for d in found}
        via = {k: set() for k in running}
        for top in sorted(set(running) - required):
            seen, stack = set(), [top]
            while stack:
                k = stack.pop()
                if k not in seen:
                    seen.add(k)
                    via[k].add(top[1])
                    stack.extend(edges[k])
        return {k: sorted(n) for k, n in via.items()}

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
        if path.startswith("/deployments/"):
            dep = path.split("/")[2]
            crit, windows, packages = self.view.deployments[dep]
            return {"deployment": {**self.dep_rows[dep], "criticality": crit,
                                   "windows": list(windows),
                                   "packages": [{"ecosystem": p[0], "package": p[1],
                                                 "version": self.texts[dep][p]}
                                                for p in sorted(packages)],
                                   "last_scan_day": self.last_scan[dep]}}
        if path.startswith("/advisories/"):
            return {"advisory": self._adv_out(path.split("/")[2])}
        if path == "/summary":
            rows = self._rows()
            risk = 0
            for r in rows:
                a = self.view.advisories[r["advisory_id"]]
                crit = self.view.deployments[r["deployment_id"]][0]
                risk += (crit * a.severity
                         * (10 if a.exploited_day is not None and a.exploited_day <= self.day else 1)
                         * (5 if self.day > r["fix_by"] else 1))
            return {"day": self.day, "open_exposures": len(rows),
                    "overdue": sum(r["overdue"] for r in rows),
                    "exploited_open": sum(r["exploited"] for r in rows), "risk": risk}
        raise KeyError(path)

    def _adv_out(self, aid):
        return {**self.adv_rows[aid], "published_day": self.view.advisories[aid].published_day,
                "exploited_day": self.view.advisories[aid].exploited_day, "day": None}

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
            self.day = day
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
            self.day = day
            return 200, {"yank": {**({"ecosystem": pkg[0]}), "package": pkg[1],
                                  "version": rel[0], "day": day}}
        if path == "/freezes":
            v.frozen.setdefault(body["deployment_id"], []).append((body["from"], body["until"]))
            self.day = day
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
            self.day = day
            for dep, (_, _, packages) in v.deployments.items():
                if pkg in packages:
                    self._refresh(dep)
            return 201, {"advisory": self._adv_out(aid)}
        m = re.fullmatch(r"/advisories/([^/]+)/exploited", path)
        if m:
            a = v.advisories[m.group(1)]
            if a.exploited_day is not None:
                return 409, {"error": {"code": "already_exploited"}}
            a.exploited_day = day
            self.day = day
            return 200, {"advisory": self._adv_out(m.group(1))}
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
            crit, windows, _ = v.deployments[dep]
            v.deployments[dep] = (crit, windows, packages)
            self.texts[dep] = texts
            self.last_scan[dep] = day
            self.day = day
            self._refresh(dep)
            return 200, {"deployment": {}}
        m = re.fullmatch(r"/deployments/([^/]+)/changes", path)
        if m:
            dep = m.group(1)
            crit, windows, packages = v.deployments[dep]
            v.deployments[dep] = (body.get("criticality", crit), tuple(body.get("windows", windows)),
                                  packages)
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
