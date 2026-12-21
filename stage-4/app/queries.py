"""Read-only queries: deployments, advisories, exposures, summary (§8, §9, §11).

Every function is called by ``main.py`` under the global store lock and only reads
``state``; nothing here mutates it. Errors are raised as ``models.ApiError``.
"""
from __future__ import annotations

import heapq
import re

from .models import ApiError, ID_RE

DEFAULT_LIMIT = 100
MAX_LIMIT = 500
_LIMIT_RE = re.compile(r"[0-9]{1,9}")  # ASCII digits only (str.isdigit accepts e.g. "²")


def _invalid(message: str) -> ApiError:
    return ApiError(422, "validation_failed", message)


def _visible_deployment(state, caller, deployment_id) -> dict:
    """The deployment, or 404 if unknown or (for a team) owned by another team."""
    dep = state.deployments.get(deployment_id)
    if dep is None or (caller.role == "team" and dep["team_id"] != caller.team_id):
        raise ApiError(404, "not_found", "unknown deployment")
    return dep


def _parse_limit(raw) -> int:
    if raw is None:
        return DEFAULT_LIMIT
    if not _LIMIT_RE.fullmatch(raw):
        raise _invalid("limit must be an integer from 1 to 500")
    limit = int(raw)
    if not 1 <= limit <= MAX_LIMIT:
        raise _invalid("limit must be an integer from 1 to 500")
    return limit


def _parse_after(raw):
    if raw is None:
        return None
    parts = raw.split("/")
    if len(parts) != 2 or not all(ID_RE.fullmatch(p) for p in parts):
        raise _invalid("after must be <deployment_id>/<advisory_id>")
    return (parts[0], parts[1])


def get_deployment(state, caller, deployment_id, as_of=None) -> dict:
    from .mutations import deployment_view
    dep = _visible_deployment(state, caller, deployment_id)
    if as_of is not None:
        dep = state.view_at(state.parse_as_of(as_of)).deployments[deployment_id]
    return {"deployment": deployment_view(dep)}


def get_advisory(state, caller, advisory_id) -> dict:
    from .mutations import advisory_view
    adv = state.advisories.get(advisory_id)
    if adv is None:
        raise ApiError(404, "not_found", "unknown advisory")
    return {"advisory": advisory_view(adv)}


def _historical(state, as_of, known):
    """as_of then known (§Reading what was known); returns the state to read."""
    day = state.parse_as_of(as_of) if as_of is not None else None
    if known is not None:
        k = state.parse_known(known, day)
        return state.view_at(day, k)
    return state if day is None else state.view_at(day)


def list_exposures(state, caller, deployment_id, limit, after, ecosystem=None, as_of=None, known=None) -> dict:
    # Ids first (§4), then the values of the remaining query parameters.
    if deployment_id is not None:
        _visible_deployment(state, caller, deployment_id)
    page_size = _parse_limit(limit)
    cursor = _parse_after(after)
    if ecosystem is not None and ecosystem not in ("plain", "wren", "heron", "crane"):
        raise _invalid("unknown ecosystem")
    state = _historical(state, as_of, known)

    team_only = caller.role == "team"
    deployments = state.deployments

    def wanted(key) -> bool:
        if deployment_id is not None and key[0] != deployment_id:
            return False
        if ecosystem is not None and state.exposures[key]["ecosystem"] != ecosystem:
            return False
        if team_only and deployments[key[0]]["team_id"] != caller.team_id:
            return False
        return cursor is None or key > cursor

    # Keys are (deployment_id, advisory_id) tuples: tuple order is the required
    # order (string comparison, character by character). Take one extra to learn has_more.
    keys = heapq.nsmallest(page_size + 1, (k for k in state.exposures if wanted(k)))
    return {
        "exposures": [state.exposure_view(state.exposures[k]) for k in keys[:page_size]],
        "has_more": len(keys) > page_size,
    }


def get_summary(state, caller, as_of=None, known=None) -> dict:
    state = _historical(state, as_of, known)
    day = state.max_day
    open_exposures = overdue = exploited_open = risk = 0
    for exp in state.exposures.values():
        open_exposures += 1
        if day > exp["fix_by"] and not state.is_accepted(exp["deployment_id"], exp["advisory_id"], day):
            overdue += 1
        if state.advisories[exp["advisory_id"]]["exploited_day"] is not None:
            exploited_open += 1
        risk += state.weight(exp, day)
    return {"day": day, "open_exposures": open_exposures, "overdue": overdue,
            "exploited_open": exploited_open, "risk": risk}
