"""State-changing operations: body validation, state checks, and deterministic apply.

Each operation is (validate, check, apply):
  validate(body, path) -> args (JSON-serialisable)      raises 422
  check(state, args)                                      raises 404/409 (state)
  apply(state, args) -> (status, response body)           never fails after check
The log stores {"op", "args"}; replay() re-applies entries in order.
"""
from __future__ import annotations

from typing import Any

from .models import (ApiError, bad, fmt_version, is_int, parse_version, req_criticality, req_id,
                     req_int, req_obj, req_pkg, req_windows)
from .storage import State

MAX_DAY = 10 ** 15


def _day(body: dict) -> int:
    return req_int(body, "day", 0, MAX_DAY)


def _vt(s: str) -> tuple:
    return parse_version(s)


def _ranges_view(adv: dict) -> list:
    return [{"introduced": fmt_version(i) if i else None, "fixed": fmt_version(f) if f else None}
            for i, f in adv["ranges"]]


def advisory_view(adv: dict) -> dict:
    return {"advisory_id": adv["advisory_id"], "package": adv["package"], "ranges": _ranges_view(adv),
            "severity": adv["severity"], "likelihood": adv["likelihood"],
            "published_day": adv["published_day"], "exploited_day": adv["exploited_day"]}


def deployment_view(dep: dict) -> dict:
    return {"deployment_id": dep["deployment_id"], "team_id": dep["team_id"],
            "criticality": dep["criticality"], "windows": list(dep["windows"]),
            "packages": [{"package": p, "version": fmt_version(v)} for p, v in sorted(dep["packages"].items())],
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
                              "windows": list(win), "packages": {}, "last_scan_day": None}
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
        if not isinstance(body["team_id"], str):
            raise bad("team_id must be a string")
        a["team_id"] = body["team_id"]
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
def validate_releases(body: Any, path: dict) -> dict:
    req_obj(body, {"package", "version", "day"})
    req_pkg(body["package"])
    parse_version(body["version"])
    return {"package": body["package"], "version": body["version"], "day": _day(body)}


def check_releases(s: State, a: dict) -> None:
    if (a["package"], _vt(a["version"])) in s.release_set:
        raise ApiError(409, "already_released", "release exists")


def apply_releases(s: State, a: dict):
    v = _vt(a["version"])
    s.release_set.add((a["package"], v))
    s.release_day[(a["package"], v)] = a["day"]
    lst = s.releases.setdefault(a["package"], [])
    lst.append(v)
    lst.sort()
    return 201, {"release": {"package": a["package"], "version": a["version"], "day": a["day"]}}


# ---------------- advisories ----------------
def validate_advisories(body: Any, path: dict) -> dict:
    req_obj(body, {"advisory_id", "package", "ranges", "severity", "likelihood", "day"})
    req_id(body["advisory_id"], "advisory_id")
    req_pkg(body["package"])
    rs = body["ranges"]
    if not isinstance(rs, list) or not 1 <= len(rs) <= 10:
        raise bad("ranges must hold 1 to 10 ranges")
    ranges = []
    for r in rs:
        req_obj(r, {"introduced", "fixed"}, what="range")
        i = None if r["introduced"] is None else parse_version(r["introduced"])
        f = None if r["fixed"] is None else parse_version(r["fixed"])
        if i is not None and f is not None and not i < f:
            raise bad("introduced must be older than fixed")
        ranges.append([r["introduced"], r["fixed"]])
    return {"advisory_id": body["advisory_id"], "package": body["package"], "ranges": ranges,
            "severity": req_int(body, "severity", 0, 100), "likelihood": req_int(body, "likelihood", 0, 1000),
            "day": _day(body)}


def check_advisories(s: State, a: dict) -> None:
    if a["advisory_id"] in s.advisories:
        raise ApiError(409, "already_exists", "advisory exists")


def apply_advisories(s: State, a: dict):
    adv = {"advisory_id": a["advisory_id"], "package": a["package"],
           "ranges": [(None if i is None else _vt(i), None if f is None else _vt(f)) for i, f in a["ranges"]],
           "severity": a["severity"], "likelihood": a["likelihood"],
           "published_day": a["day"], "exploited_day": None}
    s.advisories[adv["advisory_id"]] = adv
    s.adv_by_pkg.setdefault(adv["package"], []).append(adv["advisory_id"])
    for did in s.dep_by_pkg.get(adv["package"], ()):
        if s.affects(adv, s.deployments[did]["packages"][adv["package"]]):
            s.open_exposure(did, adv["advisory_id"], a["day"])
    return 201, {"advisory": advisory_view(adv)}


def validate_exploited(body: Any, path: dict) -> dict:
    req_obj(body, {"day"})
    return {"advisory_id": path["advisory_id"], "day": _day(body)}


def check_exploited(s: State, a: dict) -> None:
    if s.advisories[a["advisory_id"]]["exploited_day"] is not None:
        raise ApiError(409, "already_exploited", "already flagged")


def apply_exploited(s: State, a: dict):
    adv = s.advisories[a["advisory_id"]]
    adv["exploited_day"] = a["day"]
    return 200, {"advisory": advisory_view(adv)}


# ---------------- scans ----------------
def validate_scans(body: Any, path: dict) -> dict:
    req_obj(body, {"day", "packages"})
    day = _day(body)
    if not isinstance(body["packages"], list):
        raise bad("packages must be a list")
    pk = []
    for p in body["packages"]:
        req_obj(p, {"package", "version"}, what="package")
        req_pkg(p["package"])
        parse_version(p["version"])
        pk.append([p["package"], p["version"]])
    if len({p for p, _ in pk}) != len(pk):
        raise bad("package listed twice")
    return {"deployment_id": path["deployment_id"], "day": day, "packages": pk}


def check_scans(s: State, a: dict) -> None:
    for p, v in a["packages"]:
        if (p, _vt(v)) not in s.release_set:
            raise ApiError(409, "unknown_release", f"{p} {v} not released")


def apply_scans(s: State, a: dict):
    did, day = a["deployment_id"], a["day"]
    dep = s.deployments[did]
    for p in dep["packages"]:
        s.dep_by_pkg.get(p, set()).discard(did)
    dep["packages"] = {p: _vt(v) for p, v in a["packages"]}
    dep["last_scan_day"] = day
    for p in dep["packages"]:
        s.dep_by_pkg.setdefault(p, set()).add(did)
    want = set()
    for p, v in dep["packages"].items():
        for aid in s.adv_by_pkg.get(p, ()):
            if s.affects(s.advisories[aid], v):
                want.add(aid)
    for key in [k for k in s.exposures if k[0] == did and k[1] not in want]:
        s.close_exposure(key, day)
    for aid in sorted(want):
        if (did, aid) not in s.exposures:
            s.open_exposure(did, aid, day)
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
    plan = {"day": a["day"], "slots": a["slots"], "upgrades": a["upgrades"]}
    s.plans[a["day"]] = plan
    return 201, {"plan": plan}


def _noop(s, a):
    return None


OPS = {
    "tokens": (validate_tokens, check_tokens, apply_tokens),
    "releases": (validate_releases, check_releases, apply_releases),
    "advisories": (validate_advisories, check_advisories, apply_advisories),
    "exploited": (validate_exploited, check_exploited, apply_exploited),
    "scans": (validate_scans, check_scans, apply_scans),
    "changes": (validate_changes, _noop, apply_changes),
    "plans": (validate_plans, check_plans, apply_plans),
}


def apply_entry(s: State, e: dict) -> tuple[State, Any]:
    if e["op"] == "reset":
        return apply_reset(s, e["args"]), None
    if e["op"] == "import":
        return replay(e["args"]["log"]), None
    res = OPS[e["op"]][2](s, e["args"])
    s.max_day = max(s.max_day, e["args"]["day"])
    return s, res


def replay(entries: list) -> State:
    s = State()
    for e in entries:
        s, _ = apply_entry(s, e)
    return s
