"""Read-only queries (owned by builder-ui after bootstrap). Bootstrap implementation."""
from __future__ import annotations

from .models import ApiError, ID_RE


def _dep(state, caller, did):
    dep = state.deployments.get(did)
    if dep is None or (caller.role == "team" and dep["team_id"] != caller.team_id):
        raise ApiError(404, "not_found", "unknown deployment")
    return dep


def get_deployment(state, caller, deployment_id) -> dict:
    from .mutations import deployment_view
    return {"deployment": deployment_view(_dep(state, caller, deployment_id))}


def get_advisory(state, caller, advisory_id) -> dict:
    from .mutations import advisory_view
    adv = state.advisories.get(advisory_id)
    if adv is None:
        raise ApiError(404, "not_found", "unknown advisory")
    return {"advisory": advisory_view(adv)}


def list_exposures(state, caller, deployment_id, limit, after) -> dict:
    if limit is None:
        limit = 100
    else:
        try:
            if not limit.isdigit():
                raise ValueError
            limit = int(limit)
        except ValueError:
            raise ApiError(422, "validation_failed", "bad limit")
        if not 1 <= limit <= 500:
            raise ApiError(422, "validation_failed", "bad limit")
    akey = None
    if after is not None:
        parts = after.split("/")
        if len(parts) != 2 or not all(ID_RE.fullmatch(p) for p in parts):
            raise ApiError(422, "validation_failed", "bad after")
        akey = tuple(parts)
    if deployment_id is not None:
        _dep(state, caller, deployment_id)
    keys = sorted(k for k in state.exposures
                  if (deployment_id is None or k[0] == deployment_id)
                  and (caller.role != "team" or state.deployments[k[0]]["team_id"] == caller.team_id)
                  and (akey is None or k > akey))
    page = keys[:limit]
    return {"exposures": [state.exposure_view(state.exposures[k]) for k in page], "has_more": len(keys) > limit}


def get_summary(state, caller) -> dict:
    d = state.max_day
    exps = list(state.exposures.values())
    return {"day": d, "open_exposures": len(exps),
            "overdue": sum(1 for e in exps if d > e["fix_by"]),
            "exploited_open": sum(1 for e in exps if state.advisories[e["advisory_id"]]["exploited_day"] is not None),
            "risk": sum(state.weight(e, d) for e in exps)}
