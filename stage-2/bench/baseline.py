import _env  # noqa: F401
"""Stage 2 starting policy (section 14 as amended by 'A starting policy'), as the baseline."""
from app.planner import fix_by


def baseline(view, day, slots, params=None):
    wd = day % 7
    rows = []
    for (dep, adv), opened in view.exposures.items():
        crit, windows, packages = view.deployments[dep]
        if wd not in windows:
            continue
        if any(f <= day <= u for f, u in view.frozen.get(dep, ())):
            continue
        a = view.advisories[adv]
        if a.package not in packages:
            continue
        exploited = a.exploited_day is not None and a.exploited_day <= day
        w = crit * a.severity * (10 if exploited else 1) * (5 if day > fix_by(opened, a.severity) else 1)
        rows.append((-w, dep, adv))
    rows.sort()
    plan, groups, cost = {}, set(), 0
    for _, dep, adv in rows:
        a = view.advisories[adv]
        pkg = a.package
        if (dep, pkg) in plan:
            continue
        running = view.deployments[dep][2][pkg]
        for vk in view.releases.get(pkg, ()):
            if vk <= running or (pkg, vk) in view.yanked or a.covers(vk):
                continue
            text = view.text[(pkg, vk)]
            free = pkg[0] != "plain" and (pkg, vk) in groups
            if cost + (0 if free else 1) > slots:
                continue
            plan[(dep, pkg)] = (vk, text)
            if not free:
                cost += 1
                if pkg[0] != "plain":
                    groups.add((pkg, vk))
            break
    return sorted(({"deployment_id": d, "ecosystem": p[0], "package": p[1], "version": t}
                   for (d, p), (_, t) in plan.items()),
                  key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"]))
