"""Plan builder (owned by optimizer after bootstrap). Bootstrap = §14 starting policy."""
from __future__ import annotations


def build_plan(state, day: int, slots: int) -> list[dict]:
    from .models import fmt_version
    cands = []
    for (did, aid), exp in state.exposures.items():
        dep = state.deployments[did]
        if day % 7 not in dep["windows"]:
            continue
        adv = state.advisories[aid]
        cur = dep["packages"][exp["package"]]
        target = next((v for v in state.releases.get(exp["package"], ()) if v > cur and not state.affects(adv, v)), None)
        if target is None:
            continue
        cands.append((-state.weight(exp, day), did, aid, exp["package"], target))
    cands.sort(key=lambda c: c[:3])
    out, used = [], set()
    for _, did, _, pkg, target in cands:
        if len(out) >= slots:
            break
        if (did, pkg) in used:
            continue
        used.add((did, pkg))
        out.append({"deployment_id": did, "package": pkg, "version": fmt_version(target)})
    return out
