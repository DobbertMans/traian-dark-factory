"""Plan builder (owned by optimizer after Stage 2 bootstrap).

Bootstrap = Stage 2 starting policy: §14 with ecosystems, slot sharing (non-plain upgrades
of one package to one version share a slot), no frozen deployment, no yanked release.
"""
from __future__ import annotations


def build_plan(state, day: int, slots: int) -> list[dict]:
    cands = []
    for (did, aid), exp in state.exposures.items():
        dep = state.deployments[did]
        if day % 7 not in dep["windows"] or state.is_frozen(did, day):
            continue
        cands.append((-state.weight(exp, day), did, aid))
    cands.sort()
    out, used, slot_keys = [], set(), set()
    for _, did, aid in cands:
        adv = state.advisories[aid]
        pk = adv["pk"]
        if (did, pk) in used:
            continue
        cur = state.deployments[did]["packages"][pk]
        for v in state.releases.get(pk, ()):
            if v <= cur or (pk, v) in state.yanked or state.affects(adv, v):
                continue
            sk = (pk, v) if pk[0] != "plain" else None
            if sk is not None and sk in slot_keys:
                pass
            elif len(slot_keys) + sum(1 for u in out if u["ecosystem"] == "plain") < slots:
                if sk is not None:
                    slot_keys.add(sk)
            else:
                continue
            used.add((did, pk))
            out.append({"deployment_id": did, "ecosystem": pk[0], "package": pk[1],
                        "version": state.release_text[(pk, v)]})
            break
    return out
