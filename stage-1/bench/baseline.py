"""Spec section 14 starting policy, verbatim, as the benchmark baseline."""
from __future__ import annotations

import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from app.planner import fix_by, vstr


def baseline(view: View, day: int, slots: int, params=None) -> list[dict]:
    """Spec §14 starting policy, verbatim."""
    wd = day % 7
    rows = []
    for (dep, adv), opened in view.exposures.items():
        crit, windows, packages = view.deployments[dep]
        if wd not in windows:
            continue
        a = view.advisories[adv]
        if a.package not in packages:
            continue
        running = packages[a.package]
        closers = [v for v in view.releases.get(a.package, ()) if v > running and not a.covers(v)]
        if not closers:
            continue
        exploited = a.exploited_day is not None and a.exploited_day <= day
        w = crit * a.severity * (10 if exploited else 1) * (5 if day > fix_by(opened, a.severity) else 1)
        rows.append((-w, dep, adv, a.package, min(closers)))
    rows.sort()
    out, seen = [], set()
    for _, dep, adv, pkg, v in rows:
        if len(out) >= slots:
            break
        if (dep, pkg) in seen:
            continue
        seen.add((dep, pkg))
        out.append({"deployment_id": dep, "package": pkg, "version": vstr(v)})
    return out


