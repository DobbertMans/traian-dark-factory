"""Plan builder for `POST /plans` (spec section 10).

The pure core (`plan`) works on a `View` of plain data and is what `bench/` benchmarks; `build_plan`
adapts the authoritative `State` to it.  Rules 3 and 4 of spec section 1 hold by construction: only
deployments windowed today, packages they run, released versions newer than the one they run, one
upgrade per (deployment, package), and every (deployment, package) with a closable open exposure is
a candidate, so slots stay empty only when no such candidate is left.  What is decided is the
order (expected loss avoided) and the target version (fewest/lowest-value exposures afterwards,
newest on a tie).  Read-only: never mutates `state`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


def fix_by(opened: int, severity: int) -> int:
    for floor, days in BANDS:
        if severity >= floor:
            return opened + days
    raise AssertionError


@dataclass
class Adv:
    package: str
    ranges: list            # [(lo tuple|None, hi tuple|None)]
    severity: int
    likelihood: int
    published_day: int
    exploited_day: int | None = None

    def covers(self, v: tuple) -> bool:
        for lo, hi in self.ranges:
            if (lo is None or v >= lo) and (hi is None or v < hi):
                return True
        return False


@dataclass
class View:
    deployments: dict       # id -> (criticality, windows, packages{pkg: tuple})
    releases: dict          # pkg -> sorted list of version tuples
    advisories: dict        # id -> Adv
    by_package: dict        # pkg -> [advisory id]
    exposures: dict         # (deployment id, advisory id) -> opened_day


@dataclass
class Params:
    H: int = 7               # horizon (days) of the value of closing an exposure
    gap_mult: float = 1.0    # extra horizon per day until the deployment's next window
    use_likelihood: bool = True
    new_penalty: float = 1.0  # weight of exposures an upgrade would open
    prefer_newest: bool = True
    gap_power: float = 0.0   # multiply priority by gap ** gap_power


DEFAULT = Params()


def vstr(v: tuple) -> str:
    return f"{v[0]}.{v[1]}.{v[2]}"


def _p_exploit(a: Adv, day: int, t: int, cache: dict) -> float:
    """P(advisory exploited by day+t | state on `day`)."""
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


def _value(a: Adv, crit: int, due: int, day: int, H: int, use_lik: bool) -> float:
    total = 0.0
    sev = a.severity
    known = a.exploited_day is not None and a.exploited_day <= day
    for t in range(H):
        if known:
            x = 10.0
        elif use_lik:
            x = 1.0 + 9.0 * _p_exploit(a, day, t, None)
        else:
            x = 1.0
        total += x * (5 if day + t > due else 1)
    return crit * sev * total


def next_gap(day: int, windows) -> int:
    """Days from `day` to the deployment's next window strictly after today."""
    for g in range(1, 8):
        if (day + g) % 7 in windows:
            return g
    return 7


def plan(view: View, day: int, slots: int, params: Params = DEFAULT) -> list[dict]:
    if slots <= 0:
        return []
    p = params
    wd = day % 7
    # group open exposures by (deployment, package) for deployments windowed today
    groups: dict = {}
    for (dep, adv), opened in view.exposures.items():
        crit, windows, packages = view.deployments[dep]
        if wd not in windows:
            continue
        a = view.advisories[adv]
        if a.package not in packages:
            continue
        groups.setdefault((dep, a.package), []).append((adv, opened))
    cover_cache: dict = {}
    scored = []
    for (dep, pkg), exps in groups.items():
        crit, windows, packages = view.deployments[dep]
        running = packages[pkg]
        newer = [v for v in view.releases.get(pkg, ()) if v > running]
        if not newer:
            continue
        gap = next_gap(day, windows)
        H = int(round(p.H + p.gap_mult * (gap - 1)))
        H = max(1, H)
        open_ids = {adv for adv, _ in exps}
        val_close = {}
        for adv, opened in exps:
            a = view.advisories[adv]
            val_close[adv] = _value(a, crit, fix_by(opened, a.severity), day, H, p.use_likelihood)
        best = None
        for v in newer:
            key = (pkg, v)
            cov = cover_cache.get(key)
            if cov is None:
                cov = cover_cache[key] = frozenset(
                    aid for aid in view.by_package.get(pkg, ()) if view.advisories[aid].covers(v))
            closed = [adv for adv in open_ids if adv not in cov]
            if not closed:
                continue
            gain = sum(val_close[adv] for adv in closed)
            for aid in cov - open_ids:
                a = view.advisories[aid]
                gain -= p.new_penalty * _value(a, crit, fix_by(day, a.severity), day, H,
                                               p.use_likelihood)
            cand = (gain, v if p.prefer_newest else tuple(-x for x in v), v)
            if best is None or cand[:2] > best[:2]:
                best = cand
        if best is None:
            continue
        gain, _, v = best
        if p.gap_power:
            gain = gain * (gap ** p.gap_power) if gain > 0 else gain
        scored.append((-gain, dep, pkg, v))
    scored.sort()
    return [{"deployment_id": dep, "package": pkg, "version": vstr(v)}
            for _, dep, pkg, v in scored[:slots]]


# ---------------------------------------------------------------------------------------
# Adapter: State (storage.py contract) -> View
# ---------------------------------------------------------------------------------------

TUNED = DEFAULT


def view_of(state) -> View:
    advisories = {
        aid: Adv(a["package"], list(a["ranges"]), a["severity"], a["likelihood"],
                 a["published_day"], a["exploited_day"])
        for aid, a in state.advisories.items()}
    deployments = {
        did: (d["criticality"], tuple(d["windows"]), d["packages"])
        for did, d in state.deployments.items()}
    exposures = {key: e["opened_day"] for key, e in state.exposures.items()}
    return View(deployments, state.releases, advisories, state.adv_by_pkg, exposures)


def build_plan(state, day: int, slots: int) -> list[dict]:
    """Upgrades for `day` (spec §10); `state` is read, never changed."""
    return plan(view_of(state), day, slots, TUNED)
