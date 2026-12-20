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

    @staticmethod
    def in_range(v: tuple, rng: tuple) -> bool:
        intro, fixed = rng
        return (intro is None or v >= intro) and (fixed is None or v < fixed)

    def affects(self, adv: dict, v: tuple) -> bool:
        return any(self.in_range(v, r) for r in adv["ranges"])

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
        }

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
