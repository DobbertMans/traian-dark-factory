"""Authoritative in-memory state + durable SQLite operation log.

Durability model: every accepted mutation is appended to `log` (and every stored
idempotent response to `idem`) inside a single SQLite transaction (WAL,
synchronous=FULL) *before* the HTTP response is sent. On start-up the state is
rebuilt by replaying the log, so a SIGKILL never loses an acknowledged write and
never exposes a half-applied one. All access happens under `Store.lock`.

Stage 4 model: time-dependent facts (scans, criticality/window changes, advisory
publication/amendment/withdrawal, exploit flags, acceptances) are kept as events
stamped (day, seq) where seq is the acceptance order. Exposures are derived per
deployment by sweeping its events in (day, seq) order; `view_at(day, known)` gives a
read-only snapshot of a day as known at the end of day `known`.
"""
from __future__ import annotations

import bisect
import heapq
import json
import os
import sqlite3
import threading
from typing import Any, Optional

from .models import fix_by_offset

INF = float("inf")


_AFFECTS_MEMO: dict = {}


def _moment(e):
    return (e[0], e[1])


class _Base:
    """Read helpers shared by State (now) and View (a past day / known)."""

    @staticmethod
    def in_range(v: tuple, rng: tuple) -> bool:
        intro, fixed = rng
        return (intro is None or v >= intro) and (fixed is None or v < fixed)

    def affects(self, adv: dict, v: tuple) -> bool:
        return any(self.in_range(v, r) for r in adv["ranges"])

    def is_frozen(self, dep_id: str, day: int) -> bool:
        return any(f <= day <= u for f, u in self.freezes.get(dep_id, ()))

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
        """Stage 3 rule 3: after applying `ups` {pk: version key} together on the deployment,
        every requirement of an upgraded package holds and every requirement on one holds."""
        new = dict(self.deployments[dep_id]["packages"])
        new.update(ups)
        for p, v in new.items():
            for q, rng in self.release_requires.get((p, v), ()):
                if p in ups or q in ups:
                    if q not in new or not self.in_range(new[q], rng):
                        return False
        return True

    def _acc_index(self) -> dict:
        idx = self.__dict__.get("_acc_idx")
        if idx is None or self.__dict__.get("_acc_n") != len(self.acceptances):
            idx = {}
            for seq, d, a, frm, until in self._acceptances():
                idx.setdefault((d, a), []).append((seq, d, a, frm, until))
            self.__dict__["_acc_idx"], self.__dict__["_acc_n"] = idx, len(self.acceptances)
        return idx

    def accepted_until(self, dep_id: str, adv_id: str, day: int):
        best = None
        for seq, d, a, frm, until in self._acc_index().get((dep_id, adv_id), ()):
            if frm <= day <= until:
                best = until if best is None else max(best, until)
        return best

    def acceptances_of(self, dep_id: str, adv_id: str) -> list:
        """[(from, until)] of the (visible) acceptances of that deployment and advisory."""
        return [(f, u) for _, _, _, f, u in self._acc_index().get((dep_id, adv_id), ())]

    def is_accepted(self, dep_id: str, adv_id: str, day: int) -> bool:
        return self.accepted_until(dep_id, adv_id, day) is not None

    def weight(self, exp: dict, day: int) -> int:
        if self.is_accepted(exp["deployment_id"], exp["advisory_id"], day):
            return 0
        adv = self.advisories[exp["advisory_id"]]
        dep = self.deployments[exp["deployment_id"]]
        w = dep["criticality"] * adv["severity"]
        if adv["exploited_day"] is not None and adv["exploited_day"] <= day:
            w *= 10
        if day > exp["fix_by"]:
            w *= 5
        return w

    def exposure_view(self, exp: dict) -> dict:
        dep = self.deployments[exp["deployment_id"]]
        adv = self.advisories[exp["advisory_id"]]
        acc = self.accepted_until(exp["deployment_id"], exp["advisory_id"], self.max_day)
        return {
            "deployment_id": exp["deployment_id"], "advisory_id": exp["advisory_id"],
            "ecosystem": exp["ecosystem"], "package": exp["package"],
            "version": dep["package_text"][exp["pk"]],
            "via": self.via(dep, exp["pk"]),
            "opened_day": exp["opened_day"], "fix_by": exp["fix_by"],
            "exploited": adv["exploited_day"] is not None and adv["exploited_day"] <= self.max_day,
            "overdue": acc is None and self.max_day > exp["fix_by"],
            "accepted_until": acc,
        }


class View(_Base):
    """Read-only snapshot: day `max_day` as known with only log entries seq < limit."""

    def __init__(self, st: "State", day: int, limit) -> None:
        self._st, self.max_day, self._limit = st, day, limit
        self.acceptances = st.acceptances
        for k in ("teams", "releases", "release_set", "release_text", "release_day", "yanked",
                  "release_requires", "release_requires_text", "adv_by_pkg", "freezes", "plans"):
            setattr(self, k, getattr(st, k))
        L, D = limit, day
        self.deployments = {}
        for did, base in st.deployments.items():
            nd = dict(base)
            best = None
            for ad, seq, crit, win in st.dep_attrs[did]:
                if ad <= D and seq < L and (best is None or (ad, seq) > best):
                    best = (ad, seq)
                    nd["criticality"], nd["windows"] = crit, list(win)
            nd["packages"], nd["package_text"], nd["last_scan_day"] = {}, {}, None
            best = None
            for sd, seq, pk, pt in st.dep_scans[did]:
                if sd <= D and seq < L and (best is None or (sd, seq) > best):
                    best = (sd, seq)
                    nd["packages"], nd["package_text"], nd["last_scan_day"] = pk, pt, sd
            self.deployments[did] = nd
        self.advisories = {}
        for aid, cur in st.advisories.items():
            a = st.advisory_at(aid, D, L)
            if a is not None:
                self.advisories[aid] = a
        self.exposures = {}
        for did in st.deployments:
            # Entries accepted at or after the `known` cutoff L all have day > known >= D, except
            # late scans. So unless this deployment has such a scan dated <= D, what is visible at
            # the end of D is the same in the limited and the full timeline: reuse the cached one.
            lim = L
            if L != INF and not any(sd <= D and seq >= L for sd, seq, _, _ in st.dep_scans[did]):
                lim = INF
            for aid, start, end in st.timeline(did, lim):
                if start[0] <= D and (end is None or end[0] > D) and aid in self.advisories:
                    adv = self.advisories[aid]
                    self.exposures[(did, aid)] = {
                        "deployment_id": did, "advisory_id": aid, "ecosystem": adv["ecosystem"],
                        "package": adv["package"], "pk": adv["pk"], "opened_day": start[0],
                        "fix_by": start[0] + fix_by_offset(adv["severity"])}

    @property
    def highest_day(self) -> int:
        return self.max_day

    def _acceptances(self):
        return [a for a in self._st.acceptances if a[0] < self._limit]

    def view_at(self, day, known=None):
        return self._st.view_at(day, known)


class State(_Base):
    """Contract for queries.py / planner.py / dashboard.py (read-only access).

    Package key `pk` = (ecosystem, name); version key = versions.parse(ecosystem, text).
    Current ("now") data:
      deployments[id] = {deployment_id, team_id, criticality, windows, packages: {pk: key},
                         package_text: {pk: text}, last_scan_day}
      releases[pk] sorted keys; release_text/release_day[(pk, key)]; release_set; yanked
      release_requires[(pk, key)] = [(pk2, (intro|None, fixed|None))]; release_requires_text
      advisories[id] = {advisory_id, ecosystem, package, pk, ranges, ranges_text, severity,
                        likelihood, published_day, exploited_day, amended_day, withdrawn_day}
      adv_by_pkg[pk] = [advisory_id] (all, incl. withdrawn); freezes[dep] = [(from, until)]
      exposures -> {(dep, adv): {deployment_id, advisory_id, ecosystem, package, pk, opened_day, fix_by}}
      exposure_view(exp), weight(exp, day) (0 when accepted), is_accepted(dep, adv, day),
      accepted_until(dep, adv, day), acceptances_of(dep, adv) -> [(from, until)],
      acceptances = [(seq, dep, adv, from, until)], via(dep, pk), rule3_ok(dep, {pk: key}), is_frozen(dep, day)
      plans[day]; max_day (alias highest_day)
    History: parse_as_of(raw) / parse_known(raw, as_of) -> int (422 on bad);
      view_at(day, known=None) -> View with the same read interface for that day.
    """

    def __init__(self) -> None:
        self.teams: dict = {}
        self.tokens: dict = {}
        self.used_tokens: set = set()
        self.deployments: dict = {}
        self.dep_scans: dict = {}      # did -> [(day, seq, packages, text)]
        self.dep_attrs: dict = {}      # did -> [(day, seq, crit, windows)]
        self.releases: dict = {}
        self.release_set: set = set()
        self.release_text: dict = {}
        self.release_day: dict = {}
        self.yanked: set = set()
        self.release_requires: dict = {}
        self.release_requires_text: dict = {}
        self.advisories: dict = {}
        self.adv_events: dict = {}     # aid -> [(day, seq, kind, ranges, severity, ranges_text)]
        self.adv_flag: dict = {}       # aid -> (seq, exploited_day)
        self.adv_by_pkg: dict = {}
        self.dep_by_pkg: dict = {}
        self.pkg_ever: dict = {}       # pk -> {did ever scanned with pk}
        self.freezes: dict = {}
        self.acceptances: list = []    # (seq, did, aid, from, until)
        self.plans: dict = {}
        self.max_day = 0
        self.seq = 0
        self.prefix_max: list = []     # prefix_max[seq-1] = max day of entries 1..seq
        self.min_as_of_day = 0
        self.min_scan_day = 0
        self.min_known_day = 0
        self._timelines: dict = {}
        self._ltimelines: dict = {}
        self._pk_ev: dict = {}
        self.pk_seq: dict = {}         # pk -> highest seq of an advisory event for it
        self.dep_pkgs_ever: dict = {}  # did -> {pk ever scanned}
        self._dirty: set = set()
        self._now: Optional[View] = None

    @property
    def highest_day(self) -> int:
        return self.max_day

    # ---- event bookkeeping (called by mutations) ----
    def next_seq(self, day: int) -> int:
        self.seq += 1
        self.prefix_max.append(max(day, self.prefix_max[-1] if self.prefix_max else 0))
        self._now = None
        return self.seq

    def _pk_events(self, pk) -> list:
        """All advisory events of a package's advisories, sorted by moment (cached)."""
        evs = self._pk_ev.get(pk)
        if evs is None:
            evs = sorted(((ev[0], ev[1], 1, (aid, ev)) for aid in self.adv_by_pkg.get(pk, ())
                          for ev in self.adv_events[aid]), key=_moment)
            self._pk_ev[pk] = evs
        return evs

    def touch_pkg(self, pk) -> None:
        self._pk_ev.pop(pk, None)
        self.pk_seq[pk] = self.seq
        self._dirty |= self.pkg_ever.get(pk, set())

    def touch_dep(self, did) -> None:
        self._dirty.add(did)

    def _acceptances(self):
        return self.acceptances

    # ---- derived ----
    def now(self) -> View:
        if self._now is None:
            self._now = View(self, self.max_day, INF)
        return self._now

    @property
    def exposures(self) -> dict:
        return self.now().exposures

    def exposure_view(self, exp: dict) -> dict:
        return self.now().exposure_view(exp)

    def advisory_at(self, aid: str, D, L) -> Optional[dict]:
        cur = self.advisories[aid]
        evs = [e for e in self.adv_events[aid] if e[0] <= D and e[1] < L]
        if not evs:
            return None
        a = dict(cur)
        a["amended_day"] = a["withdrawn_day"] = None
        for day, seq, kind, ranges, sev, rtext in sorted(evs, key=lambda e: (e[0], e[1])):
            if kind == "withdraw":
                a["withdrawn_day"] = day
                continue
            if ranges is not None:
                a["ranges"], a["ranges_text"] = ranges, rtext
            if sev is not None:
                a["severity"] = sev
            if kind == "amend":
                a["amended_day"] = day
        f = self.adv_flag.get(aid)
        a["exploited_day"] = f[1] if f is not None and f[0] < L and f[1] <= D else None
        return a

    def timeline(self, did: str, L=INF) -> list:
        """[(aid, start(day, seq), end(day, seq)|None)] for the deployment."""
        if L == INF and did not in self._dirty and did in self._timelines:
            return self._timelines[did]
        if L != INF:
            # A limited timeline never changes later (new events only get higher seq).
            hit = self._ltimelines.get((did, L))
            if hit is not None:
                return hit
            newest = max([sc[1] for sc in self.dep_scans[did][-1:]] +
                         [self.pk_seq.get(pk, 0) for pk in self.dep_pkgs_ever.get(did, ())] + [0])
            if newest < L:
                return self.timeline(did, INF)
        scans = []
        pks = set()
        for day, seq, pk, _ in self.dep_scans[did]:
            if seq < L:
                scans.append((day, seq, 0, pk))
                pks |= set(pk)
        if not scans:
            out = []
            if L == INF:
                self._timelines[did] = out
                self._dirty.discard(did)
            return out
        scans.sort(key=_moment)
        streams = [scans] + [self._pk_events(pk) for pk in pks]
        merged = heapq.merge(*streams, key=_moment)
        events = merged if L == INF else (e for e in merged if e[1] < L)
        cur: dict = {}
        advst: dict = {}       # aid -> (ranges, active)
        opened: dict = {}
        out = []
        memo = _AFFECTS_MEMO   # (id-stable ranges tuple, version) -> bool
        adv_by_pkg = self.adv_by_pkg

        def holds(st, v):
            r = st[0]
            key = (r, v)
            h = memo.get(key)
            if h is None:
                h = any((i is None or v >= i) and (f is None or v < f) for i, f in r)
                if len(memo) > 500000:
                    memo.clear()
                memo[key] = h
            return h

        for day, seq, kind, payload in events:
            if kind == 0:
                old = cur
                cur = payload
                for pk in old.keys() | payload.keys():
                    v = payload.get(pk)
                    if old.get(pk) == v:
                        continue
                    for aid in adv_by_pkg.get(pk, ()):
                        st = advst.get(aid)
                        if st is None:
                            continue
                        h = v is not None and st[1] and holds(st, v)
                        if h:
                            if aid not in opened:
                                opened[aid] = (day, seq)
                        elif aid in opened:
                            out.append((aid, opened.pop(aid), (day, seq)))
            else:
                aid, (_, _, k, ranges, sev, _) = payload
                if k == "publish":
                    st = advst[aid] = (ranges, True)
                elif k == "amend":
                    st = advst[aid] = (ranges, advst[aid][1]) if ranges is not None else advst[aid]
                else:
                    st = advst[aid] = (advst[aid][0], False)
                v = cur.get(self.advisories[aid]["pk"])
                h = v is not None and st[1] and holds(st, v)
                if h:
                    if aid not in opened:
                        opened[aid] = (day, seq)
                elif aid in opened:
                    out.append((aid, opened.pop(aid), (day, seq)))
        for aid, start in opened.items():
            out.append((aid, start, None))
        if L == INF:
            self._timelines[did] = out
            self._dirty.discard(did)
        else:
            if len(self._ltimelines) > 50000:
                self._ltimelines.clear()
            self._ltimelines[(did, L)] = out
        return out

    def _parse_day(self, raw, what):
        from .models import ApiError
        if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit() or len(raw) > 18 \
                or (len(raw) > 1 and raw[0] == "0"):
            raise ApiError(422, "validation_failed", f"{what} must be a day")
        return int(raw)

    def parse_as_of(self, raw) -> int:
        from .models import ApiError
        d = self._parse_day(raw, "as_of")
        if d > self.max_day or d < self.min_as_of_day:
            raise ApiError(422, "validation_failed", "as_of out of range")
        return d

    def parse_known(self, raw, as_of: Optional[int]) -> int:
        from .models import ApiError
        if as_of is None:
            raise ApiError(422, "validation_failed", "known requires as_of")
        k = self._parse_day(raw, "known")
        if k < as_of or k > self.max_day or k < self.min_known_day:
            raise ApiError(422, "validation_failed", "known out of range")
        return k

    def view_at(self, day: int, known: Optional[int] = None) -> View:
        L = INF
        if known is not None:
            i = bisect.bisect_right(self.prefix_max, known)   # first seq index with max day > known
            L = i + 1
        if day >= self.max_day and L == INF:
            return self.now()
        return View(self, day, L)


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
        self.state.now()   # pre-build exposure timelines so the first read after a restart is fast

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
