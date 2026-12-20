"""Plan builder for `POST /plans` (spec sections 10 and stage 2 "Plans").

Pure core (`plan`, benchmarked by `bench/`) plus `build_plan(state, day, slots)`, which adapts
the authoritative `State` to it (read-only; never mutates `state`).

Packages are keys `(ecosystem, name)`; versions are opaque, totally ordered keys (equal key =
same version).  Upgrades of one non-`plain` package to one version share a slot, so the plan is
a selection of *items* of cost one slot: a `plain` (deployment, package) upgrade, or a
(package, version) group that any number of deployments join.  Rules 3 and 4 of spec section 1
(with stage 2's amendments: slots, yanks, freezes) hold by construction; only the choice of
items and of target versions is a decision.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


def fix_by(opened: int, severity: int) -> int:
    for floor, days in BANDS:
        if severity >= floor:
            return opened + days
    raise AssertionError


@dataclass
class Adv:
    package: tuple
    ranges: list            # [(lo key|None, hi key|None)]
    severity: int
    likelihood: int
    published_day: int
    exploited_day: int | None = None

    def covers(self, v) -> bool:
        for lo, hi in self.ranges:
            if (lo is None or v >= lo) and (hi is None or v < hi):
                return True
        return False


@dataclass
class View:
    deployments: dict       # id -> (criticality, windows, {package key: version key})
    releases: dict          # package key -> [version key] sorted ascending
    text: dict              # (package key, version key) -> text as released
    yanked: set             # {(package key, version key)}
    advisories: dict        # id -> Adv
    by_package: dict        # package key -> [advisory id]
    exposures: dict         # (deployment id, advisory id) -> opened_day
    frozen: dict            # deployment id -> [(from, until)]


@dataclass
class Params:
    H: int = 7
    gap_mult: float = 1.0
    use_likelihood: bool = True
    new_penalty: float = 1.0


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


def _value(a: Adv, crit: int, due: int, day: int, H: int, use_lik: bool) -> float:
    total = 0.0
    known = a.exploited_day is not None and a.exploited_day <= day
    for t in range(H):
        if known:
            x = 10.0
        elif use_lik:
            x = 1.0 + 9.0 * _p_exploit(a, day, t)
        else:
            x = 1.0
        total += x * (5 if day + t > due else 1)
    return crit * a.severity * total


def _next_gap(day: int, windows, freezes) -> int:
    for g in range(1, 15):
        d = day + g
        if d % 7 in windows and not (freezes and any(f <= d <= u for f, u in freezes)):
            return g
    return 7


def _frozen(freezes, day) -> bool:
    return bool(freezes) and any(f <= day <= u for f, u in freezes)


def plan(view: View, day: int, slots: int, p: Params = DEFAULT) -> list[dict]:
    if slots <= 0:
        return []
    wd = day % 7
    groups: dict = {}
    for (dep, adv), opened in view.exposures.items():
        crit, windows, packages = view.deployments[dep]
        if wd not in windows or _frozen(view.frozen.get(dep), day):
            continue
        a = view.advisories[adv]
        if a.package not in packages:
            continue
        groups.setdefault((dep, a.package), []).append((adv, opened))

    by_pkg: dict = {}
    for key in groups:
        by_pkg.setdefault(key[1], []).append(key)

    close_cache: dict = {}
    new_cache: dict = {}

    def vclose(adv, crit, due, H):
        k = (adv, crit, due, H)
        r = close_cache.get(k)
        if r is None:
            r = close_cache[k] = _value(view.advisories[adv], crit, due, day, H, p.use_likelihood)
        return r

    def vnew(adv, crit, H):
        k = (adv, crit, H)
        r = new_cache.get(k)
        if r is None:
            a = view.advisories[adv]
            r = new_cache[k] = _value(a, crit, fix_by(day, a.severity), day, H, p.use_likelihood)
        return r

    items = []        # heap of (-value, order key, kind, payload)
    state = {}        # pkg -> dict(pairs=[...], cands=[...]) for shareable packages
    singles = []      # (gain, dep, pkg, text, key) best single option of every pair (phase 2)

    for pkg, keys in by_pkg.items():
        lowest = min(view.deployments[d][2][pkg] for d, _ in keys)
        cands = []   # newest first, one per distinct cover set: (vkey, text, cover)
        seen = set()
        for vk in reversed(view.releases.get(pkg, ())):
            if vk <= lowest:
                break
            if (pkg, vk) in view.yanked:
                continue
            text = view.text[(pkg, vk)]
            cov = frozenset(aid for aid in view.by_package.get(pkg, ())
                            if view.advisories[aid].covers(vk))
            if cov in seen:
                continue
            seen.add(cov)
            cands.append((vk, text, cov))
        if not cands:
            continue
        pairs = []   # (dep, {cand idx: gain})
        for dep, _ in keys:
            crit, windows, packages = view.deployments[dep]
            running = packages[pkg]
            gap = _next_gap(day, windows, view.frozen.get(dep))
            H = max(1, int(round(p.H + p.gap_mult * (gap - 1))))
            exps = {adv: vclose(adv, crit, fix_by(opened, view.advisories[adv].severity), H)
                    for adv, opened in groups[(dep, pkg)]}
            total = sum(exps.values())
            gains = {}
            for i, (vk, text, cov) in enumerate(cands):
                if vk <= running:
                    continue
                hit = [adv for adv in exps if adv in cov]
                if len(hit) == len(exps):
                    continue            # closes nothing
                g = total - sum(exps[adv] for adv in hit)
                if len(cov) > len(hit):
                    g -= p.new_penalty * sum(vnew(adv, crit, H) for adv in cov if adv not in exps)
                gains[i] = g
            if gains:
                pairs.append((dep, gains))
        if not pairs:
            continue
        best_single = []
        for dep, g in pairs:
            i = min(g, key=lambda i: (-g[i], i))
            best_single.append((g[i], dep, i))
            singles.append((-g[i], pkg, dep, i, cands))
        if pkg[0] == "plain":
            for gain, dep, i in best_single:
                if gain > 0:
                    items.append((-gain, (pkg, dep), "single", (pkg, dep, i, cands)))
        else:
            st = state[pkg] = {"pairs": pairs, "cands": cands, "left": set(range(len(pairs)))}
            _push_group(items, pkg, st)

    heapq.heapify(items)
    chosen = []          # (pkg, text, [deps])
    used = set()         # (dep, pkg) assigned
    open_groups = set()  # (package, version key) of shareable packages that already hold a slot
    cost = 0
    while items and cost < slots:
        negv, _, kind, payload = heapq.heappop(items)
        if kind == "single":
            pkg, dep, i, cands = payload
            chosen.append((pkg, cands[i][1], [dep]))
            used.add((dep, pkg))
            cost += 1
        else:
            pkg = payload
            st = state[pkg]
            ci, members = _best_group(st)
            open_groups.add((pkg, st["cands"][ci][0]))
            chosen.append((pkg, st["cands"][ci][1], [st["pairs"][m][0] for m in members]))
            for m in members:
                used.add((st["pairs"][m][0], pkg))
                st["left"].discard(m)
            cost += 1
            _push_group(items, pkg, st, heap=items)
    if cost < slots:
        # rule 4: still room, so every remaining closable pair must be considered; least harm first
        singles.sort(key=lambda s: (s[0], s[1], s[2]))
        for negv, pkg, dep, i, cands in singles:
            if cost >= slots:
                break               # full: everything left is optional, and none of it helps
            if (dep, pkg) in used:
                continue
            key = (pkg, cands[i][0])
            free = pkg[0] != "plain" and key in open_groups     # joins a slot already paid for
            if not free:
                if cost >= slots:
                    continue
                cost += 1
                if pkg[0] != "plain":
                    open_groups.add(key)
            chosen.append((pkg, cands[i][1], [dep]))
            used.add((dep, pkg))
    out = []
    for pkg, text, deps in chosen:
        for dep in deps:
            out.append({"deployment_id": dep, "ecosystem": pkg[0], "package": pkg[1], "version": text})
    out.sort(key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"]))
    return out


def _best_group(st):
    best = None
    for ci in range(len(st["cands"])):
        total, members = 0.0, []
        for m in st["left"]:
            g = st["pairs"][m][1].get(ci)
            if g is not None and g > 0:
                total += g
                members.append(m)
        if members and (best is None or total > best[0]):
            best = (total, ci, sorted(members))
    return None if best is None else (best[1], best[2])


def _push_group(items, pkg, st, heap=None):
    best = None
    for ci in range(len(st["cands"])):
        total = 0.0
        n = 0
        for m in st["left"]:
            g = st["pairs"][m][1].get(ci)
            if g is not None and g > 0:
                total += g
                n += 1
        if n and (best is None or total > best):
            best = total
    if best is None:
        return
    entry = (-best, (pkg, ""), "group", pkg)
    if heap is None:
        items.append(entry)
    else:
        heapq.heappush(heap, entry)


# ---------------------------------------------------------------------------------------
# Adapter: State (storage.py contract) -> View
# ---------------------------------------------------------------------------------------

def view_of(state) -> View:
    advisories = {
        aid: Adv(a["pk"], list(a["ranges"]), a["severity"], a["likelihood"],
                 a["published_day"], a["exploited_day"])
        for aid, a in state.advisories.items()}
    deployments = {
        did: (d["criticality"], tuple(d["windows"]), d["packages"])
        for did, d in state.deployments.items()}
    exposures = {key: e["opened_day"] for key, e in state.exposures.items()}
    return View(deployments=deployments, releases=state.releases, text=state.release_text,
                yanked=state.yanked, advisories=advisories, by_package=state.adv_by_pkg,
                exposures=exposures, frozen=state.freezes)


def build_plan(state, day: int, slots: int) -> list[dict]:
    """Upgrades for `day`; `state` is read, never changed."""
    return plan(view_of(state), day, slots, DEFAULT)
