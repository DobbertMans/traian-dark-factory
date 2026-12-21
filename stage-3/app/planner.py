"""Plan builder (owned by optimizer after Stage 3 bootstrap).

Bootstrap = Stage 3 starting policy: Stage 2 policy where an upgrade is added only when
rule 3 (requirements hold after the deployment's upgrades are carried out together) allows
it; repeat walks while they add upgrades; when a walk adds nothing, add the smallest set of
one deployment's upgrades that closes the first closable exposure, then walk again.
"""
from __future__ import annotations

from itertools import combinations, product

MAX_SET = 4          # bootstrap search bound for co-upgrade sets
MAX_VERSIONS = 8     # candidate versions per package considered in a set


def build_plan(state, day: int, slots: int) -> list[dict]:
    ranked = []
    for (did, aid), exp in state.exposures.items():
        dep = state.deployments[did]
        if day % 7 not in dep["windows"] or state.is_frozen(did, day):
            continue
        ranked.append((-state.weight(exp, day), did, aid))
    ranked.sort()
    plan: dict[tuple, tuple] = {}   # (did, pk) -> version key, insertion-ordered

    def slots_used(extra=()):
        keys, n = set(), 0
        for (did, pk), v in list(plan.items()) + list(extra):
            if pk[0] == "plain":
                n += 1
            else:
                keys.add((pk, v))
        return n + len(keys)

    def dep_ups(did, extra=()):
        ups = {pk: v for (d, pk), v in plan.items() if d == did}
        ups.update({pk: v for (_, pk), v in extra})
        return ups

    def newer(did, pk):
        cur = state.deployments[did]["packages"][pk]
        return [v for v in state.releases.get(pk, ()) if v > cur and (pk, v) not in state.yanked]

    def allowed(did, extra):
        return slots_used(extra) <= slots and state.rule3_ok(did, dep_ups(did, extra))

    def walk() -> bool:
        added = False
        for _, did, aid in ranked:
            adv = state.advisories[aid]
            pk = adv["pk"]
            if (did, pk) in plan:
                continue
            for v in newer(did, pk):
                if state.affects(adv, v):
                    continue
                ext = [((did, pk), v)]
                if allowed(did, ext):
                    plan[(did, pk)] = v
                    added = True
                    break
        return added

    def closing_set(did, aid):
        adv = state.advisories[aid]
        pk = adv["pk"]
        if (did, pk) in plan:
            return None
        dep = state.deployments[did]
        # Only packages linked to pk through requirements (current or candidate releases) can matter.
        rr = state.release_requires
        linked, frontier = {pk}, [pk]
        while frontier and len(linked) < 12:
            x = frontier.pop()
            for p, v in dep["packages"].items():
                if p in linked:
                    continue
                cands = [v] + newer(did, p)
                xs = [dep["packages"][x]] + newer(did, x)
                if any(q == x for c in cands for q, _ in rr.get((p, c), ())) or \
                        any(q == p for c in xs for q, _ in rr.get((x, c), ())):
                    linked.add(p)
                    frontier.append(p)
        others = [p for p in sorted(linked) if p != pk and (did, p) not in plan]
        mains = [v for v in newer(did, pk) if not state.affects(adv, v)][:MAX_VERSIONS]
        for size in range(1, MAX_SET + 1):
            for combo in combinations(others, size - 1):
                choices = [newer(did, p)[:MAX_VERSIONS] for p in combo]
                for mv in mains:
                    for vs in product(*choices):
                        ext = [((did, pk), mv)] + [((did, p), v) for p, v in zip(combo, vs)]
                        if allowed(did, ext):
                            return ext
        return None

    failed = set()   # (did, aid, plan size): no closing set fits for this plan state
    while True:
        if walk():
            continue
        for _, did, aid in ranked:
            if (did, aid, len(plan)) in failed:
                continue
            ext = closing_set(did, aid)
            if ext is None:
                failed.add((did, aid, len(plan)))
            if ext:
                for k, v in ext:
                    plan[k] = v
                break
        else:
            break
    return [{"deployment_id": did, "ecosystem": pk[0], "package": pk[1],
             "version": state.release_text[(pk, v)]} for (did, pk), v in plan.items()]
