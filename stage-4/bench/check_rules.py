"""Randomised check of rules 3 and 4 as stage 3 states them (requirements, slot sharing, yanks,
freezes) against an independent verifier written from the spec: rule 3 by re-checking every
requirement of and on each upgraded package, rule 4 by an exhaustive search (the same one the
simulator `world_3.World.closing` runs) for a set of one deployment's upgrades that would still fit
and close an exposure.  Exits non-zero on the first violation.

    python bench/check_rules.py [cases]
"""
import _env  # noqa: F401
import random
import sys

from app.planner import Adv, View, plan

ECOS = ("plain", "wren")


def world(rng):
    pkgs = sorted({(rng.choice(ECOS), f"p{i}") for i in range(rng.randint(2, 5))})
    releases = {p: [(v,) for v in range(rng.randint(2, 6))] for p in pkgs}
    text = {(p, v): f"{v[0]}.0.0" for p in pkgs for v in releases[p]}
    yanked = {(p, v) for p in pkgs for v in releases[p] if rng.random() < 0.15}
    needs = {}
    for p in pkgs:
        for v in releases[p]:
            req = []
            for q in pkgs:
                if q != p and q[0] == p[0] and rng.random() < 0.45:
                    lo = (rng.randrange(0, 4),) if rng.random() < 0.6 else None
                    hi = (rng.randrange(1, 7),) if rng.random() < 0.6 else None
                    req.append((q, lo, hi))
            if req:
                needs[(p, v)] = tuple(req)
    advisories, by_pkg = {}, {p: [] for p in pkgs}
    for n in range(rng.randint(1, 6)):
        p = rng.choice(pkgs)
        lo = rng.randrange(0, 4)
        advisories[f"A{n}"] = Adv(p, [((lo,), (lo + rng.randint(1, 4),))], rng.randint(1, 100),
                                  rng.randint(0, 900), rng.randrange(0, 10))
        by_pkg[p].append(f"A{n}")
    deps, exposures, frozen = {}, {}, {}
    for d in range(rng.randint(1, 5)):
        run = {p: rng.choice(releases[p]) for p in pkgs if rng.random() < 0.8}
        deps[f"d{d}"] = (rng.randint(1, 5), tuple(sorted(rng.sample(range(7), rng.randint(1, 7)))), run)
        if rng.random() < 0.2:
            frozen[f"d{d}"] = [(rng.randint(0, 6), rng.randint(6, 9))]
        for p, v in run.items():
            for aid in by_pkg[p]:
                if advisories[aid].covers(v):
                    exposures[(f"d{d}", aid)] = rng.randrange(0, 10)
    for aid, a in advisories.items():
        if rng.random() < 0.1:
            a.withdrawn = True
    exposures = {k: v for k, v in exposures.items() if not advisories[k[1]].withdrawn}
    accepted = {k: rng.randrange(0, 20) for k in exposures if rng.random() < 0.3}
    team = {d: f"t{rng.randrange(3)}" for d in deps}
    history = []
    for _ in range(rng.randint(0, 8)):
        d = rng.choice(sorted(deps))
        p = rng.choice(pkgs)
        history.append((rng.randrange(0, 14), d, p, rng.choice(releases[p])))
    return View(deployments=deps, releases=releases, text=text, yanked=yanked, advisories=advisories,
                by_package=by_pkg, exposures=exposures, frozen=frozen, needs=needs, accepted=accepted,
                team=team, history=history)


def holds(v, lo, hi):
    return v is not None and (lo is None or v >= lo) and (hi is None or v < hi)


def broken(view, running, moves):
    """First requirement left broken after `moves` ({package: version}) on `running`, or None."""
    now = dict(running)
    now.update(moves)
    for key, v in now.items():
        for dep, lo, hi in view.needs.get((key, v), ()):
            if (key in moves or dep in moves) and not holds(now.get(dep), lo, hi):
                return key, dep, lo, hi
    return None


def cost_of(moves_by_dep):
    units = set()
    plain = 0
    for moves in moves_by_dep.values():
        for pk, vk in moves.items():
            if pk[0] == "plain":
                plain += 1
            else:
                units.add((pk, vk))
    return len(units) + plain


def verify(view, day, slots, out):
    by_text = {(p, t): k for (p, k), t in view.text.items()}
    moves: dict = {}
    for u in out:
        pk = (u["ecosystem"], u["package"])
        d = u["deployment_id"]
        crit, windows, packages = view.deployments[d]
        assert day % 7 in windows, "outside window"
        assert not any(f <= day <= x for f, x in view.frozen.get(d, ())), "frozen"
        assert pk in packages, "not run"
        vk = by_text[(pk, u["version"])]
        assert vk in view.releases[pk] and (pk, vk) not in view.yanked, "not an available release"
        assert vk > packages[pk], "not newer"
        assert pk not in moves.setdefault(d, {}), "twice"
        moves[d][pk] = vk
    for d, mv in moves.items():
        assert broken(view, view.deployments[d][2], mv) is None, f"rule 3 broken on {d}: {mv}"
    cost = cost_of(moves)
    assert cost <= slots, f"cost {cost} > slots {slots}"
    if cost >= slots:
        return
    for (d, aid) in view.exposures:
        a = view.advisories[aid]
        if a.withdrawn or view.accepted.get((d, aid), -1) >= day:
            continue
        crit, windows, packages = view.deployments[d]
        pk = a.package
        if day % 7 not in windows or any(f <= day <= x for f, x in view.frozen.get(d, ())):
            continue
        if pk in moves.get(d, {}) or pk not in packages:
            continue
        done = set(moves.get(d, {}))
        running = packages

        def newer(q):
            return [v for v in view.releases.get(q, ()) if q in running and q not in done
                    and (q, v) not in view.yanked and v > running[q]]

        seen = set()

        def search(chosen):
            if frozenset(chosen.items()) in seen:
                return None
            seen.add(frozenset(chosen.items()))
            trial = {**moves, d: {**moves.get(d, {}), **chosen}}
            if cost_of(trial) > slots:
                return None
            problem = broken(view, running, trial[d])
            if problem is None:
                return chosen
            holder, dep, lo, hi = problem
            opts = [(dep, v) for v in newer(dep) if dep not in chosen and holds(v, lo, hi)]
            opts += [(holder, v) for v in newer(holder) if holder not in chosen]
            for q, v in opts:
                found = search({**chosen, q: v})
                if found:
                    return found
            return None

        for v in newer(pk):
            if a.covers(v):
                continue
            found = search({pk: v})
            assert not found, f"rule 4: cost {cost}<{slots} yet {found} on {d} would close {aid}"


if __name__ == "__main__":
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    rng = random.Random(11)
    done = 0
    for n in range(cases):
        view = world(rng)
        day, slots = rng.randrange(0, 14), rng.randint(0, 6)
        out = plan(view, day, slots)
        try:
            verify(view, day, slots, out)
        except AssertionError as e:
            print("VIOLATION case", n, e)
            sys.exit(1)
        done += bool(out)
    print(f"{cases} random worlds ({done} with upgrades): no rule 3/4 violation")
