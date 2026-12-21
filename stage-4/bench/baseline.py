import _env  # noqa: F401
"""Stage 3 starting policy (section 14 as amended by stages 2 and 3), used as the baseline."""
from app.planner import Bundle, Planner, fix_by, Params


def baseline(view, day, slots, params=None):
    P = Planner(view, day, slots, Params(fail_aware=False, pend_aware=False, accept_soft=False))
    P.setup()
    adv_of = view.advisories

    def weight(dep, adv):
        crit = view.deployments[dep][0]
        a = adv_of[adv]
        opened = view.exposures[(dep, adv)]
        exploited = a.exploited_day is not None and a.exploited_day <= day
        return crit * a.severity * (10 if exploited else 1) * (5 if day > fix_by(opened, a.severity) else 1)

    rows = sorted(((-weight(dep, adv), dep, adv) for (dep, adv) in view.exposures
                   if dep in P.deps and adv_of[adv].package in P.deps[dep].exps
                   and not adv_of[adv].withdrawn
                   and not (view.accepted.get((dep, adv), -1) >= day)), key=lambda r: r)

    def make(D, chosen):
        units = frozenset((pk, vk) for pk, vk in chosen.items() if pk[0] != "plain")
        plain = sum(1 for pk in chosen if pk[0] == "plain")
        return Bundle(D.dep, dict(chosen), 0.0, units, plain)

    def closers(D, pk, a):
        return [vk for vk in reversed(P.newer(D, pk)) if not a.covers(vk)]      # oldest first

    while P.cost <= slots:
        added = False
        for _, dep, adv in rows:
            D = P.deps[dep]
            a = adv_of[adv]
            pk = a.package
            if pk in D.moved:
                continue
            for vk in closers(D, pk, a):
                ch = {pk: vk}
                if P.problem(D, ch) is None and P.cost + P.needed(ch) <= slots:
                    P.apply(make(D, ch))
                    added = True
                    break
            if added:
                break
        if added:
            continue
        for _, dep, adv in rows:
            D = P.deps[dep]
            a = adv_of[adv]
            pk = a.package
            if pk in D.moved:
                continue
            best = None
            remaining = slots - P.cost
            for vk in closers(D, pk, a):
                seen = set()

                def dfs(ch):
                    key = frozenset(ch.items())
                    if key in seen:
                        return
                    seen.add(key)
                    if P.needed(ch) > remaining:
                        return
                    prob = P.problem(D, ch)
                    if prob is None:
                        if not best_box or len(ch) < len(best_box[1]):
                            best_box[:] = [vk, dict(ch)]
                        return
                    holder, dp, lo, hi = prob
                    opts = []
                    if dp not in ch and dp not in D.moved:
                        opts += [(dp, v) for v in reversed(P.newer(D, dp)) if (lo is None or v >= lo) and (hi is None or v < hi)]
                    if holder not in ch and holder not in D.moved:
                        opts += [(holder, v) for v in reversed(P.newer(D, holder))]
                    for k, v in opts:
                        ch[k] = v
                        dfs(ch)
                        del ch[k]
                best_box = []
                dfs({pk: vk})
                if best_box and (best is None or len(best_box[1]) < len(best[1])):
                    best = best_box[:]
            if best:
                P.apply(make(D, best[1]))
                added = True
                break
        if not added:
            break
    out = []
    for dep, D in P.deps.items():
        for pk, (vk, text) in D.moved.items():
            out.append({"deployment_id": dep, "ecosystem": pk[0], "package": pk[1], "version": text})
    out.sort(key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"]))
    return out
