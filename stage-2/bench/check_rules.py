"""Randomised check of rules 3 and 4 (spec section 1 with stage 2's slot counting, yanks, freezes)
against an independent verifier, on many small worlds built to make upgrades harmful (so the
rule 4 fill is exercised).  Exits non-zero on the first violation.

    python bench/check_rules.py [cases]
"""
import _env  # noqa: F401
import random
import sys

from app.planner import Adv, View, plan

ECOS = ("plain", "wren", "heron")


def world(rng):
    pkgs = [(rng.choice(ECOS), f"p{i}") for i in range(rng.randint(1, 4))]
    releases = {p: [(v,) for v in range(rng.randint(2, 7))] for p in pkgs}
    text = {(p, v): f"{v[0]}.0.0" for p in pkgs for v in releases[p]}
    yanked = {(p, v) for p in pkgs for v in releases[p] if rng.random() < 0.2}
    advisories, by_pkg = {}, {p: [] for p in pkgs}
    for n in range(rng.randint(1, 8)):
        p = rng.choice(pkgs)
        lo = rng.randrange(0, 5)
        hi = lo + rng.randint(1, 4)       # wide ranges: upgrades often open other exposures
        advisories[f"A{n}"] = Adv(p, [((lo,), (hi,))], rng.randint(1, 100), rng.randint(0, 900),
                                  rng.randrange(0, 10))
        by_pkg[p].append(f"A{n}")
    deps, exposures, frozen = {}, {}, {}
    for d in range(rng.randint(1, 8)):
        run = {p: rng.choice(releases[p]) for p in pkgs if rng.random() < 0.8}
        deps[f"d{d}"] = (rng.randint(1, 5), tuple(sorted(rng.sample(range(7), rng.randint(1, 7)))), run)
        if rng.random() < 0.3:
            frozen[f"d{d}"] = [(rng.randint(0, 6), rng.randint(6, 9))]
        for p, v in run.items():
            for aid in by_pkg[p]:
                if advisories[aid].covers(v):
                    exposures[(f"d{d}", aid)] = rng.randrange(0, 10)
    return View(deployments=deps, releases=releases, text=text, yanked=yanked, advisories=advisories,
                by_package=by_pkg, exposures=exposures, frozen=frozen)


def verify(view, day, slots, out):
    seen = set()
    texts = {t: k for k, t in view.text.items()}
    for u in out:
        pkg = (u["ecosystem"], u["package"])
        key = (u["deployment_id"], pkg)
        crit, windows, packages = view.deployments[u["deployment_id"]]
        assert day % 7 in windows, "outside window"
        assert not any(f <= day <= x for f, x in view.frozen.get(u["deployment_id"], ())), "frozen"
        assert pkg in packages, "not run"
        vk = [k for (p, k), t in view.text.items() if p == pkg and t == u["version"]]
        assert vk and vk[0] in view.releases[pkg], "not released"
        assert (pkg, vk[0]) not in view.yanked, "yanked"
        assert vk[0] > packages[pkg], "not newer"
        assert key not in seen, "twice"
        seen.add(key)
    cost = len({(u["ecosystem"], u["package"], u["version"]) for u in out if u["ecosystem"] != "plain"}) \
        + sum(u["ecosystem"] == "plain" for u in out)
    assert cost <= slots, f"cost {cost} > slots {slots}"
    if cost < slots:
        for (dep, aid) in view.exposures:
            a = view.advisories[aid]
            crit, windows, packages = view.deployments[dep]
            if day % 7 not in windows or any(f <= day <= x for f, x in view.frozen.get(dep, ())):
                continue
            if (dep, a.package) in seen or a.package not in packages:
                continue
            closers = [v for v in view.releases[a.package]
                       if v > packages[a.package] and (a.package, v) not in view.yanked and not a.covers(v)]
            assert not closers, f"rule 4: cost {cost}<{slots} yet {dep} {a.package} could close {aid}"


if __name__ == "__main__":
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 20000
    rng = random.Random(7)
    for n in range(cases):
        view = world(rng)
        day, slots = rng.randrange(0, 14), rng.randint(0, 6)
        out = plan(view, day, slots)
        try:
            verify(view, day, slots, out)
        except AssertionError as e:
            print("VIOLATION case", n, e)
            sys.exit(1)
    print(f"{cases} random worlds: no rule 3/4 violation")
