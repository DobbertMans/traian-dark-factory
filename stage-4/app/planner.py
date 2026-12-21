"""Plan builder for `POST /plans` (section 10, stage 2 "Plans", stage 3 "Plans").

Pure core (`plan`, benchmarked by `bench/`) plus `build_plan(state, day, slots)`, which adapts the
authoritative `State` to it (read-only; never mutates `state`).

Packages are keys `(ecosystem, name)`, versions are opaque totally ordered keys.  A plan is a set
of upgrades; a deployment's upgrades move together and must leave every requirement of, and on, an
upgraded package holding (rule 3).  Slots are counted per `(package, version)` for non-`plain`
packages (shared by any number of deployments) and per upgrade for `plain`.

Decisions: which *bundles* (valid upgrade sets of one deployment) to take, in what order, with
what target versions.  Phase 1 greedily takes the bundles with the best expected loss avoided per
slot (bundles of many deployments that share slot units are valued together); phase 2 is an exact
search that keeps adding any set rule 4 still demands while slots remain.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field

BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


def fix_by(opened: int, severity: int) -> int:
    for floor, days in BANDS:
        if severity >= floor:
            return opened + days
    raise AssertionError


@dataclass
class Adv:
    package: tuple
    ranges: list
    severity: int
    likelihood: int
    published_day: int
    exploited_day: int | None = None
    withdrawn: bool = False

    def covers(self, v) -> bool:
        for lo, hi in self.ranges:
            if (lo is None or v >= lo) and (hi is None or v < hi):
                return True
        return False


@dataclass
class View:
    deployments: dict       # id -> (criticality, windows, {package key: version key})
    releases: dict          # package key -> [version key] ascending
    text: dict              # (package key, version key) -> text as released
    yanked: set             # {(package key, version key)}
    advisories: dict        # id -> Adv
    by_package: dict        # package key -> [advisory id]
    exposures: dict         # (deployment id, advisory id) -> opened_day
    frozen: dict            # deployment id -> [(from, until)]
    needs: dict = field(default_factory=dict)   # (package key, version key) -> [(dep key, lo, hi)]
    accepted: dict = field(default_factory=dict)    # (deployment id, advisory id) -> accepted_until
    team: dict = field(default_factory=dict)        # deployment id -> team id
    history: list = field(default_factory=list)     # (plan day, deployment id, package key, version key)


@dataclass
class Params:
    H: int = 7
    gap_mult: float = 1.0
    use_likelihood: bool = True
    new_penalty: float = 1.0
    starts: int = 8          # start versions tried per exposed package
    depth: int = 5           # most packages in a bundle searched in phase 1
    nodes: int = 120         # search nodes per package in phase 1
    per_dep: int = 10        # bundles kept per deployment
    budget_s: float = 0.6    # wall-clock guard for phase 2
    fail_aware: bool = True  # discount teams whose upgrades just failed
    pend_aware: bool = True  # discount re-planning an upgrade that may just be reported late
    prior_block: float = 1 / 6
    cont: float = 0.75
    unc: float = 0.17
    win: int = 3
    fail_share: float = 0.05
    late_share: float = 0.3
    accept_soft: bool = False   # neutral on tune and held (bench/sweep.py): off


DEFAULT = Params()


def _p_exploit(a: Adv, day: int, t: int) -> float:
    if a.exploited_day is not None and a.exploited_day <= day:
        return 1.0
    L = a.likelihood / 1000.0
    pub = a.published_day

    def f0(d):
        x = d - pub
        return 0.0 if x <= 0 else 1.0 - math.exp(-x / 10.0)
    base = f0(day)
    denom = 1.0 - L * base
    if denom <= 0:
        return 1.0
    return min(1.0, max(0.0, L * (f0(day + t) - base) / denom))


def _value(a: Adv, crit: int, due: int, day: int, H: int, use_lik: bool, until=None) -> float:
    total = 0.0
    known = a.exploited_day is not None and a.exploited_day <= day
    for t in range(H):
        if until is not None and day + t <= until:
            continue
        if known:
            x = 10.0
        elif use_lik:
            x = 1.0 + 9.0 * _p_exploit(a, day, t)
        else:
            x = 1.0
        total += x * (5 if day + t > due else 1)
    return crit * a.severity * total


def _frozen(freezes, day) -> bool:
    return bool(freezes) and any(f <= day <= u for f, u in freezes)


def _next_gap(day: int, windows, freezes) -> int:
    for g in range(1, 15):
        d = day + g
        if d % 7 in windows and not _frozen(freezes, d):
            return g
    return 7


@dataclass
class Bundle:
    dep: str
    chosen: dict            # package key -> version key
    gain: float
    units: frozenset        # shareable (package key, version key) units
    plain: int              # private (plain) upgrades


class _Dep:
    __slots__ = ("dep", "crit", "H", "running", "exps", "soft", "p", "moved", "_req", "_newer",
                 "bundles")

    def __init__(self, dep, crit, H, running, exps, soft=None, p=1.0):
        self.dep, self.crit, self.H, self.running, self.exps = dep, crit, H, running, exps
        self.soft = soft or {}      # package key -> {advisory: value} accepted today, closed for later days
        self.p = p                  # chance an upgrade of this deployment is carried out
        self.moved: dict = {}       # package key -> (version key, text)
        self._req = None
        self._newer: dict = {}
        self.bundles: list = []


class Planner:
    def __init__(self, view: View, day: int, slots: int, p: Params):
        self.v, self.day, self.slots, self.p = view, day, slots, p
        self.cover_cache: dict = {}
        self.vc: dict = {}
        self.vn: dict = {}
        self.t0 = time.perf_counter()
        self.paid: set = set()
        self.cost = 0
        self.deps: dict = {}

    # ---- caches ---------------------------------------------------------------------
    def cover(self, pk, vk):
        k = (pk, vk)
        r = self.cover_cache.get(k)
        if r is None:
            r = self.cover_cache[k] = frozenset(
                aid for aid in self.v.by_package.get(pk, ())
                if not self.v.advisories[aid].withdrawn and self.v.advisories[aid].covers(vk))
        return r

    def vclose(self, adv, crit, due, H):
        k = (adv, crit, due, H)
        r = self.vc.get(k)
        if r is None:
            r = self.vc[k] = _value(self.v.advisories[adv], crit, due, self.day, H, self.p.use_likelihood)
        return r

    def vclose2(self, adv, crit, due, H, until):
        if until is None:
            return self.vclose(adv, crit, due, H)
        return _value(self.v.advisories[adv], crit, due, self.day, H, self.p.use_likelihood, until)

    def vnew(self, adv, crit, H):
        k = (adv, crit, H)
        r = self.vn.get(k)
        if r is None:
            a = self.v.advisories[adv]
            r = self.vn[k] = _value(a, crit, fix_by(self.day, a.severity), self.day, H, self.p.use_likelihood)
        return r

    # ---- per-deployment helpers -----------------------------------------------------
    def requirers(self, D: _Dep):
        if D._req is None:
            req: dict = {}
            needs = self.v.needs
            for holder, hv in D.running.items():
                for dep, lo, hi in needs.get((holder, hv), ()):
                    req.setdefault(dep, []).append((holder, lo, hi))
            D._req = req
        return D._req

    def newer(self, D: _Dep, pk):
        r = D._newer.get(pk)
        if r is None:
            run = D.running.get(pk)
            r = []
            if run is not None:
                for vk in reversed(self.v.releases.get(pk, ())):
                    if vk <= run:
                        break
                    if (pk, vk) not in self.v.yanked:
                        r.append(vk)
            D._newer[pk] = r
        return r

    def problem(self, D: _Dep, chosen: dict):
        """First requirement left broken once `D.moved` and `chosen` are carried out, as
        (holder, required package, lo, hi), or None."""
        needs = self.v.needs
        running = D.running
        moved = D.moved
        req = self.requirers(D)

        def now(pk):
            if pk in chosen:
                return chosen[pk]
            m = moved.get(pk)
            return m[0] if m is not None else running.get(pk)
        for src in (chosen, moved):
            for pk, val in src.items():
                vk = val if src is chosen else val[0]
                for dep, lo, hi in needs.get((pk, vk), ()):
                    rv = now(dep)
                    if rv is None or (lo is not None and rv < lo) or (hi is not None and rv >= hi):
                        return pk, dep, lo, hi
                for holder, lo, hi in req.get(pk, ()):
                    if holder in chosen or holder in moved:
                        continue
                    if (lo is not None and vk < lo) or (hi is not None and vk >= hi):
                        return holder, pk, lo, hi
        return None

    def needed(self, chosen: dict) -> int:
        n = 0
        seen = set()
        for pk, vk in chosen.items():
            if pk[0] == "plain":
                n += 1
            elif (pk, vk) not in self.paid and (pk, vk) not in seen:
                seen.add((pk, vk))
                n += 1
        return n

    # ---- bundle generation ----------------------------------------------------------
    def starts(self, D: _Dep, pk, exact: bool):
        exps = D.exps[pk]
        out, seen = [], set()
        req = self.requirers(D)
        for vk in self.newer(D, pk):
            cov = self.cover(pk, vk)
            if all(a in cov for a in exps):
                continue                      # closes nothing
            if not exact:
                sig = (cov, tuple(self.v.needs.get((pk, vk), ())),
                       tuple((lo is None or vk >= lo) and (hi is None or vk < hi)
                             for _, lo, hi in req.get(pk, ())))
                if sig in seen:
                    continue
                seen.add(sig)
            out.append(vk)
            if not exact and len(out) >= self.p.starts:
                break
        return out

    def gen(self, D: _Dep, remaining: int, exact: bool = False, first_only: bool = False) -> list:
        results: dict = {}
        p = self.p
        for pk in sorted(D.exps):
            if pk in D.moved:
                continue
            found_pk = 0
            for vk in self.starts(D, pk, exact):
                nodes = [0]
                seen: set = set()
                limit = 10 ** 9 if exact else p.nodes

                def dfs(chosen):
                    key = frozenset(chosen.items())
                    if key in seen or nodes[0] >= limit:
                        return
                    seen.add(key)
                    nodes[0] += 1
                    if not exact and len(chosen) > p.depth:
                        return
                    if self.needed(chosen) > remaining:
                        return
                    if exact and time.perf_counter() - self.t0 > p.budget_s:
                        return
                    prob = self.problem(D, chosen)
                    if prob is None:
                        results.setdefault(key, dict(chosen))
                        return
                    holder, dep, lo, hi = prob
                    opts = []
                    if dep not in chosen and dep not in D.moved:
                        fits = [(dep, v) for v in self.newer(D, dep)
                                if (lo is None or v >= lo) and (hi is None or v < hi)]
                        opts += fits if exact else fits[:3]
                    if holder not in chosen and holder not in D.moved:
                        ho = [(holder, v) for v in self.newer(D, holder)]
                        opts += ho if exact else ho[:4]
                    for k, v in opts:
                        chosen[k] = v
                        dfs(chosen)
                        del chosen[k]
                        if first_only and results:
                            return
                dfs({pk: vk})
                if first_only and results:
                    found_pk = 1
                    break
        out = []
        for chosen in results.values():
            out.append(self.bundle(D, chosen))
        out.sort(key=lambda b: (-b.gain, b.plain + len(b.units), sorted(b.chosen.items())))
        return out if exact else out[:p.per_dep]

    def bundle(self, D: _Dep, chosen: dict) -> Bundle:
        gain = 0.0
        pen = self.p.new_penalty
        units, plain = set(), 0
        for pk, vk in chosen.items():
            cov = self.cover(pk, vk)
            cur = D.exps.get(pk, {})
            soft = D.soft.get(pk, {})
            g = 0.0
            for a, val in cur.items():
                if a not in cov:
                    g += val
            for a, val in soft.items():
                if a not in cov:
                    g += val
            for a in cov:
                if a not in cur and a not in soft:
                    g -= pen * self.vnew(a, D.crit, D.H)
            gain += g * D.p * self.pend.get((D.dep, pk), 1.0)
            if pk[0] == "plain":
                plain += 1
            else:
                units.add((pk, vk))
        return Bundle(D.dep, chosen, gain, frozenset(units), plain)

    def factors(self):
        """Chance an upgrade is carried out: per team from what its latest planned upgrades did,
        per (deployment, package) from an upgrade planned lately that no scan has confirmed."""
        v, day, p = self.v, self.day, self.p
        self.team_p, self.pend = {}, {}
        if not v.history:
            return
        by_team: dict = {}
        for pd, dep, pk, vk in v.history:
            run = v.deployments[dep][2].get(pk)
            conf = run is None or run >= vk
            if p.fail_aware and day - p.win <= pd < day:
                by_team.setdefault(v.team.get(dep), {}).setdefault(pd, []).append(conf)
            if p.pend_aware and not conf and pd < day:
                n = day - pd
                late = (1 - p.fail_share) * p.late_share * max(0, 14 - n) / 14.0
                f = p.fail_share / (p.fail_share + late) if late > 0 else 1.0
                key = (dep, pk)
                self.pend[key] = min(f, self.pend.get(key, 1.0))
        for team, days in by_team.items():
            pd = max(days)
            confs = days[pd]
            if any(confs):
                continue
            k = len(confs)
            post = p.prior_block / (p.prior_block + (1 - p.prior_block) * p.unc ** k)
            self.team_p[team] = 1.0 - post * p.cont ** (day - pd)

    # ---- the plan -------------------------------------------------------------------
    def setup(self):
        v, day, p = self.v, self.day, self.p
        wd = day % 7
        self.factors()
        raw: dict = {}
        for (dep, adv), opened in v.exposures.items():
            crit, windows, packages = v.deployments[dep]
            if wd not in windows or _frozen(v.frozen.get(dep), day):
                continue
            a = v.advisories[adv]
            if a.withdrawn or a.package not in packages:
                continue
            until = v.accepted.get((dep, adv))
            if until is not None and until < day:
                until = None
            raw.setdefault(dep, {}).setdefault(a.package, []).append((adv, opened, until))
        for dep, pkgs in raw.items():
            crit, windows, packages = v.deployments[dep]
            gap = _next_gap(day, windows, v.frozen.get(dep))
            H = max(1, int(round(p.H + p.gap_mult * (gap - 1))))
            exps, soft = {}, {}
            for pk, lst in pkgs.items():
                for adv, op, until in lst:
                    a = v.advisories[adv]
                    val = self.vclose2(adv, crit, fix_by(op, a.severity), H, until)
                    if until is None:
                        exps.setdefault(pk, {})[adv] = val
                    elif p.accept_soft and val > 0:
                        soft.setdefault(pk, {})[adv] = val
            if not exps:
                continue
            tp = self.team_p.get(v.team.get(dep), 1.0)
            self.deps[dep] = _Dep(dep, crit, H, packages, exps, soft, tp)

    def apply(self, b: Bundle):
        D = self.deps[b.dep]
        for pk, vk in b.chosen.items():
            D.moved[pk] = (vk, self.v.text[(pk, vk)])
            if pk[0] == "plain":
                self.cost += 1
            elif (pk, vk) not in self.paid:
                self.paid.add((pk, vk))
                self.cost += 1
        D._req = None
        D._newer = {}
        D.bundles = []

    def needed_of(self, b: Bundle) -> frozenset:
        return b.units - self.paid

    def run(self) -> list[dict]:
        self.setup()
        slots = self.slots
        for D in self.deps.values():
            D.bundles = self.gen(D, slots)
        stale: set = set()
        # ---- phase 1
        while self.cost < slots:
            for dep in stale:
                self.deps[dep].bundles = self.gen(self.deps[dep], slots - self.cost)
            stale = set()
            # free bundles first (positive gain, nothing new to pay)
            took = False
            for dep in sorted(self.deps):
                D = self.deps[dep]
                best = None
                for b in D.bundles:
                    if b.gain > 0 and b.plain == 0 and not self.needed_of(b):
                        if best is None or b.gain > best.gain:
                            best = b
                if best is not None:
                    self.apply(best)
                    stale.add(dep)
                    took = True
            if took:
                continue
            pick = self.pick()
            if pick is None:
                break
            self.apply(pick)
            stale.add(pick.dep)
        # the last slot may have opened units others can join for nothing
        for _ in range(3):
            for dep in stale:
                self.deps[dep].bundles = self.gen(self.deps[dep], 0)
            stale = set()
            for dep in sorted(self.deps):
                D = self.deps[dep]
                best = None
                for b in D.bundles:
                    if b.gain > 0 and b.plain == 0 and not self.needed_of(b):
                        if best is None or b.gain > best.gain:
                            best = b
                if best is not None:
                    self.apply(best)
                    stale.add(dep)
            if not stale:
                break
        for dep in stale:
            self.deps[dep].bundles = []
        # ---- phase 2: rule 4, exact
        self.phase2()
        out = []
        for dep, D in self.deps.items():
            for pk, (vk, text) in D.moved.items():
                out.append({"deployment_id": dep, "ecosystem": pk[0], "package": pk[1], "version": text})
        out.sort(key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"]))
        return out

    def pick(self):
        remaining = self.slots - self.cost
        groups: dict = {}     # needed frozenset -> {dep: best gain}   (plain-free bundles)
        cands = []
        for dep in sorted(self.deps):
            D = self.deps[dep]
            for b in D.bundles:
                if b.gain <= 0:
                    continue
                need = self.needed_of(b)
                c = b.plain + len(need)
                if c == 0 or c > remaining:
                    continue
                cands.append((b, need, c))
                if b.plain == 0:
                    g = groups.setdefault(need, {})
                    if g.get(dep, 0) < b.gain:
                        g[dep] = b.gain
        if not cands:
            return None
        join_cache: dict = {}

        def join(need):
            r = join_cache.get(need)
            if r is None:
                best: dict = {}
                items = sorted(need)
                if len(items) <= 5:
                    n = len(items)
                    for mask in range(1, 1 << n):
                        sub = frozenset(items[i] for i in range(n) if mask >> i & 1)
                        g = groups.get(sub)
                        if g:
                            for d, gain in g.items():
                                if best.get(d, 0) < gain:
                                    best[d] = gain
                else:
                    g = groups.get(need)
                    if g:
                        best = dict(g)
                r = join_cache[need] = best
            return r
        top = None
        for b, need, c in cands:
            j = join(need)
            value = b.gain + sum(j.values()) - j.get(b.dep, 0.0)
            key = (value / c, value, b.dep, sorted(b.chosen.items()))
            if top is None or key[:2] > top[0][:2] or (key[:2] == top[0][:2] and key[2:] < top[0][2:]):
                top = (key, b)
        return top[1]

    def phase2(self):
        slots = self.slots
        while self.cost < slots:
            remaining = slots - self.cost
            best = None
            for dep in sorted(self.deps):
                D = self.deps[dep]
                if time.perf_counter() - self.t0 > self.p.budget_s:
                    break
                found = self.gen(D, remaining, exact=True, first_only=True)
                if found:
                    b = found[0]
                    if best is None or b.gain > best.gain:
                        best = b
            if best is None:
                return
            self.apply(best)


def plan(view: View, day: int, slots: int, p: Params = DEFAULT) -> list[dict]:
    if slots <= 0:
        return []
    return Planner(view, day, slots, p).run()


# ---------------------------------------------------------------------------------------
# Adapter: State (storage.py contract) -> View
# ---------------------------------------------------------------------------------------

class _Needs:
    """`state.release_requires` as (required package, lo, hi) triples, converted on demand."""

    def __init__(self, raw):
        self.raw, self.cache = raw, {}

    def get(self, key, default=()):
        r = self.cache.get(key)
        if r is None:
            raw = self.raw.get(key)
            r = self.cache[key] = tuple((dep, lo, hi) for dep, (lo, hi) in raw) if raw else ()
        return r


def view_of(state, day=None, back: int = 20) -> View:
    """Adapt the authoritative `State` (stage 4 contract) to a `View`.  `day`: the plan's day."""
    from .versions import parse
    advisories = {
        aid: Adv(a["pk"], list(a["ranges"]), a["severity"], a["likelihood"], a["published_day"],
                 a["exploited_day"], a.get("withdrawn_day") is not None)
        for aid, a in state.advisories.items()}
    deployments = {
        did: (d["criticality"], tuple(d["windows"]), d["packages"])
        for did, d in state.deployments.items()}
    exposures = {key: e["opened_day"] for key, e in state.exposures.items()}
    accepted: dict = {}
    for _, dep, adv, frm, until in state.acceptances:
        if day is None or frm <= day <= until:
            if accepted.get((dep, adv), -1) < until:
                accepted[(dep, adv)] = until
    history = []
    if day is not None:
        for pd, pl in state.plans.items():
            if day - back <= pd < day:
                for u in pl["upgrades"]:
                    history.append((pd, u["deployment_id"], (u["ecosystem"], u["package"]),
                                    parse(u["ecosystem"], u["version"])))
    team = {did: d["team_id"] for did, d in state.deployments.items()}
    return View(deployments=deployments, releases=state.releases, text=state.release_text,
                yanked=state.yanked, advisories=advisories, by_package=state.adv_by_pkg,
                exposures=exposures, frozen=state.freezes, needs=_Needs(state.release_requires),
                accepted=accepted, team=team, history=history)


def build_plan(state, day: int, slots: int) -> list[dict]:
    """Upgrades for `day`; `state` is read, never changed."""
    return plan(view_of(state, day), day, slots, DEFAULT)
