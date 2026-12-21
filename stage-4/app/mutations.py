"""State-changing operations: body validation, state checks, and deterministic apply.

Each operation is (validate, check, apply):
  validate(body, path) -> args (JSON-serialisable)      raises 422
  check(state, args)                                      raises 404/409 (state)
  apply(state, args) -> (status, response body)           never fails after check
The log stores {"op", "args"}; replay() re-applies entries in order.
"""
from __future__ import annotations

from typing import Any

from .models import (ApiError, bad, is_int, req_criticality, req_eco, req_id,
                     req_int, req_obj, req_pkg, req_windows)
from .storage import State
from .versions import parse as vparse

# Log args written by the stage-1 service carry no "ecosystem"; it defaults to "plain".


def _day(body: dict) -> int:
    return req_int(body, "day", 0)


def _eco(a: dict) -> str:
    return a.get("ecosystem", "plain")


def advisory_view(adv: dict) -> dict:
    return {"advisory_id": adv["advisory_id"], "ecosystem": adv["ecosystem"], "package": adv["package"],
            "ranges": [{"introduced": i, "fixed": f} for i, f in adv["ranges_text"]],
            "severity": adv["severity"], "likelihood": adv["likelihood"],
            "published_day": adv["published_day"], "exploited_day": adv["exploited_day"],
            "amended_day": adv.get("amended_day"), "withdrawn_day": adv.get("withdrawn_day")}


def deployment_view(dep: dict) -> dict:
    return {"deployment_id": dep["deployment_id"], "team_id": dep["team_id"],
            "criticality": dep["criticality"], "windows": list(dep["windows"]),
            "packages": [{"ecosystem": pk[0], "package": pk[1], "version": dep["package_text"][pk]}
                         for pk in sorted(dep["packages"])],
            "last_scan_day": dep["last_scan_day"]}


# ---------------- reset ----------------
def validate_reset(body: Any) -> dict:
    b = req_obj(body, {"teams", "deployments", "feed_token", "scanner_token", "ops_token"})
    tokens: list[str] = []
    for k in ("feed_token", "scanner_token", "ops_token"):
        if not isinstance(b[k], str) or not b[k]:
            raise bad(f"{k} must be a non-empty string")
        tokens.append(b[k])
    if not isinstance(b["teams"], list) or not isinstance(b["deployments"], list):
        raise bad("teams and deployments must be lists")
    teams = []
    for t in b["teams"]:
        req_obj(t, {"team_id", "token"}, what="team")
        req_id(t["team_id"], "team_id")
        if not isinstance(t["token"], str) or not t["token"]:
            raise bad("token must be a non-empty string")
        teams.append([t["team_id"], t["token"]])
        tokens.append(t["token"])
    if len(set(tokens)) != len(tokens):
        raise bad("tokens must be unique")
    team_ids = [t[0] for t in teams]
    if len(set(team_ids)) != len(team_ids):
        raise bad("team ids must be unique")
    deps = []
    for d in b["deployments"]:
        req_obj(d, {"deployment_id", "team_id", "criticality", "windows"}, what="deployment")
        req_id(d["deployment_id"], "deployment_id")
        if d["team_id"] not in team_ids:
            raise bad("unknown team_id")
        deps.append([d["deployment_id"], d["team_id"], req_criticality(d["criticality"]), req_windows(d["windows"])])
    if len({d[0] for d in deps}) != len(deps):
        raise bad("deployment ids must be unique")
    return {"teams": teams, "deployments": deps, "feed": b["feed_token"],
            "scanner": b["scanner_token"], "ops": b["ops_token"]}


def apply_reset(_: State, a: dict) -> State:
    s = State()
    for tid, tok in a["teams"]:
        s.teams[tid] = {"team_id": tid}
        s.tokens[tok] = ("team", tid)
    for role in ("feed", "scanner", "ops"):
        s.tokens[a[role]] = (role, None)
    s.used_tokens = set(s.tokens)
    for did, tid, crit, win in a["deployments"]:
        s.deployments[did] = {"deployment_id": did, "team_id": tid, "criticality": crit,
                              "windows": list(win), "packages": {}, "package_text": {},
                              "last_scan_day": None}
        s.dep_scans[did] = []
        s.dep_attrs[did] = [(-1, -1, crit, list(win))]
    return s


# ---------------- tokens ----------------
def validate_tokens(body: Any, path: dict) -> dict:
    if not isinstance(body, dict):
        raise bad("body must be an object")
    which = [k for k in ("role", "team_id") if k in body]
    if len(which) != 1:
        raise bad("exactly one of role or team_id")
    req_obj(body, {"token", "day", which[0]})
    if not isinstance(body["token"], str) or not body["token"]:
        raise bad("token must be a non-empty string")
    a = {"token": body["token"], "day": _day(body)}
    if which[0] == "role":
        if body["role"] not in ("feed", "scanner"):
            raise bad("role must be feed or scanner")
        a["role"] = body["role"]
    else:
        a["team_id"] = req_id(body["team_id"], "team_id")
    return a


def check_tokens(s: State, a: dict) -> None:
    if "team_id" in a and a["team_id"] not in s.teams:
        raise ApiError(404, "not_found", "unknown team")
    if a["token"] in s.used_tokens:
        raise ApiError(409, "token_taken", "token already used")


def apply_tokens(s: State, a: dict):
    who = ("team", a["team_id"]) if "team_id" in a else (a["role"], None)
    for t, c in list(s.tokens.items()):
        if c == who:
            del s.tokens[t]
    s.tokens[a["token"]] = who
    s.used_tokens.add(a["token"])
    tok = {"team_id": a["team_id"]} if "team_id" in a else {"role": a["role"]}
    tok["day"] = a["day"]
    return 200, {"token": tok}


# ---------------- releases ----------------
def _validate_range(eco: str, r: Any, what: str = "range") -> list:
    req_obj(r, {"introduced", "fixed"}, what=what)
    i = None if r["introduced"] is None else vparse(eco, r["introduced"])
    f = None if r["fixed"] is None else vparse(eco, r["fixed"])
    if i is not None and f is not None and not i < f:
        raise bad("introduced must be older than fixed")
    return [r["introduced"], r["fixed"]]


def validate_releases(body: Any, path: dict) -> dict:
    req_obj(body, {"package", "version", "day"}, {"ecosystem", "requires"})
    eco = req_eco(body)
    req_pkg(body["package"])
    vparse(eco, body["version"])
    reqs = body.get("requires", [])
    if not isinstance(reqs, list) or len(reqs) > 10:
        raise bad("requires must be a list of at most 10 requirements")
    out, seen = [], set()
    for r in reqs:
        req_obj(r, {"package", "range"}, what="requirement")
        req_pkg(r["package"])
        if r["package"] == body["package"] or r["package"] in seen:
            raise bad("a requirement names another package, at most once")
        seen.add(r["package"])
        out.append([r["package"]] + _validate_range(eco, r["range"]))
    return {"ecosystem": eco, "package": body["package"], "version": body["version"], "day": _day(body),
            "requires": out}


def validate_yanks(body: Any, path: dict) -> dict:
    req_obj(body, {"package", "version", "day"}, {"ecosystem"})
    eco = req_eco(body)
    req_pkg(body["package"])
    vparse(eco, body["version"])
    return {"ecosystem": eco, "package": body["package"], "version": body["version"], "day": _day(body)}


def _pkv(a: dict) -> tuple:
    eco = _eco(a)
    return (eco, a["package"]), vparse(eco, a["version"])


def check_releases(s: State, a: dict) -> None:
    if _pkv(a) in s.release_set:
        raise ApiError(409, "already_released", "release exists")


def apply_releases(s: State, a: dict):
    pk, v = _pkv(a)
    s.release_set.add((pk, v))
    s.release_text[(pk, v)] = a["version"]
    s.release_day[(pk, v)] = a["day"]
    lst = s.releases.setdefault(pk, [])
    lst.append(v)
    lst.sort()
    reqs = a.get("requires", [])
    s.release_requires[(pk, v)] = [((pk[0], q), (None if i is None else vparse(pk[0], i),
                                                  None if f is None else vparse(pk[0], f)))
                                   for q, i, f in reqs]
    text = [{"package": q, "range": {"introduced": i, "fixed": f}} for q, i, f in reqs]
    s.release_requires_text[(pk, v)] = text
    return 201, {"release": {"ecosystem": pk[0], "package": pk[1], "version": a["version"], "day": a["day"],
                             "requires": text}}


# ---------------- yanks ----------------


def check_yanks(s: State, a: dict) -> None:
    k = _pkv(a)
    if k not in s.release_set:
        raise ApiError(409, "unknown_release", "version not released")
    if k in s.yanked:
        raise ApiError(409, "already_yanked", "release already yanked")


def apply_yanks(s: State, a: dict):
    k = _pkv(a)
    s.yanked.add(k)
    return 200, {"yank": {"ecosystem": k[0][0], "package": k[0][1], "version": s.release_text[k], "day": a["day"]}}


# ---------------- freezes ----------------
def validate_freezes(body: Any, path: dict) -> dict:
    req_obj(body, {"deployment_id", "from", "until", "day"})
    day = _day(body)
    req_id(body["deployment_id"], "deployment_id")
    frm = req_int(body, "from", day)
    until = req_int(body, "until", frm)
    return {"deployment_id": body["deployment_id"], "from": frm, "until": until, "day": day}


def check_freezes(s: State, a: dict, caller=None) -> None:
    dep = s.deployments.get(a["deployment_id"])
    if dep is None or (caller is not None and caller.role == "team" and dep["team_id"] != caller.team_id):
        raise ApiError(404, "not_found", "unknown deployment")


def apply_freezes(s: State, a: dict):
    s.freezes.setdefault(a["deployment_id"], []).append((a["from"], a["until"]))
    return 201, {"freeze": {"deployment_id": a["deployment_id"], "from": a["from"], "until": a["until"], "day": a["day"]}}


# ---------------- advisories ----------------
def _ranges(eco: str, rs: Any) -> list:
    if not isinstance(rs, list) or not 1 <= len(rs) <= 10:
        raise bad("ranges must hold 1 to 10 ranges")
    return [_validate_range(eco, r) for r in rs]


def _range_keys(eco: str, ranges: list) -> list:
    return tuple((None if i is None else vparse(eco, i), None if f is None else vparse(eco, f)) for i, f in ranges)


def validate_advisories(body: Any, path: dict) -> dict:
    req_obj(body, {"advisory_id", "package", "ranges", "severity", "likelihood", "day"}, {"ecosystem"})
    eco = req_eco(body)
    req_id(body["advisory_id"], "advisory_id")
    req_pkg(body["package"])
    ranges = _ranges(eco, body["ranges"])
    return {"advisory_id": body["advisory_id"], "ecosystem": eco, "package": body["package"], "ranges": ranges,
            "severity": req_int(body, "severity", 0, 100), "likelihood": req_int(body, "likelihood", 0, 1000),
            "day": _day(body)}


def check_advisories(s: State, a: dict) -> None:
    if a["advisory_id"] in s.advisories:
        raise ApiError(409, "already_exists", "advisory exists")


def apply_advisories(s: State, a: dict):
    eco = _eco(a)
    pk = (eco, a["package"])
    keys = _range_keys(eco, a["ranges"])
    text = [[i, f] for i, f in a["ranges"]]
    adv = {"advisory_id": a["advisory_id"], "ecosystem": eco, "package": a["package"], "pk": pk,
           "ranges": keys, "ranges_text": text, "severity": a["severity"], "likelihood": a["likelihood"],
           "published_day": a["day"], "exploited_day": None, "amended_day": None, "withdrawn_day": None}
    s.advisories[adv["advisory_id"]] = adv
    s.adv_events[adv["advisory_id"]] = [(a["day"], s.cur_seq, "publish", keys, a["severity"], text)]
    s.adv_by_pkg.setdefault(pk, []).append(adv["advisory_id"])
    s.touch_pkg(pk)
    return 201, {"advisory": advisory_view(adv)}


def _not_withdrawn(s: State, aid: str) -> None:
    if s.advisories[aid]["withdrawn_day"] is not None:
        raise ApiError(409, "withdrawn", "advisory withdrawn")


def validate_amendments(body: Any, path: dict) -> dict:
    req_obj(body, {"day"}, {"ranges", "severity"})
    if "ranges" not in body and "severity" not in body:
        raise bad("ranges or severity required")
    a = {"advisory_id": path["advisory_id"], "day": _day(body)}
    if "ranges" in body:
        a["ranges"] = _ranges(path["ecosystem"], body["ranges"])
    if "severity" in body:
        a["severity"] = req_int(body, "severity", 0, 100)
    return a


def check_amendments(s: State, a: dict) -> None:
    _not_withdrawn(s, a["advisory_id"])


def apply_amendments(s: State, a: dict):
    adv = s.advisories[a["advisory_id"]]
    keys = text = None
    if "ranges" in a:
        keys = _range_keys(adv["ecosystem"], a["ranges"])
        text = [[i, f] for i, f in a["ranges"]]
        # The current record shows the last amendment by (day, seq); days never decrease here.
        adv["ranges"], adv["ranges_text"] = keys, text
    if "severity" in a:
        adv["severity"] = a["severity"]
    adv["amended_day"] = a["day"]
    s.adv_events[a["advisory_id"]].append((a["day"], s.cur_seq, "amend", keys, a.get("severity"), text))
    s.touch_pkg(adv["pk"])
    return 200, {"advisory": advisory_view(adv)}


def validate_withdrawal(body: Any, path: dict) -> dict:
    req_obj(body, {"day"})
    return {"advisory_id": path["advisory_id"], "day": _day(body)}


def check_withdrawal(s: State, a: dict) -> None:
    _not_withdrawn(s, a["advisory_id"])


def apply_withdrawal(s: State, a: dict):
    adv = s.advisories[a["advisory_id"]]
    adv["withdrawn_day"] = a["day"]
    s.adv_events[a["advisory_id"]].append((a["day"], s.cur_seq, "withdraw", None, None, None))
    s.touch_pkg(adv["pk"])
    return 200, {"advisory": advisory_view(adv)}


def validate_exploited(body: Any, path: dict) -> dict:
    req_obj(body, {"day"}, {"since"})
    day = _day(body)
    a = {"advisory_id": path["advisory_id"], "day": day}
    if "since" in body:
        a["since"] = req_int(body, "since", 0, day)
    return a


def check_exploited(s: State, a: dict) -> None:
    adv = s.advisories[a["advisory_id"]]
    _not_withdrawn(s, a["advisory_id"])
    if adv["exploited_day"] is not None:
        raise ApiError(409, "already_exploited", "already flagged")
    if "since" in a and a["since"] < adv["published_day"]:
        raise ApiError(409, "before_publication", "since is before the advisory's publication")


def apply_exploited(s: State, a: dict):
    adv = s.advisories[a["advisory_id"]]
    adv["exploited_day"] = a.get("since", a["day"])
    s.adv_flag[a["advisory_id"]] = (s.cur_seq, adv["exploited_day"])
    return 200, {"advisory": advisory_view(adv)}


# ---------------- acceptances ----------------
def validate_acceptances(body: Any, path: dict) -> dict:
    req_obj(body, {"deployment_id", "advisory_id", "until", "day"})
    day = _day(body)
    req_id(body["deployment_id"], "deployment_id")
    req_id(body["advisory_id"], "advisory_id")
    return {"deployment_id": body["deployment_id"], "advisory_id": body["advisory_id"],
            "until": req_int(body, "until", day), "day": day}


def check_acceptances(s: State, a: dict, caller=None) -> None:
    check_freezes(s, a, caller)
    if (a["deployment_id"], a["advisory_id"]) not in s.exposures:
        raise ApiError(409, "not_exposed", "no open exposure to that advisory")


def apply_acceptances(s: State, a: dict):
    s.acceptances.append((s.cur_seq, a["deployment_id"], a["advisory_id"], a["day"], a["until"]))
    return 201, {"acceptance": {"deployment_id": a["deployment_id"], "advisory_id": a["advisory_id"],
                                "from": a["day"], "until": a["until"]}}


# ---------------- scans ----------------
def validate_scans(body: Any, path: dict) -> dict:
    req_obj(body, {"day", "packages"})
    day = _day(body)
    if not isinstance(body["packages"], list):
        raise bad("packages must be a list")
    pk = []
    for p in body["packages"]:
        req_obj(p, {"package", "version"}, {"ecosystem"}, what="package")
        eco = req_eco(p)
        req_pkg(p["package"])
        vparse(eco, p["version"])
        pk.append([eco, p["package"], p["version"]])
    if len({(e, p) for e, p, _ in pk}) != len(pk):
        raise bad("package listed twice")
    return {"deployment_id": path["deployment_id"], "day": day, "packages": pk}


def _scan_entries(a: dict):
    for e in a["packages"]:
        eco, p, v = ("plain", e[0], e[1]) if len(e) == 2 else e
        yield (eco, p), vparse(eco, v), v


def check_scans(s: State, a: dict) -> None:
    for pk, key, v in _scan_entries(a):
        if (pk, key) not in s.release_set:
            raise ApiError(409, "unknown_release", f"{pk[0]} {pk[1]} {v} not released")


def apply_scans(s: State, a: dict):
    did, day = a["deployment_id"], a["day"]
    dep = s.deployments[did]
    pk, pt = {}, {}
    for p, key, v in _scan_entries(a):
        pk[p], pt[p] = key, v
        s.pkg_ever.setdefault(p, set()).add(did)
        s.dep_pkgs_ever.setdefault(did, set()).add(p)
    s.dep_scans[did].append((day, s.cur_seq, pk, pt))
    s.touch_dep(did)
    if dep["last_scan_day"] is None or day >= dep["last_scan_day"]:
        for p in dep["packages"]:
            s.dep_by_pkg.get(p, set()).discard(did)
        dep["packages"], dep["package_text"], dep["last_scan_day"] = pk, pt, day
        for p in pk:
            s.dep_by_pkg.setdefault(p, set()).add(did)
    return 200, {"deployment": deployment_view(dep)}


# ---------------- changes ----------------
def validate_changes(body: Any, path: dict) -> dict:
    req_obj(body, {"day"}, {"criticality", "windows"})
    if "criticality" not in body and "windows" not in body:
        raise bad("criticality or windows required")
    a = {"deployment_id": path["deployment_id"], "day": _day(body)}
    if "criticality" in body:
        a["criticality"] = req_criticality(body["criticality"])
    if "windows" in body:
        a["windows"] = req_windows(body["windows"])
    return a


def apply_changes(s: State, a: dict):
    dep = s.deployments[a["deployment_id"]]
    if "criticality" in a:
        dep["criticality"] = a["criticality"]
    if "windows" in a:
        dep["windows"] = list(a["windows"])
    s.dep_attrs[a["deployment_id"]].append((a["day"], s.cur_seq, dep["criticality"], list(dep["windows"])))
    return 200, {"deployment": deployment_view(dep)}


# ---------------- plans ----------------
def validate_plans(body: Any, path: dict) -> dict:
    req_obj(body, {"day", "slots"})
    return {"day": _day(body), "slots": req_int(body, "slots", 0, 1000)}


def check_plans(s: State, a: dict) -> None:
    if a["day"] in s.plans:
        raise ApiError(409, "already_planned", "plan exists for day")


def prepare_plans(s: State, a: dict) -> None:
    """Compute upgrades once; they are logged so replay never re-runs the planner."""
    from . import planner
    a["upgrades"] = planner.build_plan(s, a["day"], a["slots"])


def apply_plans(s: State, a: dict):
    ups = [u if "ecosystem" in u else {"deployment_id": u["deployment_id"], "ecosystem": "plain",
                                       "package": u["package"], "version": u["version"]}
           for u in a["upgrades"]]
    plan = {"day": a["day"], "slots": a["slots"], "upgrades": ups}
    s.plans[a["day"]] = plan
    return 201, {"plan": plan}


def _noop(s, a):
    return None


OPS = {
    "tokens": (validate_tokens, check_tokens, apply_tokens),
    "releases": (validate_releases, check_releases, apply_releases),
    "yanks": (validate_yanks, check_yanks, apply_yanks),
    "freezes": (validate_freezes, check_freezes, apply_freezes),
    "advisories": (validate_advisories, check_advisories, apply_advisories),
    "exploited": (validate_exploited, check_exploited, apply_exploited),
    "amendments": (validate_amendments, check_amendments, apply_amendments),
    "withdrawal": (validate_withdrawal, check_withdrawal, apply_withdrawal),
    "acceptances": (validate_acceptances, check_acceptances, apply_acceptances),
    "scans": (validate_scans, check_scans, apply_scans),
    "changes": (validate_changes, _noop, apply_changes),
    "plans": (validate_plans, check_plans, apply_plans),
}


def apply_entry(s: State, e: dict) -> tuple[State, Any]:
    if e["op"] == "reset":
        return apply_reset(s, e["args"]), None
    if e["op"] == "import":
        return replay(e["args"]["log"]), None
    if e["op"] == "floor":
        fa = e["args"]
        if fa.get("as_of", True):
            s.min_as_of_day = max(s.min_as_of_day, fa["day"])
        if fa.get("late", False):
            s.min_scan_day = max(s.min_scan_day, fa["day"])
            s.min_known_day = max(s.min_known_day, fa["day"])
        return s, None
    s.cur_seq = s.next_seq(e["args"]["day"])
    res = OPS[e["op"]][2](s, e["args"])
    s.max_day = max(s.max_day, e["args"]["day"])
    return s, res


def replay(entries: list) -> State:
    s = State()
    for e in entries:
        s, _ = apply_entry(s, e)
    return s
