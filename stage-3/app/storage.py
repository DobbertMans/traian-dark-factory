"""Authoritative in-memory state + durable SQLite operation log.

Durability model: every accepted mutation is appended to `log` (and every stored
idempotent response to `idem`) inside a single SQLite transaction (WAL,
synchronous=FULL) *before* the HTTP response is sent. On start-up the state is
rebuilt by replaying the log, so a SIGKILL never loses an acknowledged write and
never exposes a half-applied one. All access happens under `Store.lock`.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any, Optional

from .models import fix_by_offset


class State:
    """Contract for queries.py / planner.py / dashboard.py (read-only access).

    A package key `pk` is the tuple (ecosystem, name). A version key is the sort key
    from versions.parse(ecosystem, text); equal keys = "the same version".
    deployments[id] = {deployment_id, team_id, criticality, windows: list[int],
                       packages: {pk: version key}, package_text: {pk: text as scanned},
                       last_scan_day}
    releases[pk] = sorted list of version keys; release_text[(pk, key)] = text as released;
    release_day[(pk, key)] = day; release_set = {(pk, key)}; yanked = {(pk, key)}
    advisories[id] = {advisory_id, ecosystem, package, pk, ranges: [(intro key|None, fixed key|None)],
                      ranges_text: [[intro|None, fixed|None]], severity, likelihood,
                      published_day, exploited_day}
    adv_by_pkg[pk] = [advisory_id]; dep_by_pkg[pk] = {deployment_id}
    freezes[deployment_id] = [(from, until)]; is_frozen(dep_id, day)
    exposures[(dep_id, adv_id)] = {deployment_id, advisory_id, ecosystem, package, pk, opened_day, fix_by}
      (exposure_view() gives the public dict incl. version/exploited/overdue)
    plans[day] = {day, slots, upgrades}; max_day (alias highest_day).

    Stage 3:
    release_requires[(pk, key)] = [(required pk, (intro key|None, fixed key|None))]
    release_requires_text[(pk, key)] = [{"package", "range": {"introduced", "fixed"}}]
    deployments[id]["scans"] = [(day, packages, package_text)]  (history, oldest first)
    deployments[id]["attrs"] = [(day, criticality, windows)]    (history, oldest first)
    all_exposures = every exposure ever opened (open ones have closed_day None)
    min_as_of_day = floor for `as_of` after importing an older-stage export
    via(dep, pk) -> top-level package names reaching pk;  rule3_ok(dep_id, {pk: key})
    parse_as_of(raw) -> int (422 on bad);  view_at(day) -> read-only State-like snapshot
    """

    @property
    def highest_day(self) -> int:
        return self.max_day

    def __init__(self) -> None:
        self.teams: dict[str, dict] = {}
        self.tokens: dict[str, tuple] = {}
        self.used_tokens: set[str] = set()
        self.deployments: dict[str, dict] = {}
        self.releases: dict[tuple, list] = {}
        self.release_set: set[tuple] = set()
        self.release_text: dict[tuple, str] = {}
        self.release_day: dict[tuple, int] = {}
        self.yanked: set[tuple] = set()
        self.advisories: dict[str, dict] = {}
        self.adv_by_pkg: dict[tuple, list] = {}
        self.dep_by_pkg: dict[tuple, set] = {}
        self.freezes: dict[str, list] = {}
        self.exposures: dict[tuple, dict] = {}
        self.closed_exposures: list[dict] = []
        self.plans: dict[int, dict] = {}
        self.max_day = 0
        self.release_requires: dict[tuple, list] = {}
        self.release_requires_text: dict[tuple, list] = {}
        self.all_exposures: list[dict] = []
        self.min_as_of_day = 0

    @staticmethod
    def in_range(v: tuple, rng: tuple) -> bool:
        intro, fixed = rng
        return (intro is None or v >= intro) and (fixed is None or v < fixed)

    def affects(self, adv: dict, v: tuple) -> bool:
        return any(self.in_range(v, r) for r in adv["ranges"])

    def via(self, dep: dict, pk: tuple) -> list:
        pkgs = dep["packages"]
        edges = {p: [q for q, _ in self.release_requires.get((p, v), ()) if q in pkgs and q != p]
                 for p, v in pkgs.items()}
        required = {q for qs in edges.values() for q in qs}
        out = set()
        for top in pkgs:
            if top in required:
                continue
            seen, stack = {top}, [top]
            while stack:
                x = stack.pop()
                if x == pk:
                    out.add(top[1])
                    break
                for q in edges[x]:
                    if q not in seen:
                        seen.add(q)
                        stack.append(q)
        return sorted(out)

    def rule3_ok(self, dep_id: str, ups: dict) -> bool:
        """Rule 3 (stage 3): after applying `ups` {pk: version key} together on the deployment,
        every requirement of an upgraded package holds and every requirement on one holds."""
        new = dict(self.deployments[dep_id]["packages"])
        new.update(ups)
        for p, v in new.items():
            for q, rng in self.release_requires.get((p, v), ()):
                if p in ups or q in ups:
                    if q not in new or not self.in_range(new[q], rng):
                        return False
        return True

    def parse_as_of(self, raw) -> int:
        from .models import ApiError
        if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit() or len(raw) > 18 \
                or (len(raw) > 1 and raw[0] == "0"):
            raise ApiError(422, "validation_failed", "as_of must be a day")
        d = int(raw)
        if d > self.max_day or d < self.min_as_of_day:
            raise ApiError(422, "validation_failed", "as_of out of range")
        return d

    def view_at(self, day: int) -> "State":
        """State as it stood at the end of `day` (read-only; for queries)."""
        if day >= self.max_day:
            return self
        v = State.__new__(State)
        v.__dict__.update(self.__dict__)
        v.max_day = day
        v.advisories = {}
        for aid, a in self.advisories.items():
            if a["published_day"] <= day:
                b = dict(a)
                if b["exploited_day"] is not None and b["exploited_day"] > day:
                    b["exploited_day"] = None
                v.advisories[aid] = b
        v.deployments = {}
        for did, d in self.deployments.items():
            nd = dict(d)
            for ad, crit, win in d.get("attrs", ()):
                if ad <= day:
                    nd["criticality"], nd["windows"] = crit, list(win)
            nd["packages"], nd["package_text"], nd["last_scan_day"] = {}, {}, None
            for sd, pk, pt in d.get("scans", ()):
                if sd <= day:
                    nd["packages"], nd["package_text"], nd["last_scan_day"] = pk, pt, sd
            v.deployments[did] = nd
        v.exposures = {(e["deployment_id"], e["advisory_id"]): e for e in self.all_exposures
                       if e["opened_day"] <= day and (e["closed_day"] is None or e["closed_day"] > day)}
        return v

    def is_frozen(self, dep_id: str, day: int) -> bool:
        return any(f <= day <= u for f, u in self.freezes.get(dep_id, ()))

    def weight(self, exp: dict, day: int) -> int:
        adv = self.advisories[exp["advisory_id"]]
        dep = self.deployments[exp["deployment_id"]]
        w = dep["criticality"] * adv["severity"]
        if adv["exploited_day"] is not None and adv["exploited_day"] <= day:
            w *= 10
        if day > exp["fix_by"]:
            w *= 5
        return w

    def open_exposure(self, dep_id: str, adv_id: str, day: int) -> None:
        adv = self.advisories[adv_id]
        self.exposures[(dep_id, adv_id)] = {
            "deployment_id": dep_id, "advisory_id": adv_id, "ecosystem": adv["ecosystem"],
            "package": adv["package"], "pk": adv["pk"],
            "opened_day": day, "fix_by": day + fix_by_offset(adv["severity"]),
            "closed_day": None,
        }
        self.all_exposures.append(self.exposures[(dep_id, adv_id)])

    def close_exposure(self, key: tuple, day: int) -> None:
        exp = self.exposures.pop(key)
        exp["closed_day"] = day
        self.closed_exposures.append(exp)

    def exposure_view(self, exp: dict) -> dict:
        dep = self.deployments[exp["deployment_id"]]
        adv = self.advisories[exp["advisory_id"]]
        return {
            "deployment_id": exp["deployment_id"], "advisory_id": exp["advisory_id"],
            "ecosystem": exp["ecosystem"], "package": exp["package"],
            "version": dep["package_text"][exp["pk"]],
            "via": self.via(dep, exp["pk"]),
            "opened_day": exp["opened_day"], "fix_by": exp["fix_by"],
            "exploited": adv["exploited_day"] is not None,
            "overdue": self.max_day > exp["fix_by"],
        }


class Store:
    def __init__(self, path: Optional[str] = None) -> None:
        if path is None:
            d = os.environ.get("DATA_DIR") or ("/data" if os.path.isdir("/data") else "./data")
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, "exposure.db")
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("CREATE TABLE IF NOT EXISTS log (seq INTEGER PRIMARY KEY, entry TEXT NOT NULL)")
        self.db.execute("CREATE TABLE IF NOT EXISTS idem (scope TEXT, key TEXT, val TEXT NOT NULL, PRIMARY KEY(scope, key))")
        self.state = State()
        self.idem: dict[tuple, dict] = {}
        self._load()

    def _load(self) -> None:
        from .mutations import replay
        entries = [json.loads(r[0]) for r in self.db.execute("SELECT entry FROM log ORDER BY seq")]
        self.state = replay(entries)
        self.idem = {(s, k): json.loads(v) for s, k, v in self.db.execute("SELECT scope, key, val FROM idem")}

    def entries(self) -> list:
        return [json.loads(r[0]) for r in self.db.execute("SELECT entry FROM log ORDER BY seq")]

    def commit(self, entry: Optional[dict], idem: Optional[tuple] = None, reset: bool = False,
               idem_rows: Optional[dict] = None) -> None:
        """Durably record one log entry and/or one idempotent response atomically."""
        db = self.db
        db.execute("BEGIN IMMEDIATE")
        try:
            if reset:
                db.execute("DELETE FROM log")
                db.execute("DELETE FROM idem")
                for (s, k), v in (idem_rows or {}).items():
                    db.execute("INSERT INTO idem VALUES (?,?,?)", (s, k, json.dumps(v)))
            entries = entry if isinstance(entry, list) else ([] if entry is None else [entry])
            for entry in entries:
                db.execute("INSERT INTO log (entry) VALUES (?)", (json.dumps(entry, separators=(",", ":")),))
            if idem is not None:
                (s, k), v = idem
                db.execute("INSERT OR REPLACE INTO idem VALUES (?,?,?)", (s, k, json.dumps(v)))
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise
